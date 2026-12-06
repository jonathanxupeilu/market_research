"""从公司名判断行业。

原来这一格让人手填，手填错一次就整份报告报废 —— 爱回收填「O2O」，报告写医药 O2O。
错不在人：招聘站给的行业字段是站点分类，人照着抄、或者顺手写个自己熟悉的说法，
都很自然。判断行业本来是这台机器该干的事，它有检索、有公司名。

做的事很小：搜两条公司材料，让模型从材料里挑一个「品类 + 环节」的说法。
判断必须落在材料上（url 要能在检索结果里找到），材料看不出就交白卷，
让人来填 —— 交白卷比猜一个好听的名字强。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from ..jsonio import ModelOutputError, load_json_object
from .fit import mode_word
from .models import Hit

log = logging.getLogger(__name__)

GUESS_TTL_DAYS = 30
MAX_INDUSTRY_CHARS = 12


class Llm(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class Searcher(Protocol):
    def search(self, query: str) -> tuple[Hit, ...]: ...


@dataclass(frozen=True)
class IndustryGuess:
    """判断结果。industry 为空表示判不出来 —— 不是失败，是如实交白卷。"""

    industry: str = ""
    reason: str = ""
    urls: tuple[str, ...] = ()
    confident: bool = False
    """有引用且过了规则检查。False 时页面仍可预填，但要写明「没找到依据」。"""

    @property
    def ok(self) -> bool:
        return bool(self.industry)


SYSTEM = """你从材料里判断一家公司属于什么行业。只输出 JSON，不要别的话。"""

PROMPT = """公司：{company}

搜到的材料（标题 / 摘要）：
{materials}

问：这家公司该用哪个词去搜「行业」？

要求：
- 四个字到十二个字，「品类 + 环节」，是中国从业者会拿去搜的说法。
  例：二手3C回收、智能电动车、动力电池、社区生鲜零售、工业机器人。
- 不许写交易方式：O2O、SaaS、B2B、B2C、电商、平台、互联网、新零售。
  这些词搜出来的是医药 O2O、生鲜 O2O，跟这家公司无关。
- 不许把公司名当行业，也不许加「行业」「领域」这类尾巴。
- 材料看不出就写空串。猜一个好听的名字比交白卷更坏。

只输出这个 JSON：
{{"industry": "行业名，判不出来就写空串",
  "reason": "依据：材料里哪句话说了它靠什么赚钱，三十字以内",
  "url": "这句话出自上面哪条材料的链接，判不出来写空串"}}"""


def _materials(hits: tuple[Hit, ...]) -> str:
    lines = []
    for hit in hits:
        body = " ".join(hit.content.split())[:180]
        lines.append(f"- {hit.title}\n  {body}\n  {hit.url}")
    return "\n".join(lines) or "（没有搜到材料）"


def _clean(name: str) -> str:
    """去掉模型爱加的尾巴：「二手3C回收行业」→「二手3C回收」。"""
    text = name.strip().strip("「」\"' ")
    for tail in ("行业", "领域", "赛道", "产业"):
        if text.endswith(tail) and len(text) > len(tail):
            text = text[: -len(tail)].strip()
    return text


def judge_by_materials(
    company: str, hits: tuple[Hit, ...], llm: Llm
) -> IndustryGuess:
    """材料进，行业名出。规则把不住的一律交白卷。"""
    if not hits:
        return IndustryGuess(reason="没有搜到材料，判不出来")

    try:
        data = load_json_object(
            llm.complete(SYSTEM, PROMPT.format(company=company, materials=_materials(hits)))
        )
    except (ModelOutputError, OSError, ValueError) as err:
        log.warning("判断行业失败：%s", err)
        return IndustryGuess(reason=f"模型没给出可用结果（{type(err).__name__}）")

    industry = _clean(str(data.get("industry") or ""))
    reason = str(data.get("reason") or "").strip()
    url = str(data.get("url") or "").strip()

    if not industry:
        return IndustryGuess(reason=reason or "材料看不出这门生意")
    if mode_word(industry):
        # 模型又写回交易方式：说明它没看懂要求，这个结果不能用。
        return IndustryGuess(reason=f"判成了交易方式「{industry}」，不算行业")
    if industry == company or company in industry:
        return IndustryGuess(reason="把公司名当成了行业")
    if len(industry) > MAX_INDUSTRY_CHARS:
        return IndustryGuess(reason=f"「{industry}」太长，不是一个能搜的词")

    known = url in {hit.url for hit in hits}
    return IndustryGuess(
        industry=industry,
        reason=reason,
        urls=(url,) if known else (),
        confident=bool(reason) and known,
    )


def infer(company: str, searcher: Searcher, llm: Llm) -> IndustryGuess:
    """两条检索，一次判断。第二条只在第一条没材料时才用得上。"""
    seen: dict[str, Hit] = {}
    for query in (f"{company} 主营业务 收入构成", f"{company} 是做什么的"):
        try:
            hits = searcher.search(query)
        except OSError as err:
            log.warning("判断行业的检索失败：%s", err)
            continue
        for hit in hits:
            seen.setdefault(hit.url, hit)
        if len(seen) >= 5:
            break
    return judge_by_materials(company, tuple(seen.values()), llm)


@dataclass
class GuessCache:
    """按公司名存一份。同一家公司一天问十次，答案不该变，钱也不该付十次。"""

    root: Path
    ttl_days: int = GUESS_TTL_DAYS

    def _path(self, company: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in company).strip()
        return self.root / f"{safe or '_'}.json"

    def load(self, company: str, today: date | None = None) -> IndustryGuess | None:
        path = self._path(company)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            saved = date.fromisoformat(str(data["saved_at"]))
        except (OSError, ValueError, KeyError):
            return None
        if ((today or date.today()) - saved).days > self.ttl_days:
            return None
        return IndustryGuess(
            industry=str(data.get("industry") or ""),
            reason=str(data.get("reason") or ""),
            urls=tuple(data.get("urls") or ()),
            confident=bool(data.get("confident")),
        )

    def save(self, company: str, guess: IndustryGuess) -> None:
        path = self._path(company)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "saved_at": date.today().isoformat(),
            "industry": guess.industry,
            "reason": guess.reason,
            "urls": list(guess.urls),
            "confident": guess.confident,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
