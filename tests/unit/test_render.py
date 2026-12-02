"""页面渲染。

这一层唯一的职责：把结构化数据变成一个能看、能打印的页面。
规则只有两条：
- 默认只给结论，细节收起来（五力、画布、来源都是折叠的）
- 「无公开信息」「未做实测」的格子只能显示缺口说明，不许显示正文
"""

from __future__ import annotations

from market_research.render.models import (
    ActionView,
    FactView,
    Report,
    Section,
    SignalView,
    StageView,
    TierView,
)


def make_fact() -> FactView:
    return FactView(
        claim="2025 年销量 1649 万辆",
        url="https://a.example/1",
        quote="2025 年的 1649 万辆",
        source_title="行业数据",
        year=2024,
    )


def make_report(**overrides: object) -> Report:
    fact = make_fact()
    base = dict(
        company="蔚来 NIO",
        role="AI 产品经理－端侧智能体方向",
        industry="智能电动车",
        version="定制版",
        generated_at="2026-12-02T11:00:00+08:00",
        highlights=("判断一", "判断二", "判断三"),
        stage=StageView(
            stage="成长期",
            reason="渗透率快速抬升，玩家仍在涌入。",
            signals=(
                SignalView(name="渗透率", text="新能源渗透率持续抬升。", fact=fact),
                SignalView(name="集中度", text="头部份额仍在变化。", fact=fact),
            ),
            actions=(ActionView(layer="范围层", action="把范围收到一条主线", why="标准未固化"),),
        ),
        trend=Section(
            key="trend",
            title="行业趋势",
            status="有结论",
            body="电动化与智能化双轮驱动，竞争焦点转向体验。",
            facts=(fact,),
        ),
        chain=(
            TierView(name="上游", role="卖零部件", nodes=("动力电池", "车规芯片")),
            TierView(name="中游", role="造整车", nodes=("整车", "智驾系统")),
            TierView(name="下游", role="卖服务", nodes=("补能", "软件订阅")),
        ),
        chain_section=Section(key="chain", title="上下游", status="有结论", body="上游议价强。"),
        porter=(
            Section(
                key="p1",
                title="供应商议价能力",
                status="有结论",
                body="电池与芯片占成本过半。",
                facts=(fact,),
                subtitle="上游能不能涨价",
            ),
            Section(
                key="p2",
                title="替代品威胁",
                status="无公开信息",
                note="缺替代品渗透率数据。",
                subtitle="被什么替代",
            ),
        ),
        canvas=(
            Section(key="c1", title="客户细分", status="有结论", body="集中在十万到四十万区间。"),
            Section(key="c2", title="核心资源", status="无公开信息", note="缺研发投入拆分。"),
        ),
        company_sections=(
            Section(
                key="co1",
                title="公司位置",
                status="有结论",
                body="高端纯电份额靠前。",
                subtitle="在行业里站第几排",
            ),
            Section(
                key="co2",
                title="产品优缺点",
                status="未做实测",
                note="未做产品实测，本节不给结论。",
                subtitle="没实测，就不给结论",
            ),
        ),
        suggestions=Section(
            key="sug",
            title="优化建议",
            status="有结论",
            items=("（范围层）把范围收到一条主线", "（表现层）统一状态反馈"),
        ),
    )
    base.update(overrides)
    return Report(**base)  # type: ignore[arg-type]


def render(report: Report | None = None) -> str:
    from market_research.render.html import render_report

    return render_report(report or make_report())


def test_renders_company_role_and_version() -> None:
    html = render()

    assert "蔚来 NIO" in html
    assert "AI 产品经理－端侧智能体方向" in html
    assert "定制版" in html


def test_stage_block_shows_stage_and_its_evidence() -> None:
    html = render()

    assert "成长期" in html
    assert "渗透率" in html
    assert "当前" in html, "曲线上要有当前位置标记"


def test_stage_falls_back_when_undetermined() -> None:
    """判不出来就说判不出来，不许随便挑一段填上。"""
    report = make_report(
        stage=StageView(stage="无法判定", note="材料不足以判定阶段。"),
    )

    html = render(report)

    assert "未判定" in html
    assert "材料不足以判定阶段" in html


def test_rd_actions_sit_next_to_the_stage() -> None:
    html = render()

    assert "研发应对" in html
    assert "把范围收到一条主线" in html
    assert "标准未固化" in html


def test_chain_renders_three_tiers_with_nodes() -> None:
    html = render()

    for text in ("上游", "中游", "下游", "动力电池", "软件订阅"):
        assert text in html


def test_chain_falls_back_to_text_when_not_three_tiers() -> None:
    """只有两段的价值链画出来是断的，不如退回文字。"""
    report = make_report(chain=())

    html = render(report)

    assert "动力电池" not in html
    assert "上游议价强" in html


def test_porter_details_are_collapsed_by_default() -> None:
    """五段一起铺开会盖过判断本身，所以默认只给图，点开才给结论。"""
    html = render()

    assert 'class="fr"' in html, "详情块要在 DOM 里，打印时才展开得出来"
    assert 'class="fr on"' not in html
    assert "点节点看详细" in html
    assert "供应商议价能力" in html and "上游能不能涨价" in html


def test_canvas_uses_classic_nine_grid() -> None:
    html = render()

    assert "grid-area:cs" in html, "客户细分占右列"
    assert "grid-area:kr" in html


def test_gap_cell_shows_note_and_no_body() -> None:
    html = render()

    assert "缺替代品渗透率数据" in html
    assert "gap" in html


def test_sources_are_hidden_by_default_but_present() -> None:
    """来源默认收起，但必须整份在页面里 —— 否则「可核对」只是口号。"""
    html = render()

    assert 'class="src-list" id="src-list"' in html, "默认不带 is-open"
    assert "2025 年的 1649 万辆" in html
    assert "https://a.example/1" in html


def test_page_has_no_unresolved_pile_at_the_tail() -> None:
    """页尾不再堆「未解决」：口径边界写在各自数字脚下，不集中成一栏空框。"""
    html = render(make_report(finance=finance_view()))

    assert 'class="unres"' not in html
    assert "未解决" not in html


def test_output_is_a_printable_document() -> None:
    html = render()

    assert html.lstrip().lower().startswith("<!doctype html>")
    assert "@media print" in html
    assert "@page" in html


def test_print_expands_everything() -> None:
    html = render()

    assert ".cell .full,.fr-b,.src-list{display:block!important}" in html


def test_html_is_escaped() -> None:
    html = render(make_report(company="<script>alert(1)</script>"))

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_stale_fact_is_marked_as_reference() -> None:
    """2024 年的销量数据到 2026 年只能当参考，必须自己说出来。"""
    html = render()

    assert "数据超两年" in html


def test_facts_are_deduped_across_blocks() -> None:
    """同一条事实在趋势、判据里各出现一次，来源表里只该有一条。"""
    report = make_report()

    assert len(report.facts()) == 1


def test_curve_marker_follows_stage() -> None:
    from market_research.render.html import _curve_svg

    early = _curve_svg("导入期")
    mature = _curve_svg("成熟期")

    assert "当前" in early and "当前" in mature
    assert early != mature


# --- 财务 -----------------------------------------------------------------


def finance_view():
    from market_research.render.models import FinanceView, MetricView, PeriodView

    return FinanceView(
        name="蔚来",
        market="美股",
        metrics=(
            MetricView(label="营收", value="¥339.5 亿", delta="同比 +55.8%"),
            MetricView(label="毛利率", value="17.2%", delta="较去年同期 +4.2pct"),
            MetricView(label="归母净利", value="¥-2.3 亿", delta="仍未转正"),
            MetricView(label="资产负债率", value="89.1%", delta="高杠杆"),
        ),
        periods=(
            PeriodView(label="2025Q3", revenue=1.8e10, gross_margin=13.0),
            PeriodView(label="2026Q2", revenue=2.6e10, gross_margin=15.1),
            PeriodView(label="2026Q3", revenue=3.4e10, gross_margin=17.2),
        ),
        readings=("2026Q3 营收 ¥339.5 亿，同比 +55.8%，高速扩张。",),
        source=FactView(
            claim="蔚来 2026Q3 营收 ¥339.5 亿",
            url="https://emweb.securities.eastmoney.com/PC_USF10/x",
            quote="OPERATE_INCOME=33954604000",
            source_title="东方财富 F10 · 美股",
        ),
    )


def test_finance_sits_before_suggestions() -> None:
    """建议要落在钱上：先给财务数字，再给动作。"""
    html = render(make_report(finance=finance_view()))

    assert 'id="finance"' in html
    assert 'id="finance"' in html and html.index('id="finance"') < html.index('id="advice"')
    assert "¥339.5 亿" in html
    assert "高杠杆" in html
    assert "毛利率（%）" in html, "趋势图要有图例，否则线代表什么得猜"


def test_finance_block_is_absent_without_data() -> None:
    """查不到就少一块，不留「加载失败」的空壳。"""
    html = render(make_report(finance=None))

    assert 'id="finance"' not in html
    assert "财务分析" not in html


def finance_with_breakdown():
    from market_research.render.models import FinanceView, MetricView, RDView, SegmentView

    return FinanceView(
        name="蔚来",
        market="美股",
        metrics=(MetricView(label="营收", value="¥339.5 亿", delta="同比 +55.8%"),),
        readings=("2026Q3 营收 ¥339.5 亿，同比 +55.8%，高速扩张。",),
        segments=(
            SegmentView(name="主营收入", revenue="¥308.0 亿", share="90.7%", ratio=90.7),
            SegmentView(name="其他业务收入", revenue="¥31.5 亿", share="9.3%", ratio=9.3),
        ),
        segment_basis="2026Q3",
        segment_note="接口只披露主营与其他业务两分；更细的整车 / 服务拆分在年报附注，未取。",
        rd=RDView(
            amount="¥23.4 亿",
            share="占营收 6.9%",
            people="",
            label="2026Q3",
            basis="研发费用（当期费用化）",
        ),
        source=finance_view().source,
    )


def test_finance_renders_revenue_breakdown_and_rd() -> None:
    """分业务收入与研发投入要真出现在页面上，而不是写在未解决项里。"""
    html = render(make_report(finance=finance_with_breakdown()))

    assert 'class="segs rv"' in html
    assert "2026Q3" in html
    assert "主营收入" in html and "90.7%" in html
    assert "研发费用" in html, "美股只有费用化研发，标题不能写研发投入"
    assert "占营收 6.9%" in html
    assert "未取" in html, "粒度不够要直说，不能让人以为是全口径"


def test_finance_skips_breakdown_when_interface_has_none() -> None:
    html = render(make_report(finance=finance_view()))

    assert 'class="segs rv"' not in html, "没有构成数据就不画堆叠条"
    assert 'class="rd rv"' not in html, "没有研发数据就不画那条研发带"


def test_breakdown_moves_to_the_page_tail() -> None:
    """明细去页尾：正文一口气读判断，想复算的人自己往下翻。"""
    html = render(make_report(finance=finance_with_breakdown()))

    assert 'id="breakdown"' in html
    assert "财务拆解" in html
    assert html.index('id="advice"') < html.index('id="breakdown"'), "明细要排在建议之后"


def test_finance_ends_on_what_it_means_for_the_role() -> None:
    """财务不能停在三个读数上，最后要落到「对研发团队、对我这个岗位意味着什么」。"""
    from dataclasses import replace

    from market_research.render.models import FinanceRead, ReadCard

    read = FinanceRead(
        claim="预算不再靠增量，押在能算清账的方向。",
        cards=(
            ReadCard(
                label="战略",
                title="钱被挪去哪了",
                text="用软件把车再卖一次。",
                kind="推断",
                basis="资本开支 -58% · 营收 +57%",
            ),
            ReadCard(
                label="团队",
                title="研发团队会被怎么要求",
                text="一个人顶两个人。",
                kind="推断",
                basis="研发费用 2025 -18.7%",
            ),
            ReadCard(
                label="我",
                title="我能接住哪一段",
                text="开工前先定口径。",
                kind="作者判断",
                basis="岗位名里的「端侧」",
            ),
        ),
        note="数字来自接口，战略与岗位判断是我按数字和 JD 推的。",
    )
    view = replace(
        finance_with_breakdown(),
        shift="2023 → 2025 年：研发投入 ¥134.3 亿 → ¥106.0 亿（-21%）。",
        read=read,
    )
    html = render(make_report(finance=view))

    assert 'class="fread rv"' in html
    assert "这笔钱意味着什么" in html
    assert "钱挪到哪了" in html and "01 数字" in html, "第一格必须是算出来的数字"
    assert "03 团队" in html and "04 我" in html, "链子要一路推到「我」"
    assert "作者判断" in html, "自我主张不能混在推断里"
    assert "战略与岗位判断是我按数字和 JD 推的" in html


def test_every_link_names_what_it_rests_on() -> None:
    """判断必须能追到依据：要么某一组数，要么岗位描述里的某一句话。

    只有成色标签（推断 / 作者判断）是不够的 —— 标签只说了「这是我的看法」，
    没说「看法踩在什么上」。读者要能当场决定信不信。
    """
    from dataclasses import replace

    from market_research.render.models import FinanceRead, ReadCard

    read = FinanceRead(
        claim="钱在收，规模在长。",
        cards=(
            ReadCard(
                label="战略",
                title="钱被挪去哪了",
                text="不铺产能了。",
                kind="推断",
                basis="资本开支 -58% · 营收 +57%",
            ),
            ReadCard(label="团队", title="要求变了", text="要提效。", kind="推断"),
        ),
    )
    html = render(
        make_report(finance=replace(finance_with_breakdown(), shift="研发 -21%。", read=read))
    )

    assert "依据 资本开支 -58% · 营收 +57%" in html, "有依据的格子要把它印出来"
    assert "依据 东财 F10 年报" in html, "第一格是算出来的，也要说明数字从哪来"
    # 只数这一块的行：别处还有「依据 N 条材料」这种统计字，不能拿来凑数
    assert html.count('class="bz"') == 2, "没写依据的那格不许凭空补一句「依据」"


def test_read_block_is_absent_without_author_input() -> None:
    """没写落点就不出现 —— 战略与岗位含义查不到，不拿模板句糊。"""
    html = render(make_report(finance=finance_view()))

    assert 'class="fread' not in html


def test_pdf_is_a_button_not_a_default_output() -> None:
    html = render()

    assert 'id="pdf-btn"' in html
    assert "生成 PDF 文件" in html
    assert "window.print()" in html


# --- 集中度 ---------------------------------------------------------------


def test_concentration_renders_cr_metric() -> None:
    from market_research.render.models import ConcentrationView

    report = make_report()
    stage = StageView(
        stage="成长期",
        concentration=ConcentrationView(
            label="CR4 62.3%",
            scope="中国新能源乘用车 2025 年按销量",
            fact=make_fact(),
        ),
    )
    html = render(make_report(stage=stage, suggestions=report.suggestions))

    assert "CR4 62.3%" in html
    assert "按销量" in html


def test_missing_concentration_says_so_instead_of_qualitative_words() -> None:
    """没有 CR 口径时明写「未披露」，不许拿「向头部集中」顶上。"""
    html = render()
    assert "CR4 / CR8 未披露" in html


def test_rendered_script_is_valid_javascript() -> None:
    """页面脚本必须能被解析。

    这条测试是被一次真实事故逼出来的：把 `split(/\\n+/)` 写进 Python 字符串时，
    `\\n` 被解释成真换行，正则断成两行 —— 整段脚本语法错误，
    于是所有交互（折叠、展开、生成 PDF）全部静默失效，页面看着却没问题。
    """
    import shutil
    import subprocess

    if shutil.which("node") is None:
        import pytest

        pytest.skip("没有 node，跳过脚本语法校验")

    html = render()
    script = html[html.rindex("<script>") + 8 : html.rindex("</script>")]
    result = subprocess.run(
        ["node", "-e", f"new Function({script!r})"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr[:400]


def test_product_judgement_is_rendered_as_a_pyramid() -> None:
    """产品判断来自输入侧，报告里只负责按「结论 + 三条支撑」排版。"""
    from market_research.render.models import ProductJudgement, SupportView

    product = ProductJudgement(
        claim="强在座舱与换电，弱在用车成本的可预期性。",
        supports=(
            SupportView(claim="语音是主入口", evidence="常用路径更短*", kind="事实"),
            SupportView(claim="换电是唯一成规模的网络", evidence="自建站点数领先*", kind="事实"),
            SupportView(claim="月租算不进一次性预算", evidence="用户算不出总拥有成本", kind="推断"),
        ),
        is_sample=True,
    )
    html = render(make_report(product=product))

    assert 'class="pjug' in html
    assert "结论" in html and "支撑 1" in html and "支撑 3" in html
    assert "事实" in html and "推断" in html, "每条支撑都要标清是事实还是推断"
    assert "标 * 的数字为示意值" in html, "允许示意值，但必须声明"
    assert "<input" not in html and "<textarea" not in html, "结果页不是填写页"


def test_product_judgement_is_absent_when_not_filled() -> None:
    """没填就不出现 —— 空着也是一种信息，不拿占位块糊上。"""
    html = render()

    assert 'class="pjug' not in html
    assert "本节为作者判断" not in html


def test_trend_table_shows_years_and_marks_negatives() -> None:
    """历年趋势是这张表的价值所在：同比、capex、自由现金流要能横着读。"""
    from market_research.render.models import FinanceView, MetricView, TrendRowView

    view = FinanceView(
        name="蔚来",
        market="美股",
        metrics=(MetricView(label="营收", value="¥874.9 亿"),),
        trend=(
            TrendRowView(
                year="2024",
                revenue="¥657.3 亿",
                rd="¥130.4 亿",
                rd_yoy="-2.9%",
                capex="¥91.4 亿",
                ocf="-¥78.5 亿",
                fcf="-¥169.9 亿",
            ),
            TrendRowView(
                year="2025",
                revenue="¥874.9 亿",
                rd="¥106.0 亿",
                rd_yoy="-18.7%",
                capex="¥60.7 亿",
                ocf="¥29.9 亿",
                fcf="-¥30.7 亿",
            ),
        ),
        trend_note="年度口径，只取年报",
    )
    html = render(make_report(finance=view))

    assert 'class="trend rv"' in html
    assert "历年趋势" in html
    assert "自由现金流" in html and "资本开支" in html
    assert '<td class="neg">-¥78.5 亿</td>' in html, "负数要和正数分得开"
    assert "年度口径" in html, "口径写在标题旁，别让人以为是季度"


def test_rd_people_ratio_only_shows_when_disclosed() -> None:
    """研发人员占比只有 A 股披露，别的市场不能画个空格冒充有数据。"""
    from market_research.render.models import FinanceView, MetricView, RDView

    base = dict(
        name="比亚迪",
        market="A股",
        metrics=(MetricView(label="营收", value="¥8,039.6 亿"),),
    )
    with_ratio = RDView(
        amount="¥634.4 亿",
        share="占营收 7.9%",
        people="127,665 人",
        people_ratio="占员工 14.7%（869,622 人）",
        label="2025年报",
        basis="研发投入（含资本化）",
    )
    assert "占员工 14.7%" in render(
        make_report(finance=FinanceView(**base, rd=with_ratio))
    )

    without = RDView(
        amount="¥23.4 亿",
        share="占营收 6.9%",
        people="",
        label="2026Q3",
        basis="研发费用（当期费用化）",
    )
    assert "占员工" not in render(make_report(finance=FinanceView(**base, rd=without)))
