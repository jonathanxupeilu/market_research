"""报告的数据结构。

只保留渲染需要的东西：一段结论、一组事实、一条缺口说明。
「七段报告」是内容的组织方式，不是数据结构 —— 一套渲染器吃这个结构，
想加一节就加一条 Section，不需要改模板。
"""

from __future__ import annotations

from dataclasses import dataclass, field

Status = str  # 有结论 | 无公开信息 | 不适用


@dataclass(frozen=True)
class FactView:
    claim: str
    url: str
    quote: str
    source_title: str = ""
    year: int | None = None
    metric: str | None = None
    is_summary: bool = True


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    status: Status
    body: str = ""
    facts: tuple[FactView, ...] = ()
    note: str = ""
    subtitle: str = ""
    """小节副标题，例如「这改变了什么判断」。"""


@dataclass(frozen=True)
class Unresolved:
    question: str
    need: str


@dataclass(frozen=True)
class Report:
    company: str
    role: str
    industry: str
    version: str
    generated_at: str
    sections: tuple[Section, ...] = field(default_factory=tuple)
    unresolved: tuple[Unresolved, ...] = field(default_factory=tuple)
    highlights: tuple[str, ...] = field(default_factory=tuple)
    """一页精华里的 3 条判断。空着就整块不渲染，不写「待补充」。"""
