"""生命周期与价值链：只重排已有结论，不新增断言。

这一层最容易出问题的地方不是排版，是「顺手补一句」：
判据说「渗透率过半」但引文里没有那个数，价值链里冒出一个材料从未提过的行业名词。
两条都得拦住。
"""

from __future__ import annotations

import json

from market_research.research.analysis import analyze_chain, analyze_stage
from market_research.research.cache import AnalysisCache
from market_research.research.models import (
    Cell,
    ChainAnalysis,
    ChainTier,
    Fact,
    Hit,
    IndustryAnalysis,
    IndustryLayer,
    StageAnalysis,
)

HIT_A = Hit(
    title="2025 中国新能源乘用车渗透率",
    url="https://a.example/1",
    content="2025 年新能源乘用车渗透率达到 51.2%，同比提升 9 个百分点。",
)
HIT_B = Hit(
    title="智能电动车产业链拆解",
    url="https://b.example/2",
    content="上游为动力电池、车规芯片与传感器，中游是整车与智能驾驶系统，下游为补能网络与软件服务。",
)
HIT_C = Hit(
    title="2025 新能源乘用车市场集中度",
    url="https://c.example/3",
    content="2025 年新能源乘用车 CR4 达到 62.3%，较上一年提升 4.1 个百分点。",
)
HITS = (HIT_A, HIT_B, HIT_C)


class FakeLlm:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls = 0
        self.users: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        self.users.append(user)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply


def layer() -> IndustryLayer:
    cells = (
        Cell(
            name="行业趋势",
            status="有结论",
            text="渗透率快速抬升，玩家仍在涌入。",
            facts=(
                Fact(
                    claim="2025 年新能源乘用车渗透率达到 51.2%",
                    url=HIT_A.url,
                    quote="2025 年新能源乘用车渗透率达到 51.2%",
                    year=2025,
                ),
            ),
        ),
        Cell(
            name="上下游",
            status="有结论",
            text="上游为动力电池与车规芯片，中游是整车与智能驾驶系统，下游为补能网络与软件服务。",
            facts=(),
        ),
        Cell(name="同业竞争强度", status="有结论", text="价格战持续。", facts=()),
        Cell(name="替代品威胁", status="有结论", text="燃油车仍占多数。", facts=()),
        Cell(name="新进入者威胁", status="有结论", text="跨界玩家入场。", facts=()),
    )
    return IndustryLayer(industry="智能电动车", cells=cells, hits=HITS)


def stage_payload(**overrides: object) -> str:
    data = {
        "stage": "成长期",
        "reason": "渗透率过半但仍在抬升，标准尚未固化。",
        "signals": [
            {
                "name": "渗透率",
                "text": "新能源乘用车渗透率超过一半。",
                "url": HIT_A.url,
                "quote": "2025 年新能源乘用车渗透率达到 51.2%",
            },
            {
                "name": "竞争",
                "text": "价格战持续，说明玩家还在抢份额。",
                "url": HIT_A.url,
                "quote": "同比提升 9 个百分点",
            },
        ],
        "actions": [
            {"layer": "范围层", "action": "把范围收到一条主线", "why": "标准未固化，铺开就是浪费"},
            {"layer": "结构层", "action": "把任务路径压到两步", "why": "拉新期容不下学习成本"},
        ],
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


# --- 生命周期 -------------------------------------------------------------


def test_stage_is_judged_from_material() -> None:
    result = analyze_stage(layer(), FakeLlm(stage_payload()))

    assert result.judged
    assert result.stage == "成长期"
    assert len(result.signals) == 2
    assert len(result.actions) == 2
    assert "渗透率" in result.signals[0].name


def test_stage_reason_with_number_is_dropped() -> None:
    """理由里写成 60% 而材料是 51.2%，这种数改不动也核不了，直接不要。"""
    result = analyze_stage(layer(), FakeLlm(stage_payload(reason="渗透率已达 60%")))

    assert result.judged
    assert result.reason == ""


def test_stage_signal_with_foreign_url_is_dropped() -> None:
    payload = stage_payload(
        signals=[
            {
                "name": "渗透率",
                "text": "渗透率过半。",
                "url": "https://made-up.example/9",
                "quote": "2025 年新能源乘用车渗透率达到 51.2%",
            }
        ]
    )
    result = analyze_stage(layer(), FakeLlm(payload))

    assert result.signals == ()
    assert not result.judged
    assert "材料不足以判定" in result.note


def test_stage_signal_number_must_be_in_quote() -> None:
    payload = stage_payload(
        signals=[
            {
                "name": "渗透率",
                "text": "渗透率是 68%。",
                "url": HIT_A.url,
                "quote": "2025 年新能源乘用车渗透率达到 51.2%",
            }
        ]
    )
    result = analyze_stage(layer(), FakeLlm(payload))

    assert result.signals == ()


def test_stage_retries_with_feedback_then_gives_up_honestly() -> None:
    llm = FakeLlm('{"stage":"成长期","signals":[],"actions":[]}')

    result = analyze_stage(layer(), llm)

    assert llm.calls == 3
    assert "上一轮产出有以下问题" in llm.users[1]
    assert not result.judged
    assert result.note, "判不出来必须说明缺什么，不能空着"


def test_stage_alias_is_normalized() -> None:
    result = analyze_stage(layer(), FakeLlm(stage_payload(stage="高速成长期")))

    assert result.stage == "成长期"


def test_action_with_number_is_dropped() -> None:
    payload = stage_payload(
        actions=[
            {"layer": "范围层", "action": "覆盖 210 个城市", "why": "规模优先"},
            {"layer": "结构层", "action": "把任务路径压到两步", "why": "拉新期容不下学习成本"},
        ]
    )
    result = analyze_stage(layer(), FakeLlm(payload))

    assert [a.action for a in result.actions] == ["把任务路径压到两步"]


# --- 价值链 ---------------------------------------------------------------


def chain_payload(nodes: tuple[str, ...] = ("动力电池", "车规芯片")) -> str:
    return json.dumps(
        {
            "tiers": [
                {"name": "上游", "role": "卖零部件，卡产能", "nodes": list(nodes)},
                {"name": "中游", "role": "造整车，赚规模", "nodes": ["整车", "智能驾驶系统"]},
                {"name": "下游", "role": "卖服务，赚复购", "nodes": ["补能网络", "软件服务"]},
            ]
        },
        ensure_ascii=False,
    )


def test_chain_is_built_from_material_words() -> None:
    result = analyze_chain(layer(), FakeLlm(chain_payload()))

    assert result.complete
    assert [t.name for t in result.tiers] == ["上游", "中游", "下游"]
    assert "动力电池" in result.tiers[0].nodes


def test_chain_drops_invented_node() -> None:
    """固态电池材料里没提过 —— 这种词一出现，整张图就开始编了。"""
    result = analyze_chain(layer(), FakeLlm(chain_payload(nodes=("动力电池", "固态电池"))))

    assert result.tiers[0].nodes == ("动力电池",)


def test_chain_without_three_tiers_is_not_drawn() -> None:
    payload = json.dumps(
        {
            "tiers": [
                {"name": "上游", "role": "卖零部件", "nodes": ["动力电池"]},
                {"name": "中游", "role": "造整车", "nodes": ["整车"]},
            ]
        },
        ensure_ascii=False,
    )

    result = analyze_chain(layer(), FakeLlm(payload))

    assert not result.complete
    assert result.tiers == ()


# --- 缓存 -----------------------------------------------------------------


def test_analysis_cache_roundtrip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cache = AnalysisCache(root=tmp_path)
    analysis = IndustryAnalysis(
        stage=StageAnalysis(
            stage="成长期",
            reason="在放量",
            actions=(),
            signals=(),
        ),
        chain=ChainAnalysis(tiers=(ChainTier(name="上游", role="卡产能", nodes=("动力电池",)),)),
    )

    cache.save("智能电动车", analysis)
    loaded = cache.load("智能电动车")

    assert loaded is not None
    assert loaded.stage is not None and loaded.stage.stage == "成长期"
    assert loaded.chain is not None and loaded.chain.tiers[0].nodes == ("动力电池",)


# --- 集中度 ---------------------------------------------------------------


def conc_payload(**overrides: object) -> str:
    data = json.loads(stage_payload())
    data["concentration"] = {
        "metric": "CR4",
        "value": "62.3%",
        "scope": "中国新能源乘用车 2025 年按销量",
        "url": HIT_C.url,
        "quote": "2025 年新能源乘用车 CR4 达到 62.3%",
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


def test_concentration_uses_cr_form() -> None:
    """提到集中度就得给 CR4 / CR8 这种能横向比的口径。"""
    result = analyze_stage(layer(), FakeLlm(conc_payload()))

    assert result.concentration is not None
    assert result.concentration.label == "CR4 62.3%"
    assert "按销量" in result.concentration.scope


def test_concentration_number_must_be_in_quote() -> None:
    """CR4 写成 68%，引文里却是 62.3%，这种数不能进页面。"""
    data = json.loads(conc_payload())
    data["concentration"]["value"] = "68%"

    result = analyze_stage(layer(), FakeLlm(json.dumps(data, ensure_ascii=False)))

    assert result.concentration is None


def test_concentration_rejects_qualitative_wording() -> None:
    """「份额向头部集中」不是集中度，没有 CRn 就不许占这个位置。"""
    data = json.loads(conc_payload())
    data["concentration"]["metric"] = "前四家"

    result = analyze_stage(layer(), FakeLlm(json.dumps(data, ensure_ascii=False)))

    assert result.concentration is None


def test_concentration_survives_cache(tmp_path) -> None:
    analysis = IndustryAnalysis(stage=analyze_stage(layer(), FakeLlm(conc_payload())))
    cache = AnalysisCache(root=tmp_path / "analysis")
    cache.save("智能电动车", analysis)

    loaded = cache.load("智能电动车")

    assert loaded is not None and loaded.stage is not None
    assert loaded.stage.concentration is not None
    assert loaded.stage.concentration.metric == "CR4"
