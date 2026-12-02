"""公司层：和行业层同一套信任规则，只是问题换了。

这里要守住三件事 —— 公司层不许把别家的数字搬进来、判断层一条数字都不许有、
「没做实测」不许伪装成「查不到」。
"""

from __future__ import annotations

import json

import pytest

from market_research.render.adapt import (
    canvas_sections,
    company_sections,
    porter_sections,
    suggestion_section,
)
from market_research.render.html import render_report
from market_research.render.models import Report
from market_research.research.company import CompanyResearcher, build_queries
from market_research.research.generate import UnverifiableLayerError
from market_research.research.models import (
    COMPANY_CELLS,
    REQUIRED_CELLS,
    Cell,
    CompanyLayer,
    Fact,
    Hit,
    IndustryLayer,
    Synthesis,
)
from market_research.research.synthesize import synthesize

HIT = Hit(
    title="蔚来 2026 年二季度财报",
    url="https://www.nio.cn/ir/2026q2",
    content="蔚来二季度交付 72000 台，整车毛利率 15.2%，研发投入 32 亿元。",
    score=0.9,
)
OTHER = Hit(
    title="2026 年中国新能源乘用车份额",
    url="https://www.ggas.com/news/1",
    content="2026 年上半年蔚来份额 3.1%，位列新势力第四。",
    score=0.7,
)
HITS = (HIT, OTHER)


class FakeSearcher:
    def __init__(self, hits: tuple[Hit, ...] = HITS) -> None:
        self.hits = hits
        self.queries: list[str] = []

    def search(self, query: str) -> tuple[Hit, ...]:
        self.queries.append(query)
        return self.hits


class FakeLlm:
    def __init__(self, *replies) -> None:
        self.replies = list(replies)
        self.calls = 0
        self.users: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        self.users.append(user)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply(system, user) if callable(reply) else reply


def company_payload(*, inflate: bool = False) -> str:
    share = "份额 8.9%" if inflate else "份额 3.1%"
    cells = [
        {
            "name": "公司位置",
            "status": "有结论",
            "text": f"2026 年上半年{share}，位列新势力第四。",
            "facts": [
                {
                    "claim": f"2026 年上半年蔚来{share}",
                    "url": OTHER.url,
                    "quote": "2026 年上半年蔚来份额 3.1%",
                    "year": 2026,
                }
            ],
        },
        {
            "name": "业务构成",
            "status": "有结论",
            "text": "整车毛利率 15.2%，研发投入 32 亿元。",
            "facts": [
                {
                    "claim": "整车毛利率 15.2%，研发投入 32 亿元",
                    "url": HIT.url,
                    "quote": "整车毛利率 15.2%，研发投入 32 亿元",
                    "year": 2026,
                }
            ],
        },
        {
            "name": "近期动作",
            "status": "无公开信息",
            "note": "检索材料未覆盖近一年战略动作，建议补公司公告与发布会实录",
        },
    ]
    return json.dumps({"cells": cells}, ensure_ascii=False)


# --- 检索 -----------------------------------------------------------------


def test_queries_ask_for_position_revenue_and_moves() -> None:
    queries = build_queries("蔚来 NIO", "智能电动车", year=2026)

    joined = " ".join(queries)
    assert "蔚来 NIO" in joined
    assert "市场份额" in joined or "排名" in joined
    assert "营收" in joined or "收入构成" in joined
    assert "战略" in joined or "动作" in joined
    assert all("智能电动车" in q or "蔚来" in q for q in queries)


# --- 生成与校验 -----------------------------------------------------------


def test_company_research_fills_three_cells() -> None:
    result = CompanyResearcher(searcher=FakeSearcher(), llm=FakeLlm(company_payload())).research(
        "蔚来 NIO", "智能电动车"
    )

    assert {c.name for c in result.cells} == set(COMPANY_CELLS)
    assert result.company == "蔚来 NIO"
    assert result.industry == "智能电动车"
    assert result.fact_count == 2


def test_inflated_share_triggers_retry_then_degrades() -> None:
    """编一个 8.9% 的份额，两轮都对不上原文 —— 只废这一格，不让整份失败。"""
    llm = FakeLlm(company_payload(inflate=True))

    result = CompanyResearcher(searcher=FakeSearcher(), llm=llm).research("蔚来 NIO", "智能电动车")

    assert llm.calls == 3
    assert "上一轮产出有以下问题" in llm.users[1]
    bad = result.cell("公司位置")
    assert bad is not None and bad.status == "无公开信息"
    assert "已整节弃用" in bad.note


def test_company_refuses_when_nothing_is_verifiable() -> None:
    payload = json.dumps(
        {
            "cells": [
                {"name": n, "status": "无公开信息", "note": "材料未覆盖"} for n in COMPANY_CELLS
            ]
        },
        ensure_ascii=False,
    )

    with pytest.raises(UnverifiableLayerError) as exc:
        CompanyResearcher(searcher=FakeSearcher(), llm=FakeLlm(payload)).research(
            "蔚来 NIO", "智能电动车"
        )

    assert "没有一条能通过核对" in str(exc.value)


def test_company_url_must_come_from_its_own_search() -> None:
    """公司层的来源集合和行业层是两拨，不许互相引用。"""
    payload = json.dumps(
        {
            "cells": [
                {
                    "name": "公司位置",
                    "status": "有结论",
                    "text": "份额 3.1%。",
                    "facts": [
                        {
                            "claim": "份额 3.1%",
                            "url": "https://www.iresearch.com.cn/report/2",
                            "quote": "份额 3.1%",
                        }
                    ],
                },
                {
                    "name": "业务构成",
                    "status": "有结论",
                    "text": "整车毛利率 15.2%。",
                    "facts": [
                        {
                            "claim": "整车毛利率 15.2%",
                            "url": HIT.url,
                            "quote": "整车毛利率 15.2%",
                        }
                    ],
                },
                {"name": "近期动作", "status": "不适用", "note": "略"},
            ]
        },
        ensure_ascii=False,
    )

    result = CompanyResearcher(searcher=FakeSearcher(), llm=FakeLlm(payload)).research(
        "蔚来 NIO", "智能电动车"
    )

    cell = result.cell("公司位置")
    assert cell is not None and cell.status == "无公开信息"


# --- 判断层 ---------------------------------------------------------------


def industry_layer() -> IndustryLayer:
    fact = Fact(
        claim="2026 年智能座舱规模 1200 亿元", url=OTHER.url, quote="2026 年智能座舱规模 1200 亿元"
    )
    cells = tuple(
        Cell(name="行业趋势", status="有结论", text="规模 1200 亿元。", facts=(fact,))
        if name == "行业趋势"
        else Cell(name=name, status="不适用", note="本用例不涉及")
        for name in REQUIRED_CELLS
    )
    return IndustryLayer(industry="智能电动车", cells=cells, hits=HITS)


def company_layer() -> CompanyLayer:
    fact = Fact(claim="份额 3.1%", url=OTHER.url, quote="份额 3.1%")
    return CompanyLayer(
        company="蔚来 NIO",
        industry="智能电动车",
        cells=(
            Cell(name="公司位置", status="有结论", text="份额 3.1%。", facts=(fact,)),
            Cell(name="业务构成", status="不适用", note="略"),
            Cell(name="近期动作", status="不适用", note="略"),
        ),
        hits=HITS,
    )


def test_synthesis_drops_items_that_smuggle_numbers() -> None:
    """判断里带数字，读者会当事实去核对，而这里没有可核对的来源 —— 直接丢掉。"""
    payload = json.dumps(
        {
            "highlights": [
                "竞争进入淘汰赛，规模不再是护城河",
                "2026 年份额 3.1%，掉队风险上升",
                "自研芯片是这家公司最难的赌注",
            ],
            "suggestions": [
                "（结构层）把座舱设置项的层级压到两级以内，减少来回跳转",
                "（范围层）补上跨设备接续，让手机和车机是同一套任务模型",
            ],
        },
        ensure_ascii=False,
    )

    result = synthesize(industry_layer(), company_layer(), FakeLlm(payload))

    assert len(result.highlights) == 2
    assert all("3.1%" not in h for h in result.highlights)
    assert len(result.suggestions) == 2


def test_synthesis_caps_at_three_items() -> None:
    payload = json.dumps(
        {
            "highlights": [f"第{n}条判断" for n in "一二三四五"],
            "suggestions": [f"（表现层）第{n}条建议" for n in "一二三四五"],
        },
        ensure_ascii=False,
    )

    result = synthesize(industry_layer(), company_layer(), FakeLlm(payload))

    assert len(result.highlights) == 3
    assert len(result.suggestions) == 3


def test_synthesis_only_feeds_verified_cells() -> None:
    """缺口格不该进模型视野，否则它会把「没查到」写成「没什么」。"""
    llm = FakeLlm('{"highlights":[],"suggestions":[]}')

    synthesize(industry_layer(), company_layer(), llm)

    assert "行业趋势" in llm.users[0]
    assert "1200 亿元" in llm.users[0]
    assert "近期动作" not in llm.users[0]


# --- 渲染 -----------------------------------------------------------------


def base_report(**overrides: object) -> Report:
    base = dict(
        company="蔚来 NIO",
        role="AI 产品经理－端侧智能体方向",
        industry="智能电动车",
        version="定制版",
        generated_at="2026-12-02T10:58:00+08:00",
        highlights=("竞争进入淘汰赛",),
    )
    base.update(overrides)
    return Report(**base)  # type: ignore[arg-type]


def test_product_section_is_not_fabricated_by_research() -> None:
    """检索层永远不产出「产品优缺点」这一格。

    能查到的是「公开说了什么」，查不到「用过之后怎么样」。所以这一格
    只能来自输入侧的作者判断；没填就整块不出现，不能拿二手印象顶上去。
    """
    html = render_report(base_report(company_sections=company_sections(company_layer())))

    assert "产品优缺点" not in html.split('id="advice"')[0].split('id="company"')[-1]
    assert "未做产品实测" not in html
    assert 'class="pjug' not in html


def test_porter_and_canvas_are_split_into_their_own_blocks() -> None:
    """16 格按维度拆开，不再平铺成二十节。"""
    porter = porter_sections(industry_layer())
    canvas = canvas_sections(industry_layer())

    assert len(porter) == 5
    assert len(canvas) == 9

    html = render_report(base_report(porter=porter, canvas=canvas))
    assert html.count('<button class="force"') == 5
    assert html.count('class="cell') >= 9


def test_suggestions_render_as_layered_rows() -> None:
    section = suggestion_section(Synthesis(suggestions=("（结构层）压缩层级", "（范围层）补接续")))
    assert section is not None
    html = render_report(base_report(suggestions=section))

    assert '<ol class="adv' in html
    assert "压缩层级" in html
    assert 'class="ly">结构层' in html


def test_no_suggestions_means_no_empty_section() -> None:
    assert suggestion_section(Synthesis()) is None
