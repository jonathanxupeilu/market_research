"""行业名填得对不对。

这里管两个不同的错，起因一样：都是「行业」那一格填了不该填的东西。

1. **填的是交易方式，不是行业。** O2O、SaaS、B2C 描述的是「货怎么送到人手里」，
   不是「卖的是什么」。拿它去检索，命中的是医药 O2O、生鲜 O2O、系统外包，
   每一条都真实、每一条都能引原文 —— 于是校验全过，报告全错。
   规则可判，不必问模型，在入口就拦掉。

2. **行业名和公司业务不是同一门生意。** 这个规则判不了：「智能电动车」和
   「蔚来」没有字面重叠，「二手 3C 回收」和「爱回收」也没有。只能把两层的
   结论摆给模型看，让它判一次。

第二条判不出来时（模型没吐 JSON、网络断），按「不拦」处理。误杀一份对的报告，
比放过一份错的报告更伤使用者 —— 他没法从「断在行业层」这句话里知道该改什么。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from ..jsonio import ModelOutputError, load_json_object
from .models import CompanyLayer, IndustryLayer

log = logging.getLogger(__name__)

FIT_TTL_DAYS = 30

# 整串相等才算命中：「二手电商」是行业，「电商」不是。
MODE_WORDS: frozenset[str] = frozenset(
    {
        "o2o",
        "b2b",
        "b2c",
        "c2c",
        "b2b2c",
        "saas",
        "paas",
        "iaas",
        "电商",
        "电子商务",
        "平台",
        "互联网",
        "移动互联网",
        "共享经济",
        "新零售",
        "直播带货",
        "私域",
        "数字化",
        "信息化",
    }
)

MODE_HINT = (
    "「{word}」是交易方式，不是行业。拿它检索，命中的会是医药 {word}、生鲜 {word}、"
    "系统外包 —— 每条都真实，每条都跟这家公司无关。改成品类加环节，"
    "比如「二手 3C 回收」「社区生鲜零售」。"
)


def mode_word(industry: str) -> str | None:
    """这个行业名是不是一个光秃秃的交易方式。是就返回它归一后的样子。"""
    key = industry.strip().lower().replace(" ", "")
    return industry.strip() if key in MODE_WORDS else None


def mode_hint(industry: str) -> str | None:
    word = mode_word(industry)
    return None if word is None else MODE_HINT.format(word=word)


@dataclass(frozen=True)
class FitVerdict:
    """两层的材料是不是在讲同一门生意。"""

    same: bool
    reason: str = ""
    better: str = ""
    """对不上的时候，建议改填的行业名。为空表示模型也说不清。"""


class Llm(Protocol):
    def complete(self, system: str, user: str) -> str: ...


SYSTEM = """你判断两份材料是不是在讲同一门生意。只输出 JSON，不要别的话。"""

PROMPT = """公司：{company}

公司材料里写出的三件事：
{company_brief}

检索时填的行业名：{industry}

用这个行业名检索到的材料，写出的结论：
{industry_brief}

问题：这两份材料讲的是同一门生意吗？

- 公司做的是二手 3C 回收，材料讲的却是医药 O2O —— 不是同一门生意。
- 公司做的是换电补能，材料讲的是智能电动车大盘 —— 是同一门生意，
  行业比公司大一圈不算错。
- 公司是车企，材料讲的是汽车研发制造 —— 是同一门生意。

输出（不要解释格式之外的任何内容）：
{{"same": true 或 false,
  "reason": "一句话说清为什么，二十字以内",
  "better": "same 为 false 时给出该填的行业名，如「二手3C回收」；true 时写空串"}}"""


def _brief(layer: CompanyLayer) -> str:
    lines = []
    for cell in layer.cells:
        if cell.text:
            lines.append(f"- {cell.name}：{cell.text}")
    return "\n".join(lines) or "（公司层没有结论）"


def _industry_brief(layer: IndustryLayer) -> str:
    keep = ("行业趋势", "上下游", "价值主张", "收入来源")
    lines = []
    for cell in layer.cells:
        if cell.name in keep and cell.text:
            lines.append(f"- {cell.name}：{cell.text}")
    return "\n".join(lines) or "（行业层没有结论）"


def judge(company: CompanyLayer, industry: IndustryLayer, llm: Llm) -> FitVerdict:
    """让模型判一次。判不出来就放行 —— 见模块开头的理由。"""
    user = PROMPT.format(
        company=company.company,
        company_brief=_brief(company),
        industry=industry.industry,
        industry_brief=_industry_brief(industry),
    )
    try:
        data = load_json_object(llm.complete(SYSTEM, user))
    except (ModelOutputError, OSError, ValueError) as err:
        log.warning("行业与公司是否对得上：判不出来，放行（%s）", err)
        return FitVerdict(same=True)

    same = data.get("same")
    if not isinstance(same, bool):
        return FitVerdict(same=True)
    reason = str(data.get("reason") or "").strip()
    better = str(data.get("better") or "").strip()
    if same is False and not reason:
        # 说不出为什么，就不算判出来。一个字的理由都没有的否定，不该拦住一份报告。
        return FitVerdict(same=True)
    return FitVerdict(same=same, reason=reason, better=better)


@dataclass
class FitCache:
    """按公司加行业存一份判断。判断稳定，不必每跑一次都问模型。"""

    root: Path
    ttl_days: int = FIT_TTL_DAYS

    def _path(self, company: str, industry: str) -> Path:
        return self.root / f"{_safe(company)}--{_safe(industry)}.json"

    def load(self, company: str, industry: str, today: date | None = None) -> FitVerdict | None:
        path = self._path(company, industry)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            saved = date.fromisoformat(str(data["saved_at"]))
        except (OSError, ValueError, KeyError):
            return None
        if ((today or date.today()) - saved).days > self.ttl_days:
            return None
        return FitVerdict(
            same=bool(data.get("same", True)),
            reason=str(data.get("reason") or ""),
            better=str(data.get("better") or ""),
        )

    def save(self, company: str, industry: str, verdict: FitVerdict) -> None:
        path = self._path(company, industry)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "saved_at": date.today().isoformat(),
            "same": verdict.same,
            "reason": verdict.reason,
            "better": verdict.better,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in name).strip() or "_"
