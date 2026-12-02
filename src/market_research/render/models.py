"""页面的数据结构。

页面是七个维度，不是一张纸上的二十节。所以这里的结构按维度分组：
生命周期（含趋势）、产业链、五力、画布、公司、财务、建议。
每个维度仍然吃同一套「结论 + 事实 + 缺口」的数据，换的是排布方式。
"""

from __future__ import annotations

from dataclasses import dataclass

Status = str  # 有结论 | 无公开信息 | 不适用 | 未做实测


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
    """一句人话：这一格在问什么。"""
    items: tuple[str, ...] = ()
    """分条内容。有值时正文渲染成编号列表。"""

    @property
    def fact_count(self) -> int:
        return len(self.facts)


@dataclass(frozen=True)
class SignalView:
    """生命周期的一条判据：观察到什么，凭哪句话。"""

    name: str
    text: str
    fact: FactView


@dataclass(frozen=True)
class ActionView:
    layer: str
    action: str
    why: str


@dataclass(frozen=True)
class StageView:
    stage: str
    reason: str = ""
    signals: tuple[SignalView, ...] = ()
    actions: tuple[ActionView, ...] = ()
    concentration: ConcentrationView | None = None
    note: str = ""

    @property
    def judged(self) -> bool:
        return self.stage in ("导入期", "成长期", "成熟期", "衰退期")


@dataclass(frozen=True)
class TierView:
    name: str
    role: str
    nodes: tuple[str, ...]


@dataclass(frozen=True)
class MetricView:
    """财务指标卡。value 是排好版的数字，delta 是同比，都不在这里算。"""

    label: str
    value: str
    delta: str = ""
    note: str = ""


@dataclass(frozen=True)
class PeriodView:
    """趋势图上的一期。label 是横轴标签。"""

    label: str
    revenue: float | None
    gross_margin: float | None
    currency: str = "CNY"


@dataclass(frozen=True)
class SegmentView:
    """一块业务的收入。金额和占比都已在适配层格式化好，模板只管摆。"""

    name: str
    revenue: str
    share: str
    ratio: float
    """占比数值，用来画堆叠条的宽度。"""
    gross_margin: str = ""


@dataclass(frozen=True)
class RDView:
    """研发投入。每期不一定披露，所以期次一定要跟着走。"""

    amount: str
    share: str
    people: str
    label: str
    basis: str
    """「研发投入（含资本化）」或「研发费用（当期费用化）」。"""
    people_ratio: str = ""
    """研发人员占员工总数。只有 A 股披露，别的市场留空。"""


@dataclass(frozen=True)
class TrendRowView:
    """一个年度的一行。金额都已格式化成「¥106.0 亿」，模板只管对齐和上色。"""

    year: str
    revenue: str
    rd: str
    rd_yoy: str
    capex: str
    ocf: str
    fcf: str


@dataclass(frozen=True)
class ReadCard:
    """推演链上的一格：从数字走到「对研发团队、对我这个岗位意味着什么」。

    每一格都要自报成色 —— 财务数是接口给的，战略是推的，能不能干活是我的主张，
    三者混在一起写，读者就分不清哪句能核、哪句该质疑。
    """

    label: str
    title: str
    text: str
    kind: str = "推断"
    basis: str = ""
    """这一格是靠什么推出来的：哪几个数、或者岗位描述里的哪句话。

    没有依据的判断和瞎猜长得一模一样，读者没法分辨。所以依据不许省 ——
    写不出依据的那一格，就该删掉，而不是让成色标签替它担保。
    """


@dataclass(frozen=True)
class FinanceRead:
    """财务分析的落点。结论在前，下面是从数字推到「我」的链子。"""

    claim: str
    cards: tuple[ReadCard, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class FinanceView:
    """财务分析块。periods 为空时这一块不画。"""

    name: str
    market: str
    metrics: tuple[MetricView, ...] = ()
    periods: tuple[PeriodView, ...] = ()
    readings: tuple[str, ...] = ()
    shift: str = ""
    """一句话的「钱挪到哪了」，由历年趋势算出来，不是填的。"""
    read: FinanceRead | None = None
    segments: tuple[SegmentView, ...] = ()
    segment_basis: str = ""
    segment_note: str = ""
    rd: RDView | None = None
    trend: tuple[TrendRowView, ...] = ()
    trend_note: str = ""
    source: FactView | None = None
    note: str = ""


@dataclass(frozen=True)
class ConcentrationView:
    """集中度。没有就是 None，页面上写「未披露」，不拿定性话凑。"""

    label: str
    scope: str
    fact: FactView


@dataclass(frozen=True)
class SupportView:
    """一条支撑。必须标明是事实还是推断 —— 这是金字塔里最要紧的一格。"""

    claim: str
    evidence: str = ""
    kind: str = "推断"


@dataclass(frozen=True)
class ProductJudgement:
    """产品判断。属于「作者观点」，不是检索结论，所以从输入侧填，在生成时定稿。

    判断本身查不到，允许写示意值；但每条支撑要自报是事实还是推断。
    """

    claim: str
    supports: tuple[SupportView, ...] = ()
    is_sample: bool = False
    """含示意数字。页脚据此固定声明「标 * 的数字为示意值」。"""


@dataclass(frozen=True)
class Report:
    company: str
    role: str
    industry: str
    version: str
    generated_at: str
    highlights: tuple[str, ...] = ()
    stage: StageView | None = None
    trend: Section | None = None
    chain: tuple[TierView, ...] = ()
    chain_section: Section | None = None
    porter: tuple[Section, ...] = ()
    canvas: tuple[Section, ...] = ()
    company_sections: tuple[Section, ...] = ()
    product: ProductJudgement | None = None
    finance: FinanceView | None = None
    suggestions: Section | None = None

    def facts(self) -> tuple[FactView, ...]:
        """全部来源，按首次出现排序并去重。附录和「共 N 条材料」都从这里来。"""
        seen: dict[FactView, None] = {}
        sections = [*self.porter, *self.canvas, *self.company_sections]
        for section in [self.trend, self.chain_section, self.suggestions, *sections]:
            if section is None:
                continue
            for fact in section.facts:
                seen.setdefault(fact, None)
        if self.stage is not None:
            for signal in self.stage.signals:
                seen.setdefault(signal.fact, None)
            if self.stage.concentration is not None:
                seen.setdefault(self.stage.concentration.fact, None)
        if self.finance is not None and self.finance.source is not None:
            seen.setdefault(self.finance.source, None)
        return tuple(seen)
