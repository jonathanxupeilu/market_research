"""行业层的数据模型。

一条规矩贯穿全部结构：**没有来源的内容不许存在**。所以「有结论」必须有正文，
「无公开信息」不许有正文、但必须说明缺什么 —— 空着不算诚实，只是没交代。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Status = Literal["有结论", "无公开信息", "不适用"]

# 五力五格 + 上下游 + 行业趋势 + 画布九格。缺任何一格，报告就会出现整块空白。
PORTER_CELLS: tuple[str, ...] = (
    "供应商议价能力",
    "购买者议价能力",
    "新进入者威胁",
    "替代品威胁",
    "同业竞争强度",
)

CANVAS_CELLS: tuple[str, ...] = (
    "客户细分",
    "价值主张",
    "渠道通路",
    "客户关系",
    "收入来源",
    "核心资源",
    "关键业务",
    "关键合作方",
    "成本结构",
)

STRUCTURE_CELLS: tuple[str, ...] = ("行业趋势", "上下游")

REQUIRED_CELLS: tuple[str, ...] = STRUCTURE_CELLS + PORTER_CELLS + CANVAS_CELLS


@dataclass(frozen=True)
class Hit:
    """一次检索返回的网页。content 是搜索服务给的摘要，不是全文。"""

    title: str
    url: str
    content: str
    score: float = 0.0


@dataclass(frozen=True)
class Fact:
    """一条可核对的事实。

    quote 必须是来源原文的片段，claim 里的每个数字都必须在 quote 里出现。
    这条约束是整份报告可信度的支点：模型编一个数字容易，编一个含该数字的
    真实引文很难。
    """

    claim: str
    url: str
    quote: str
    year: int | None = None
    metric: str | None = None
    is_summary: bool = False
    """来源只拿到摘要而非全文。引用机构报告时必须标出来，否则等于欺骗读者。"""


@dataclass(frozen=True)
class Cell:
    """一个必须交代的格子。"""

    name: str
    status: Status
    text: str = ""
    facts: tuple[Fact, ...] = ()
    note: str = ""
    """无公开信息或不适用时，说明缺什么、为什么。不写就等于没交代。"""


@dataclass(frozen=True)
class Violation:
    """一处违反信任规则的地方。有违规就不许出报告。"""

    cell: str
    detail: str


@dataclass(frozen=True)
class IndustryLayer:
    industry: str
    cells: tuple[Cell, ...]
    hits: tuple[Hit, ...] = field(default_factory=tuple)
    """本次检索的全部结果。事实的 url 必须落在这个集合里，挡住模型凭印象编链接。"""

    def cell(self, name: str) -> Cell | None:
        return next((c for c in self.cells if c.name == name), None)

    @property
    def fact_count(self) -> int:
        return sum(len(c.facts) for c in self.cells)
