"""报告渲染。

这一层唯一的职责：把结构化数据变成一份能打印的 HTML。

两条不可退让的规则：
- 无来源的数字不许出现在正文里（正文数字必须能挂到某条事实上）
- 「无公开信息」的格子只能显示缺口说明，不许显示正文
"""

from __future__ import annotations

from market_research.render.models import FactView, Report, Section, Unresolved


def make_report() -> Report:
    tool_fact = FactView(
        claim="NOMI 4.0 可调度 3000 项工具",
        url="https://www.nio.cn/news/1",
        quote="可调度 3000 项工具，覆盖 120 个场景",
        source_title="NIO 创新科技日",
        year=2026,
    )
    share_fact = FactView(
        claim="比亚迪市占率 31.8%",
        url="https://example.com/r2",
        quote="市场占有率达到 31.8%",
        source_title="2026 行业分析",
        year=2024,
    )
    return Report(
        company="蔚来 NIO",
        role="AI 产品经理－端侧智能体方向",
        industry="智能电动车",
        version="定制版",
        generated_at="2026-12-02T11:00:00+08:00",
        sections=(
            Section(
                key="industry_trend",
                title="行业趋势",
                status="有结论",
                body="NOMI 4.0 可调度 3000 项工具，端侧能力开始落地。",
                facts=(tool_fact,),
            ),
            Section(
                key="competition",
                title="竞争格局",
                status="有结论",
                body="龙头集中度提升，比亚迪市占率 31.8%。",
                facts=(share_fact,),
            ),
            Section(
                key="product",
                title="主要产品优缺点",
                status="无公开信息",
                note="未做产品实测，本节不给结论。建议补 3 个同类产品的实测记录。",
            ),
        ),
        unresolved=(Unresolved(question="直营体系的获客成本结构如何", need="券商研报或公司公告"),),
    )


def test_renders_company_role_and_version() -> None:
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert "蔚来 NIO" in html
    assert "AI 产品经理－端侧智能体方向" in html
    assert "定制版" in html


def test_body_number_links_to_its_source() -> None:
    """观众记住的那一帧：正文里的数字点一下能回到原文。"""
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert 'href="#src-1"' in html
    assert 'id="src-1"' in html
    assert "可调度 3000 项工具" in html


def test_every_fact_gets_a_source_row_with_quote() -> None:
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert "https://www.nio.cn/news/1" in html
    assert "https://example.com/r2" in html
    assert "市场占有率达到 31.8%" in html
    assert html.count('class="src-row"') == 2


def test_gap_section_shows_note_and_no_body() -> None:
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert "未做产品实测，本节不给结论" in html
    assert "gap" in html


def test_unresolved_items_are_listed() -> None:
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert "直营体系的获客成本结构如何" in html
    assert "券商研报或公司公告" in html


def test_output_is_a_printable_document() -> None:
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert html.lstrip().lower().startswith("<!doctype html>")
    assert "@media print" in html
    assert "@page" in html


def test_html_is_escaped() -> None:
    from market_research.render.html import render_report

    report = Report(
        company="<script>alert(1)</script>",
        role="x",
        industry="y",
        version="定制版",
        generated_at="2026-12-02",
        sections=(),
    )

    html = render_report(report)

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_stale_fact_is_marked_as_reference() -> None:
    """2024 年的份额数据到 2026 年只能当参考，必须自己说出来。"""
    from market_research.render.html import render_report

    html = render_report(make_report())

    assert "参考" in html


def test_report_from_industry_layer_keeps_every_section() -> None:
    """真实行业层直接能渲染，不缺字段。"""
    from market_research.render.adapt import sections_from_industry
    from market_research.research.models import (
        REQUIRED_CELLS,
        Cell,
        Fact,
        Hit,
        IndustryLayer,
    )

    hit = Hit(title="NIO 官网", url="https://www.nio.cn/news/1", content="可调度 3000 项工具")
    fact = Fact(claim="可调度 3000 项工具", url=hit.url, quote="可调度 3000 项工具", year=2026)
    cells = tuple(
        Cell(name=name, status="有结论", text="可调度 3000 项工具。", facts=(fact,))
        for name in REQUIRED_CELLS
    )
    layer = IndustryLayer(industry="智能电动车", cells=cells, hits=(hit,))

    sections = sections_from_industry(layer)

    assert len(sections) == len(REQUIRED_CELLS)
    assert all(s.facts for s in sections)


def test_section_without_inline_citation_lists_its_evidence() -> None:
    """正文是概括表述、没有数字可标时，要把材料要点列出来。

    否则「依据 4 条来源：1 2 3 4」只是四个编号，读者点开才发现跟正文对不上，
    比不标更伤可信度。
    """
    from market_research.render.html import render_report
    from market_research.render.models import FactView, Report, Section

    fact = FactView(
        claim="2025 年销量 1649 万辆",
        url="https://a.example/1",
        quote="2025 年的 1649 万辆",
        source_title="行业数据",
    )
    report = Report(
        company="蔚来",
        role="x",
        industry="y",
        version="定制版",
        generated_at="2026-12-02",
        sections=(
            Section(
                key="t",
                title="行业趋势",
                status="有结论",
                body="销量持续扩张，渗透率快速提升。",
                facts=(fact,),
            ),
        ),
    )

    html = render_report(report)

    assert "2025 年销量 1649 万辆" in html
    assert "正文为概括表述" in html
