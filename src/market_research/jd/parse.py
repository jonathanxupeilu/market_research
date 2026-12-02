"""把 JD 正文解析成结构化草案。

约束一条：**模型只负责抽取，不负责补充。** 读不到就留空，由 missing 记录，
绝不允许它凭常识把公司名、行业名编出来。
"""

from __future__ import annotations

import json
import re
from typing import Any

from .models import Draft, Kind, LlmClient

SYSTEM_PROMPT = """你是招聘信息抽取器。从用户给出的 JD 正文中抽取字段，只输出 JSON。

输出格式：
{
  "company": "公司名，找不到就空字符串",
  "industry": "公司主要收入来源所处行业，找不到就空字符串",
  "position": "岗位名称，找不到就空字符串",
  "responsibilities": ["职责条目，每条压缩到 30 字以内"],
  "requirements": ["任职要求条目，每条压缩到 30 字以内"]
}

硬性规则：
1. 只抽取正文中明确写出的内容，禁止根据常识补充或推测。
2. 职责与要求必须压缩成要点，不要整段复述原文。
3. 正文没写的字段留空字符串或空数组，不要填「未知」「N/A」。
4. 不要输出 JSON 以外的任何文字。"""

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _load_json(raw: str) -> dict[str, Any]:
    """模型爱包代码块、爱加前言。这里做最宽进的处理，取第一个完整对象。"""
    cleaned = _FENCE.sub("", raw).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"模型没有返回 JSON：{raw[:200]}")
    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型返回的 JSON 不是对象")
    return data


def _as_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_items(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    items = [str(v).strip() for v in value if str(v).strip()]
    return tuple(items)


class JdParser:
    """一次解析只调一次模型。draft 模式不检索、不撰写，成本可忽略。"""

    def __init__(self, llm: LlmClient) -> None:
        self._llm = llm

    def parse(self, text: str, ref: str, kind: Kind = "text") -> Draft:
        body = text.strip()
        if not body:
            raise ValueError("JD 正文为空，无法解析")

        raw = self._llm.complete(system=SYSTEM_PROMPT, user=body)
        data = _load_json(raw)

        company = _as_text(data.get("company"))
        industry = _as_text(data.get("industry"))
        position = _as_text(data.get("position"))
        responsibilities = _as_items(data.get("responsibilities"))
        requirements = _as_items(data.get("requirements"))

        missing: list[str] = []
        if not company:
            missing.append("公司")
        if not industry:
            missing.append("行业")
        if not position:
            missing.append("岗位名称")
        if not responsibilities:
            missing.append("职责条目")
        if not requirements:
            missing.append("任职要求")

        return Draft(
            company=company,
            industry=industry,
            position=position,
            responsibilities=responsibilities,
            requirements=requirements,
            missing=tuple(missing),
            kind=kind,
            source_ref=ref,
        )
