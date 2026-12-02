"""把研究层的数据装成页面结构。

格子名就是维度名：五力、画布本来就是页面上的一个区块，不需要再发明一套章节名，
否则「16 格」和「七个维度」两套结构迟早对不上。
"""

from __future__ import annotations

from dataclasses import replace

from ..research.finance import money, shift_sentence
from ..research.models import (
    CANVAS_CELLS,
    COMPANY_CELLS,
    PORTER_CELLS,
    PRODUCT_CELL,
    Cell,
    ChainAnalysis,
    CompanyLayer,
    FinanceLayer,
    IndustryAnalysis,
    IndustryLayer,
    StageAnalysis,
    Synthesis,
)
from .models import (
    ActionView,
    ConcentrationView,
    FactView,
    FinanceRead,
    FinanceView,
    MetricView,
    PeriodView,
    ProductJudgement,
    RDView,
    ReadCard,
    Report,
    Section,
    SegmentView,
    SignalView,
    StageView,
    TierView,
    TrendRowView,
)

SUBTITLE_OF: dict[str, str] = {
    "行业趋势": "这个行业正在往哪走",
    "上下游": "谁受制于谁",
    "供应商议价能力": "上游能不能涨价",
    "购买者议价能力": "下游能不能压价",
    "新进入者威胁": "门外还有谁进来",
    "替代品威胁": "被什么替代",
    "同业竞争强度": "里面有多挤",
    "客户细分": "钱从谁身上来",
    "价值主张": "他们为什么买",
    "渠道通路": "怎么送到客户手上",
    "客户关系": "一次交易还是长期关系",
    "收入来源": "靠什么收钱",
    "核心资源": "什么最难复制",
    "关键业务": "必须自己做好的事",
    "关键合作方": "离不开谁",
    "成本结构": "钱花在哪",
    "公司位置": "在行业里站第几排",
    "业务构成": "钱从哪块业务来",
    "近期动作": "最近一年在动什么",
    PRODUCT_CELL: "没实测，就不给结论",
}


def _views(cells: tuple[Cell, ...], titles: dict[str, str]) -> tuple[FactView, ...]:
    return tuple(
        FactView(
            claim=f.claim,
            url=f.url,
            quote=f.quote,
            source_title=titles.get(f.url, f.url),
            year=f.year,
            metric=f.metric,
            is_summary=f.is_summary,
        )
        for cell in cells
        for f in cell.facts
    )


def _section(key: str, cell: Cell, titles: dict[str, str]) -> Section:
    return Section(
        key=key,
        title=cell.name,
        status=cell.status,
        body=cell.text,
        facts=_views((cell,), titles),
        note=cell.note,
        subtitle=SUBTITLE_OF.get(cell.name, ""),
    )


def _one(layer: IndustryLayer, name: str) -> Section | None:
    cell = layer.cell(name)
    if cell is None:
        return None
    titles = {h.url: h.title for h in layer.hits}
    return _section(f"cell-{name}", cell, titles)


def trend_section(layer: IndustryLayer) -> Section | None:
    return _one(layer, "行业趋势")


def chain_section(layer: IndustryLayer) -> Section | None:
    return _one(layer, "上下游")


def _in_order(layer: IndustryLayer, names: tuple[str, ...], prefix: str) -> tuple[Section, ...]:
    titles = {h.url: h.title for h in layer.hits}
    order = {name: i for i, name in enumerate(names)}
    cells = [c for c in layer.cells if c.name in order]
    cells.sort(key=lambda c: order[c.name])
    return tuple(_section(f"{prefix}-{i}", cell, titles) for i, cell in enumerate(cells, start=1))


def porter_sections(layer: IndustryLayer) -> tuple[Section, ...]:
    return _in_order(layer, PORTER_CELLS, "porter")


def canvas_sections(layer: IndustryLayer) -> tuple[Section, ...]:
    return _in_order(layer, CANVAS_CELLS, "canvas")


def company_sections(layer: CompanyLayer) -> tuple[Section, ...]:
    """公司三格 + 一格固定留白。留白也进页面，因为「没做」本身就是要交代的信息。"""
    titles = {h.url: h.title for h in layer.hits}
    order = {name: i for i, name in enumerate(COMPANY_CELLS)}
    cells = [c for c in layer.cells if c.name in order]
    cells.sort(key=lambda c: order[c.name])
    # 产品那一格不在这里：它属于输入侧（作者判断），由 report.product 单独渲染。
    # 检索能查到的只有「公开说了什么」，查不到「用过之后怎么样」。
    return tuple(_section(f"company-{i}", cell, titles) for i, cell in enumerate(cells, start=1))


def stage_view(stage: StageAnalysis | None, layer: IndustryLayer) -> StageView | None:
    if stage is None:
        return None
    titles = {h.url: h.title for h in layer.hits}
    return StageView(
        stage=stage.stage,
        reason=stage.reason,
        note=stage.note,
        concentration=concentration_view(stage, titles),
        signals=tuple(
            SignalView(
                name=s.name,
                text=s.text,
                fact=FactView(
                    claim=s.fact.claim,
                    url=s.fact.url,
                    quote=s.fact.quote,
                    source_title=titles.get(s.fact.url, s.fact.url),
                    year=s.fact.year,
                    metric=s.fact.metric,
                    is_summary=s.fact.is_summary,
                ),
            )
            for s in stage.signals
        ),
        actions=tuple(ActionView(layer=a.layer, action=a.action, why=a.why) for a in stage.actions),
    )


def concentration_view(
    stage: StageAnalysis | None, titles: dict[str, str]
) -> ConcentrationView | None:
    if stage is None or stage.concentration is None:
        return None
    c = stage.concentration
    return ConcentrationView(
        label=c.label,
        scope=c.scope,
        fact=FactView(
            claim=c.fact.claim,
            url=c.fact.url,
            quote=c.fact.quote,
            source_title=titles.get(c.fact.url, c.fact.url),
            year=c.fact.year,
            metric=c.fact.metric,
            is_summary=c.fact.is_summary,
        ),
    )


def _segment_note(layer: FinanceLayer) -> str:
    """收入构成这一节的口径限制，写在面板里。

    这里必须直说粒度：美股港股只有「主营 / 其他」两分，
    读者拿着「主营收入 90.7%」很难判断到底是车还是服务，
    与其让他猜，不如写清接口只到这一层。
    """
    if not layer.segments:
        return ""
    if layer.security.market == "A股":
        latest = layer.periods[0]
        if layer.segment_basis and latest.report_date[:7] not in layer.segment_basis:
            return "按产品口径来自最近一期定期报告，与上方营收卡不是同一报告期。"
        return ""
    return "接口只披露主营与其他业务两分；更细的整车 / 服务拆分在年报附注，未取。"


def _pct(before: float | None, after: float | None) -> str:
    """区间变化，带符号。拿不到就返回空串 —— 空串在上层会被整句省掉，不占位。"""
    if not before or after is None:
        return ""
    change = (after / before - 1) * 100
    if abs(change) < 0.5:
        return "基本持平"
    return f"{change:+.0f}%"


def _share(part: float | None, whole: float | None) -> str:
    if not part or not whole:
        return ""
    return f"{part / whole * 100:.0f}%"


# JD 职责的三种落点。分类是固定的，落到哪一类由关键词决定 ——
# 这样「这个岗位在干什么」这句话永远能追回原文，不是凭印象写的。
_JD_KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("场景", ("场景", "任务", "需求", "体验", "对话", "入口", "用户")),
    ("交付", ("落地", "协同", "客户端", "服务端", "排期", "上线", "交付", "量产")),
    ("兜底", ("降级", "澄清", "失败", "反馈", "评估", "数据", "质量", "权限", "隐私")),
)
_TRAINING_WORDS = ("模型", "训练", "微调", "算法")


def _jd_counts(items: tuple[str, ...]) -> tuple[dict[str, int], int]:
    counts = {name: 0 for name, _ in _JD_KINDS}
    for item in items:
        for name, words in _JD_KINDS:
            if any(w in item for w in words):
                counts[name] += 1
    trained = sum(1 for item in items if any(w in item for w in _TRAINING_WORDS))
    return counts, trained


def finance_read(
    layer: FinanceLayer | None, responsibilities: tuple[str, ...] = ()
) -> FinanceRead | None:
    """财务的落点：这笔钱对研发团队、对这个岗位意味着什么。

    固定范式，不是自由发挥 —— 每一格只做两件事：引用算出来的数、引用 JD 原文。
    所以同一份输入跑两次得到同一段话，换一家公司数字变了句子跟着变，
    而句式、格数、每格问的问题都不变。这也是为什么它不需要人来填：
    填空式的判断，人写和模板写的信息量是一样的，模板还不会顺手编一个数。
    """
    if layer is None or len(layer.trend) < 2:
        return None

    trend = layer.trend
    end = trend[-1]
    # 起点必须和上面那句「钱挪到哪了」用同一个刻度：研发峰值年。
    # 各取各的区间，同一页会出现「capex -58%」和「capex +49%」两句相反的话，
    # 读者只会认为整页都在编。
    peak = max((t for t in trend if t.rd is not None), key=lambda t: t.rd or 0.0, default=None)
    start = peak if peak is not None and peak.year != end.year else trend[0]
    if start.year == end.year:
        return None
    rd_word = "研发投入" if (layer.rd is None or layer.rd.is_total) else "研发费用"
    span = f"{start.year}→{end.year}"

    rd_d = _pct(start.rd, end.rd)
    capex_d = _pct(start.capex, end.capex)
    rev_d = _pct(start.revenue, end.revenue)
    rate_start = _share(start.rd, start.revenue)
    rate_end = _share(end.rd, end.revenue)
    multiple = f"{end.revenue / start.revenue:.1f}" if start.revenue else ""
    rd_down = bool(start.rd and end.rd and end.rd < start.rd)
    capex_down = bool(start.capex and end.capex and end.capex < start.capex)
    rev_up = bool(start.revenue and end.revenue and end.revenue > start.revenue)

    moves = [f"{rd_word} {rd_d}" if rd_d else "", f"资本开支 {capex_d}" if capex_d else ""]
    moves_text = "、".join(m for m in moves if m)
    if not moves_text:
        return None

    if rd_down and capex_down and rev_up:
        claim = f"{moves_text}，营收却 {rev_d}：花法换了，不是规模缩了。"
        strategy = (
            f"两手同时收：资本开支 {capex_d}、{rd_word} {rd_d}，营收却 {rev_d}。"
            "钱不是走了，是从「扩产能、铺车型」转到「把已经建成的东西卖出更多钱」。"
            "接下来能拿到预算的，是能直接换成单车收入或毛利的方向。"
        )
    elif capex_d and not capex_down:
        claim = f"{moves_text}，营收 {rev_d}：还在铺产能的阶段，花钱先保交付。"
        strategy = (
            f"资本开支还在加（{capex_d}），说明产能和平台没铺完；"
            f"{rd_word} {rd_d}、营收 {rev_d}。这个阶段的钱有先后：先保交付，"
            "再决定研发往哪个方向加，所以能挤进预算的都是直接对着交付节点的项目。"
        )
    elif rev_up:
        claim = f"{moves_text}，营收 {rev_d}：两边同向，还看不到收手的信号。"
        strategy = (
            f"{moves_text}，营收 {rev_d}，投入和规模同向。"
            "没出现「收投入换利润」的迹象，判断这家公司在赌什么，得看它把钱加在哪个方向，"
            "而不是看总量。"
        )
    else:
        claim = f"{moves_text}，营收 {rev_d}：一部分在收、一部分在投。"
        strategy = (
            f"{moves_text}，营收 {rev_d}。三组数没有同向变化，"
            "说明这家公司同时在收一部分、投一部分；具体落在哪条业务线，要看分部数据。"
        )

    cards: list[ReadCard] = [
        ReadCard(
            label="战略",
            title="公司在赌什么",
            text=strategy,
            kind="推断",
            basis=f"{rd_word} {rd_d} · 资本开支 {capex_d} · 营收 {rev_d}（{span} 年报）",
        )
    ]

    efficiency = ""
    if start.rd and end.rd and start.revenue and end.revenue:
        efficiency = f"{(end.revenue / end.rd) / (start.revenue / start.rd):.1f}"

    if rd_down and rev_up and multiple and rate_start and rate_end:
        # 说「产出效率」而不是「同一批人」：人数是猜的，钱和营收是算的。
        team = (
            f"{rd_word} {rd_d}，营收 {rev_d}：{rd_word}占营收从 {rate_start} 降到 {rate_end}"
            + (f"，每 1 元投入对应的营收涨到 {efficiency} 倍" if efficiency else "")
            + "。能省的地方只有两处——把靠人力堆的规则换成模型，"
            "把验证从「跑通 demo」换成「上车后扛不扛得住」。所以考核不会停在模型分数上。"
        )
    elif rate_start and rate_end:
        team = (
            f"{rd_word}占营收 {rate_start} → {rate_end}，营收 {rev_d}。"
            "盘子没缩，压力就不在「少花钱」，而在「这批投入要多快变成能交付的东西」。"
        )
    else:
        team = (
            f"{moves_text}，营收 {rev_d}。研发的费用率没披露到能算的程度，"
            "只能读到总量变化：总量在收，团队压力在提效；总量在加，压力在出活。"
        )
    team_basis = f"{rd_word} {rd_d} · 营收 {rev_d}"
    if rate_start and rate_end:
        team_basis = f"{rd_word}占营收 {rate_start} → {rate_end}"
        if efficiency:
            team_basis += f" · 每元投入产出 {efficiency} 倍"
    cards.append(
        ReadCard(
            label="团队",
            title="团队会被怎么要求",
            text=team,
            kind="推断",
            basis=team_basis,
        )
    )

    if responsibilities:
        counts, trained = _jd_counts(responsibilities)
        total = len(responsibilities)
        # 结句跟着实际条数走：一条没提模型，和有一半在提模型，是两种岗位。
        if trained == 0:
            tail = "，一条没写训练模型"
            closing = "要交付的是链路，不是模型——"
        elif trained * 3 <= total:
            tail = f"，只有 {trained} 条提到模型"
            closing = "重心还是在链路上，模型只是其中一段——"
        else:
            tail = f"，{trained} 条提到模型"
            closing = "要自己碰模型，但链路仍得有人收口——"
        cards.append(
            ReadCard(
                label="我",
                title="我能接住哪一段",
                text=(
                    f"JD 的 {total} 条职责里，落到场景与任务流的 {counts['场景']} 条、"
                    f"跨端落地的 {counts['交付']} 条"
                    + (f"、兜底与数据质量的 {counts['兜底']} 条" if counts["兜底"] else "")
                    + f"（一条可落进多类）{tail}。"
                    f"{closing}所以第一件事是把 agent 收成两三个能闭环的车内任务，"
                    "第二件事是把完成率、接管率、首次响应延迟、离线可用率的口径在开工前定死。"
                ),
                kind="推断",
                basis=(
                    f"JD 职责原文 {total} 条 · 场景 {counts['场景']} / 交付 {counts['交付']}"
                    f" / 兜底与数据 {counts['兜底']} · 提模型的 {trained} 条"
                ),
            )
        )

    note = (
        "这三格按固定范式生成：只引用本页数字和 JD 原文，不引入外部假设。"
        "数字变，句子跟着变；句式与格数不变。"
    )
    if not responsibilities:
        note += "「我」那一格要有 JD 职责才能生成，本次没有 JD 输入，所以只到「团队」。"
    return FinanceRead(claim=claim, cards=tuple(cards), note=note)


def finance_view(layer: FinanceLayer | None) -> FinanceView | None:
    """财务块。查不到就返回 None，页面少一块，不用占位数填空。"""
    if layer is None or not layer.ok:
        return None
    periods = layer.periods
    latest = periods[0]
    prev = next(
        (
            p
            for p in periods
            if p.report_date[:4] == str(int(latest.report_date[:4]) - 1)
            and p.report_date[4:] == latest.report_date[4:]
        ),
        None,
    )

    metrics: list[MetricView] = [
        MetricView(
            label="营收",
            value=money(latest.revenue, latest.currency),
            delta=f"同比 {latest.revenue_yoy:+.1f}%" if latest.revenue_yoy is not None else "",
        )
    ]
    if latest.gross_margin is not None:
        delta = ""
        if prev is not None and prev.gross_margin is not None:
            diff = latest.gross_margin - prev.gross_margin
            delta = f"较去年同期 {diff:+.1f}pct"
        metrics.append(MetricView(label="毛利率", value=f"{latest.gross_margin:.1f}%", delta=delta))
    if latest.net_profit is not None:
        metrics.append(
            MetricView(
                label="归母净利",
                value=money(latest.net_profit, latest.currency),
                delta="仍未转正" if latest.net_profit < 0 else "已转正",
            )
        )
    if latest.debt_ratio is not None:
        metrics.append(
            MetricView(
                label="资产负债率",
                value=f"{latest.debt_ratio:.1f}%",
                delta="高杠杆" if latest.debt_ratio >= 80 else "可控",
            )
        )

    source = layer.source
    return FinanceView(
        name=layer.security.name,
        market=layer.security.market,
        metrics=tuple(metrics),
        periods=tuple(
            PeriodView(
                label=p.label,
                revenue=p.revenue,
                gross_margin=p.gross_margin,
                currency=p.currency,
            )
            for p in reversed(periods)
        ),
        readings=layer.readings,
        shift=shift_sentence(
            layer.trend, "研发投入" if (layer.rd is None or layer.rd.is_total) else "研发费用"
        ),
        segments=tuple(
            SegmentView(
                name=s.name,
                revenue=money(s.revenue, latest.currency),
                share=f"{s.share:.1f}%" if s.share is not None else "—",
                ratio=s.share or 0.0,
                gross_margin=(
                    f"毛利率 {s.gross_margin:.1f}%" if s.gross_margin is not None else ""
                ),
            )
            for s in layer.segments
        ),
        segment_basis=layer.segment_basis,
        segment_note=_segment_note(layer),
        trend=tuple(
            TrendRowView(
                year=t.year,
                revenue=money(t.revenue, t.currency),
                rd=money(t.rd, t.currency),
                rd_yoy=f"{t.rd_yoy:+.1f}%" if t.rd_yoy is not None else "—",
                capex=money(t.capex, t.currency),
                ocf=money(t.ocf, t.currency),
                fcf=money(t.fcf, t.currency),
            )
            for t in layer.trend
        ),
        trend_note=(
            "年度口径，只取年报"
            if layer.trend
            else ""
        ),
        rd=(
            RDView(
                amount=money(layer.rd.amount, latest.currency),
                share=(
                    f"占营收 {layer.rd.revenue_share:.1f}%"
                    if layer.rd.revenue_share is not None
                    else "占营收 —"
                ),
                people=f"{layer.rd.people:,} 人" if layer.rd.people else "",
                people_ratio=(
                    f"占员工 {layer.rd_people.ratio:.1f}%（{layer.rd_people.total:,} 人）"
                    if layer.rd_people is not None
                    else ""
                ),
                label=layer.rd.label,
                basis="研发投入（含资本化）" if layer.rd.is_total else "研发费用（当期费用化）",
            )
            if layer.rd is not None
            else None
        ),
        source=(
            FactView(
                claim=source.claim,
                url=source.url,
                quote=source.quote,
                source_title=f"东方财富 F10 · {layer.security.market}",
                year=int(latest.report_date[:4]) if latest.report_date else None,
                metric=source.metric,
                is_summary=source.is_summary,
            )
            if source is not None
            else None
        ),
        note=layer.note,
    )


def chain_view(chain: ChainAnalysis | None) -> tuple[TierView, ...]:
    if chain is None or not chain.complete:
        return ()
    return tuple(TierView(name=t.name, role=t.role, nodes=t.nodes) for t in chain.tiers)


def suggestion_section(synthesis: Synthesis) -> Section | None:
    """优化建议。没有建议就返回 None，不渲染空块、也不写「待补充」。"""
    if not synthesis.suggestions:
        return None
    return Section(
        key="suggestions",
        title="优化建议",
        status="有结论",
        items=synthesis.suggestions,
        subtitle="按五层归因，每条指明改哪个东西",
    )


def build(
    *,
    company: str,
    role: str,
    industry: str,
    version: str,
    generated_at: str,
    layer: IndustryLayer,
    company_layer: CompanyLayer,
    synthesis: Synthesis,
    analysis: IndustryAnalysis,
    finance: FinanceLayer | None = None,
    product: ProductJudgement | None = None,
    responsibilities: tuple[str, ...] = (),
) -> Report:
    fin = finance_view(finance)
    # 财务的落点按固定范式算，不由人填：三格只引用本页数字和 JD 原文。
    # 同样的输入永远得到同样的话，也顺手堵掉了「填一段看着像分析的话」这条路 ——
    # 判断力该体现在产品判断那节，不该体现在替财务编结论。
    if fin is not None:
        fin = replace(fin, read=finance_read(finance, responsibilities))
    return Report(
        company=company,
        role=role,
        industry=industry,
        version=version,
        generated_at=generated_at,
        highlights=synthesis.highlights,
        stage=stage_view(analysis.stage, layer),
        trend=trend_section(layer),
        chain=chain_view(analysis.chain),
        chain_section=chain_section(layer),
        porter=porter_sections(layer),
        canvas=canvas_sections(layer),
        company_sections=company_sections(company_layer),
        product=product,
        finance=fin,
        suggestions=suggestion_section(synthesis),
    )
