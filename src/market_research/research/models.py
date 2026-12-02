"""行业层的数据模型。

一条规矩贯穿全部结构：**没有来源的内容不许存在**。所以「有结论」必须有正文，
「无公开信息」不许有正文、但必须说明缺什么 —— 空着不算诚实，只是没交代。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Status = Literal["有结论", "无公开信息", "不适用", "未做实测"]
"""四种状态，最后一种专门留给「我们没去测」，不许和「查不到」混为一谈：
前者是工作没做，后者是世界没给答案，读者需要分得清。"""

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

# 公司层三格。行业层回答「这个行业怎么样」，公司层回答「这家公司在里面站哪」。
# 只留三格是刻意的：投递用的报告里，公司部分写长了就成了企业宣传稿。
COMPANY_CELLS: tuple[str, ...] = ("公司位置", "业务构成", "近期动作")

PRODUCT_CELL = "产品优缺点"
"""这一格不给结论 —— 没做过实测就不该有判断。它永远是「未做实测」状态。"""

PRODUCT_UNMEASURED_NOTE = (
    "未做产品实测，本节不给结论。不是查不到，是本 demo 没做：需要注册体验、"
    "竞品对照、用户访谈三件事，缺一件就只是二手印象。"
    "要补的话按五层逐层验证 —— 战略层：目标人群与取舍是否自洽；"
    "范围层：功能边界与 JD 里点名的能力是否对齐；"
    "结构层：信息架构与任务路径能否走通；"
    "框架层：关键控件的状态与反馈是否可预期；"
    "表现层：视觉与文案是否降低理解成本。"
)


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


@dataclass(frozen=True)
class CompanyLayer:
    """公司层。与行业层同构，是为了让校验、缓存、渲染三处都不用写第二套逻辑。"""

    company: str
    industry: str
    cells: tuple[Cell, ...]
    hits: tuple[Hit, ...] = field(default_factory=tuple)

    def cell(self, name: str) -> Cell | None:
        return next((c for c in self.cells if c.name == name), None)

    @property
    def fact_count(self) -> int:
        return sum(len(c.facts) for c in self.cells)


@dataclass(frozen=True)
class Synthesis:
    """两条叙事产物：一页精华的三条判断，和优化建议。

    两者都不允许引入新数字 —— 判断和建议是观点，观点不该穿着数据的外衣。
    这个约束写在 validate.py 里，机器可判。
    """

    highlights: tuple[str, ...] = ()
    suggestions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Note:
    """一条给自己（而非招聘方）的待办：哪块没做到、补它需要什么。"""

    question: str
    need: str


STAGES: tuple[str, ...] = ("导入期", "成长期", "成熟期", "衰退期")
"""产业生命周期四段。只允许这四档 —— 让模型自由发挥，就会出现
「快速成长期后期」这种既没法画在曲线上、也没法反驳的说法。"""


@dataclass(frozen=True)
class Concentration:
    """市场集中度。

    行业里说「份额向头部集中」等于什么都没说 —— 有没有集中、集中到几成，
    要用 CR4 / CR8（前四家、前八家合计份额）这种能对比的口径讲。
    材料没给这个数时，这里就必须是 None，渲染层写「未披露」，
    不许拿「向头部集中」这种定性话顶上。
    """

    metric: str
    """CR3 / CR4 / CR5 / CR8 / CR10。"""
    value: str
    """带百分号的数值，如 "62.3%"。"""
    scope: str
    """口径：哪个市场、哪一年、按什么排。"""
    fact: Fact

    @property
    def label(self) -> str:
        return f"{self.metric} {self.value}"


@dataclass(frozen=True)
class StageSignal:
    """一条判据：看到了什么，以及能证明它的原句。

    判据不是观点，是观察，所以必须挂着引文 —— 说「渗透率在快速抬升」
    而拿不出原句，就只是把常识换个说法。
    """

    name: str
    text: str
    fact: Fact


@dataclass(frozen=True)
class RdAction:
    """一条产品研发应对。action 说做什么，why 说为什么是现在。"""

    layer: str
    """五层里的哪一层。战略层不进这里 —— 阶段判断本身就是战略层的结论。"""
    action: str
    why: str


@dataclass(frozen=True)
class StageAnalysis:
    stage: str
    reason: str = ""
    signals: tuple[StageSignal, ...] = ()
    actions: tuple[RdAction, ...] = ()
    concentration: Concentration | None = None
    evidence: tuple[Hit, ...] = ()
    """为集中度单独检索到的材料。渲染层拿它补来源标题，不参与事实校验以外的用途。"""
    note: str = ""
    """判不出来时说明缺什么。空着等于没交代。"""

    @property
    def judged(self) -> bool:
        return self.stage in STAGES


@dataclass(frozen=True)
class ChainTier:
    name: str
    """上游 / 中游 / 下游。"""
    role: str
    nodes: tuple[str, ...]


@dataclass(frozen=True)
class ChainAnalysis:
    tiers: tuple[ChainTier, ...] = ()

    @property
    def complete(self) -> bool:
        return tuple(t.name for t in self.tiers) == ("上游", "中游", "下游")


@dataclass(frozen=True)
class IndustryAnalysis:
    """两个从已验证结论里长出来的视图。

    它们不引入新事实：生命周期判据要挂回原有引文，价值链的节点名
    必须能在材料里找到原文。所以这两个视图可以缓存、可以重算，
    但永远不会比行业层更「敢说」。
    """

    stage: StageAnalysis | None = None
    chain: ChainAnalysis | None = None


@dataclass(frozen=True)
class Security:
    """一只可查财务的证券。market 决定用哪套报表接口。"""

    code: str
    name: str
    market: str
    """美股 / 港股 / A股。"""
    secucode: str
    """接口里的唯一键：NIO.N / 09866.HK / 002594.SZ。"""


@dataclass(frozen=True)
class FinancePeriod:
    """一期财报。字段全部来自接口，没给就是 None —— 不补零、不插值。"""

    label: str
    report_date: str
    revenue: float | None = None
    revenue_yoy: float | None = None
    gross_margin: float | None = None
    net_margin: float | None = None
    net_profit: float | None = None
    roe: float | None = None
    debt_ratio: float | None = None
    currency: str = "CNY"


@dataclass(frozen=True)
class Segment:
    """一块业务收入。名字直接用接口给的科目名，不改写成「整车 / 服务」——
    那种改写是解释，解释放正文，数字这一层只搬运。
    """

    name: str
    revenue: float
    share: float | None = None
    """占总营收的比例，百分数。接口没给就自己算，算不出来就是 None。"""
    gross_margin: float | None = None


@dataclass(frozen=True)
class RDSpend:
    """研发投入。A 股给的是「研发投入」（含资本化），美港股只有利润表里的「研发费用」。"""

    amount: float
    label: str
    """哪一期。研发投入不是每期都披露，必须写清是哪一期，否则会被当成本期数。"""
    revenue_share: float | None = None
    people: int | None = None
    is_total: bool = True
    """True = 研发投入（含资本化）；False = 研发费用（当期费用化）。"""


@dataclass(frozen=True)
class TrendYear:
    """一个完整年度。季度口径三家不一样（A 股给累计、美股给单季），
    年度是唯一能横着比的刻度，所以历年趋势一律按年报。
    """

    year: str
    revenue: float
    rd: float | None = None
    rd_yoy: float | None = None
    capex: float | None = None
    """购建固定资产等长期资产支付的现金。接口三个市场的正负号不一致，这里统一成正数。"""
    ocf: float | None = None
    """经营活动现金流量净额。"""
    currency: str = "CNY"

    @property
    def fcf(self) -> float | None:
        """自由现金流 = 经营现金流 − 资本开支。自己减，接口不直接给。"""
        if self.ocf is None or self.capex is None:
            return None
        return self.ocf - self.capex


@dataclass(frozen=True)
class RDPeople:
    """研发人员占比。只有 A 股披露这两个数，美港股不披露。"""

    people: int
    total: int
    ratio: float
    label: str


@dataclass(frozen=True)
class FinanceLayer:
    """财务层。periods 为空就等于没查到，渲染层据此整块不画。"""

    security: Security
    periods: tuple[FinancePeriod, ...] = ()
    readings: tuple[str, ...] = ()
    segments: tuple[Segment, ...] = ()
    segment_basis: str = ""
    """收入构成的口径，例如「按产品 · 2026 中报」。空字符串表示没有构成数据。"""
    rd: RDSpend | None = None
    trend: tuple[TrendYear, ...] = ()
    """历年趋势，按年份从早到晚。空表示该市场取不到现金流。"""
    rd_people: RDPeople | None = None
    source: Fact | None = None
    note: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.periods)
