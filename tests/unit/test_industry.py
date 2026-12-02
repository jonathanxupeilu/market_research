"""行业层：事实可核对，缺口不静默。

这一层的测试全部围绕一件事 —— 报告里出现的每个数字，都能在来源原文里找到。
找不到就是编造，必须判失败，不能靠人工复核。
"""

from __future__ import annotations

import pytest

from market_research.research.models import Cell, Fact, Hit, IndustryLayer, Status
from market_research.research.validate import validate

HIT = Hit(
    title="蔚来 NOMI 4.0 发布",
    url="https://www.nio.cn/news/1",
    content="2026 年蔚来发布 NOMI 4.0，可调度 3000 项工具，覆盖 120 个场景。",
    score=0.9,
)
OTHER_HIT = Hit(
    title="智能座舱行业规模",
    url="https://www.iresearch.com.cn/report/2",
    content="2025 年中国智能座舱市场规模约 1200 亿元，同比增长 18%。",
    score=0.7,
)
HITS = (HIT, OTHER_HIT)


def cell(
    name: str, status: Status, text: str = "", facts: tuple[Fact, ...] = (), note: str = ""
) -> Cell:
    return Cell(name=name, status=status, text=text, facts=facts, note=note)


def layer(*cells: Cell, hits: tuple[Hit, ...] = HITS) -> IndustryLayer:
    """自动补齐没传的格子，让每个用例只关心自己那一条规则。"""
    from market_research.research.models import REQUIRED_CELLS

    given = {c.name for c in cells}
    filler = tuple(
        Cell(name=name, status="不适用", note="本用例不涉及")
        for name in REQUIRED_CELLS
        if name not in given
    )
    return IndustryLayer(industry="智能电动车", cells=cells + filler, hits=hits)


def test_fact_backed_by_quote_passes_validation() -> None:
    fact = Fact(claim="NOMI 4.0 可调度 3000 项工具", url=HIT.url, quote="可调度 3000 项工具")
    result = layer(cell("行业趋势", "有结论", "NOMI 4.0 可调度 3000 项工具。", (fact,)))

    assert validate(result) == ()


def test_number_not_present_in_quote_is_a_violation() -> None:
    """最要紧的一条：claim 里的数字必须在引文里出现，否则就是编造。"""
    fact = Fact(claim="NOMI 4.0 可调度 5000 项工具", url=HIT.url, quote="可调度 3000 项工具")
    result = layer(cell("行业趋势", "有结论", "可调度 5000 项工具。", (fact,)))

    violations = validate(result)

    assert len(violations) == 1
    assert "5000" in violations[0].detail


def test_url_outside_search_results_is_a_violation() -> None:
    """模型会凭印象编一个看起来很像的链接，必须挡住。"""
    fact = Fact(claim="市场规模 1200 亿元", url="https://fake.example.com/x", quote="约 1200 亿元")
    result = layer(cell("行业趋势", "有结论", "市场规模 1200 亿元。", (fact,)))

    violations = validate(result)

    assert len(violations) == 1
    assert "不在本次检索结果" in violations[0].detail


def test_conclusion_with_number_but_no_fact_is_a_violation() -> None:
    result = layer(cell("行业趋势", "有结论", "2026 年渗透率达到 35%。"))

    violations = validate(result)

    assert len(violations) == 1
    assert "没有可用事实" in violations[0].detail


def test_gap_cell_with_body_text_is_a_violation() -> None:
    """一边说「无公开信息」一边写内容，等于既想免责又想显得有料。"""
    result = layer(cell("上下游", "无公开信息", "上游主要是宁德时代，议价能力一般。"))

    violations = validate(result)

    assert len(violations) == 1
    assert "无公开信息" in violations[0].detail


def test_gap_cell_must_explain_what_is_missing() -> None:
    """空白不等于诚实，要说清缺的是什么，否则读者不知道能不能信。"""
    result = layer(cell("上下游", "无公开信息", ""))

    violations = validate(result)

    assert len(violations) == 1
    assert "缺什么" in violations[0].detail


def test_missing_forced_cells_are_reported() -> None:
    from market_research.research.models import REQUIRED_CELLS

    only_one = IndustryLayer(
        industry="智能电动车", cells=(cell("行业趋势", "不适用", note="略"),), hits=HITS
    )

    violations = validate(only_one)

    missing = [v for v in violations if "缺格" in v.detail]
    assert len(missing) == len(REQUIRED_CELLS) - 1


def test_two_sources_with_different_caliber_both_survive() -> None:
    """口径冲突时两处并留，不替使用者裁决。"""
    fact_a = Fact(
        claim="智能座舱市场规模 1200 亿元", url=OTHER_HIT.url, quote="约 1200 亿元", metric="含硬件"
    )
    fact_b = Fact(
        claim="智能座舱市场规模 800 亿元", url=HIT.url, quote="可调度 3000 项工具", metric="含软件"
    )
    result = layer(
        cell(
            "行业趋势",
            "有结论",
            "规模 1200 亿元（含硬件），另有 800 亿元口径（含软件）。",
            (fact_a, fact_b),
        ),
    )

    violations = validate(result)

    assert [v for v in violations if "800" in v.detail], "800 不在引文里，必须报出来"


def test_source_of_report_older_than_two_years_is_downgraded() -> None:
    from market_research.research.validate import downgrade_stale

    fact = Fact(
        claim="2022 年市场规模 900 亿元", url=HIT.url, quote="2022 年市场规模 900 亿元", year=2022
    )

    assert downgrade_stale(fact, current_year=2026) is True
    assert downgrade_stale(fact, current_year=2024) is True
    assert downgrade_stale(fact, current_year=2023) is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("增长 18%", ["18%"]),
        ("规模 1,200 亿元", ["1200"]),
        ("没有任何数字", []),
        ("NOMI 4.0", ["4.0"]),
    ],
)
def test_number_extraction_normalizes_commas(text: str, expected: list[str]) -> None:
    from market_research.research.validate import numbers_in

    assert numbers_in(text) == expected


# --- 检索与生成 -----------------------------------------------------------


class FakeSearcher:
    def __init__(self, hits: tuple[Hit, ...] = HITS) -> None:
        self.hits = hits
        self.queries: list[str] = []

    def search(self, query: str) -> tuple[Hit, ...]:
        self.queries.append(query)
        return self.hits


class FakeLlm:
    """reply 可以是固定文本，也可以是 (system, user) -> 文本 的函数。"""

    def __init__(self, *replies) -> None:
        self.replies = list(replies)
        self.calls = 0
        self.users: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        self.users.append(user)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply(system, user) if callable(reply) else reply


def full_cells_payload(*, inflate: bool = False, only: tuple[str, ...] | None = None) -> str:
    """一份格子回答。only 指定只返回哪几格，用于模拟分批调用。"""
    import json

    from market_research.research.models import REQUIRED_CELLS

    cells = []
    for name in only or REQUIRED_CELLS:
        if name == "行业趋势":
            claim = "NOMI 4.0 可调度 9000 项工具" if inflate else "NOMI 4.0 可调度 3000 项工具"
            cells.append(
                {
                    "name": name,
                    "status": "有结论",
                    "text": claim + "。",
                    "facts": [
                        {
                            "claim": claim,
                            "url": HIT.url,
                            "quote": "可调度 3000 项工具",
                            "year": 2026,
                        }
                    ],
                }
            )
        else:
            cells.append(
                {"name": name, "status": "无公开信息", "note": "检索材料未覆盖，建议补券商研报"}
            )
    return json.dumps({"cells": cells}, ensure_ascii=False)


def test_queries_cover_porter_and_value_chain() -> None:
    from market_research.research.generate import build_queries

    queries = build_queries("智能电动车", year=2026)

    joined = " ".join(queries)
    assert "智能电动车" in joined
    assert "竞争" in joined or "格局" in joined
    assert "上游" in joined
    assert "商业模式" in joined or "收入" in joined
    assert len(queries) >= 5


def batch_aware(inflate: bool = False):
    """按 user 里点名的格子返回对应批次，模拟分批调用。"""

    def reply(system: str, user: str) -> str:
        from market_research.research.generate import BATCHES
        from market_research.research.models import REQUIRED_CELLS

        cell = next((b for b in BATCHES if all(n in user for n in b.cells)), None)
        names = cell.cells if cell else REQUIRED_CELLS
        return full_cells_payload(inflate=inflate, only=names)

    return reply


def test_research_produces_all_sixteen_cells() -> None:
    from market_research.research.generate import IndustryResearcher

    researcher = IndustryResearcher(searcher=FakeSearcher(), llm=FakeLlm(batch_aware()))

    result = researcher.research("智能电动车")

    assert len(result.cells) == 16
    assert {c.name for c in result.cells} == set(
        __import__("market_research.research.models", fromlist=["x"]).REQUIRED_CELLS
    )
    assert result.industry == "智能电动车"


def test_research_retries_once_when_a_number_cannot_be_traced() -> None:
    from market_research.research.generate import IndustryResearcher

    llm = FakeLlm(batch_aware(inflate=True), batch_aware())

    result = IndustryResearcher(searcher=FakeSearcher(), llm=llm).research("智能电动车")

    assert llm.calls == 3, "结构批一次 + 重试一次 + 画布批一次"
    assert "行业趋势" in llm.users[1] and "客户细分" not in llm.users[1], "只重跑违规的那一批"
    assert "上一轮产出有以下问题" in llm.users[1], "重试必须带上违规原因"
    assert result.cell("行业趋势") is not None


def test_research_refuses_to_return_when_still_unverifiable() -> None:
    """两次都编数字，就不许出报告。宁可中断，也不交付一份查不回来源的东西。"""
    from market_research.research.generate import IndustryResearcher, UnverifiableLayerError

    llm = FakeLlm(batch_aware(inflate=True))

    with pytest.raises(UnverifiableLayerError) as exc:
        IndustryResearcher(searcher=FakeSearcher(), llm=llm).research("智能电动车")

    assert "没有任何可信来源" in str(exc.value)


def test_bad_cell_is_downgraded_while_good_cells_survive() -> None:
    """一格里的数字对不上，只废掉这一格，不该让整份报告作废。"""
    import json

    from market_research.research.generate import IndustryResearcher

    def reply(system: str, user: str) -> str:
        if "行业趋势" in user and "供应商议价能力" in user:
            return json.dumps(
                {
                    "cells": [
                        {
                            "name": "行业趋势",
                            "status": "有结论",
                            "text": "可调度 9000 项工具。",
                            "facts": [
                                {
                                    "claim": "可调度 9000 项工具",
                                    "url": HIT.url,
                                    "quote": "可调度 3000 项工具",
                                }
                            ],
                        },
                        {
                            "name": "供应商议价能力",
                            "status": "有结论",
                            "text": "可调度 3000 项工具。",
                            "facts": [
                                {
                                    "claim": "可调度 3000 项工具",
                                    "url": HIT.url,
                                    "quote": "可调度 3000 项工具",
                                }
                            ],
                        },
                        {"name": "上下游", "status": "不适用", "note": "该行业不存在上下游"},
                        {"name": "购买者议价能力", "status": "不适用", "note": "略"},
                        {"name": "新进入者威胁", "status": "不适用", "note": "略"},
                        {"name": "替代品威胁", "status": "不适用", "note": "略"},
                        {"name": "同业竞争强度", "status": "不适用", "note": "略"},
                    ]
                },
                ensure_ascii=False,
            )
        return full_cells_payload(only=CANVAS)

    from market_research.research.models import CANVAS_CELLS as CANVAS

    layer = IndustryResearcher(searcher=FakeSearcher(), llm=FakeLlm(reply)).research("智能电动车")

    bad = layer.cell("行业趋势")
    assert bad is not None and bad.status == "无公开信息"
    assert "自动校验未通过" in bad.note, "降级必须写出原因，不能静默丢"

    good = layer.cell("供应商议价能力")
    assert good is not None and good.status == "有结论"


def test_search_failure_propagates() -> None:
    from market_research.research.generate import IndustryResearcher
    from market_research.research.search import SearchError

    class BrokenSearcher:
        def search(self, query: str) -> tuple[Hit, ...]:
            raise SearchError("通道挂了")

    with pytest.raises(SearchError):
        IndustryResearcher(searcher=BrokenSearcher(), llm=FakeLlm("{}")).research("智能电动车")


def test_number_in_text_without_matching_fact_is_a_violation() -> None:
    """正文里的数字必须能被某条事实覆盖。

    实测踩到：模型在正文写「2027年2130万辆」，材料里没有这个数，它自己「按节奏测算」补的。
    这类软性编造比直接写错更难发现 —— 看起来像预测，其实是凭空生成。
    """
    fact = Fact(claim="2025年销量1649万辆", url=HIT.url, quote="2025年的1649万辆")
    result = layer(cell("行业趋势", "有结论", "销量从 1649 万辆增至 2130 万辆。", (fact,)))

    violations = validate(result)

    assert len(violations) == 1
    assert "2130" in violations[0].detail


def test_fact_material_is_always_marked_as_summary() -> None:
    """Tavily 给的是搜索摘要，不是全文。这个标记不能交给模型判断 —— 它只看得到摘要。"""
    from market_research.research.generate import IndustryResearcher

    layer_result = IndustryResearcher(searcher=FakeSearcher(), llm=FakeLlm(batch_aware())).research(
        "智能电动车"
    )

    facts = [f for c in layer_result.cells for f in c.facts]
    assert facts, "用例本身要有事实"
    assert all(f.is_summary for f in facts)


# --- 缓存 -----------------------------------------------------------------


def test_cache_roundtrip_keeps_facts_and_sources(tmp_path) -> None:
    from market_research.research.cache import IndustryCache

    fact = Fact(
        claim="NOMI 4.0 可调度 3000 项工具", url=HIT.url, quote="可调度 3000 项工具", year=2026
    )
    original = layer(cell("行业趋势", "有结论", "NOMI 4.0 可调度 3000 项工具。", (fact,)))
    cache = IndustryCache(root=tmp_path)

    cache.save(original)
    restored = cache.load("智能电动车")

    assert restored is not None
    assert restored.industry == original.industry
    assert restored.fact_count == 1
    assert restored.cell("行业趋势") is not None
    assert {h.url for h in restored.hits} == {h.url for h in original.hits}
    assert validate(restored) == (), "缓存读回来必须仍然通过不变量校验"


def test_expired_cache_is_a_miss(tmp_path) -> None:
    from datetime import date

    from market_research.research.cache import IndustryCache

    cache = IndustryCache(root=tmp_path, ttl_days=30)
    cache.save(layer(cell("行业趋势", "不适用", note="略")), today=date(2025, 1, 1))

    assert cache.load("智能电动车", today=date(2026, 3, 1)) is None
    assert cache.load("智能电动车", today=date(2025, 1, 20)) is not None


def test_cache_reports_age_in_days(tmp_path) -> None:
    from datetime import date

    from market_research.research.cache import IndustryCache

    cache = IndustryCache(root=tmp_path)
    cache.save(layer(cell("行业趋势", "不适用", note="略")), today=date(2026, 11, 1))

    assert cache.age_days("智能电动车", today=date(2026, 12, 2)) == 31
    assert cache.age_days("不存在的行业") is None
