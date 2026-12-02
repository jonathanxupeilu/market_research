"""必答问题清单与确认门的验收测试（issue 04）。

测三件事：清单生成得对不对、能不能改、提交出去的结构对不对。
不测 prompt 文本。
"""

from __future__ import annotations

import pytest

from market_research.jd import Draft
from market_research.jsonio import ModelOutputError
from market_research.plan import (
    CANVAS,
    PORTER,
    Brief,
    Plan,
    Question,
    generate_plan,
)

RESP_A = "负责营销 Agent 端侧智能体产品的整体定义与规划"
RESP_B = "研究用户在信息获取、内容创作等场景下的真实需求"


def make_draft(position: str = "AI 产品经理") -> Draft:
    return Draft(
        company="NIO 蔚来",
        industry="智能电动车",
        position=position,
        responsibilities=(RESP_A, RESP_B),
        requirements=("3-5 年产品经验",),
        missing=(),
        kind="text",
        source_ref="nio",
    )


class FakeLlm:
    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        return self.payload


def payload(questions: list[dict[str, object]]) -> str:
    import json

    return json.dumps({"questions": questions}, ensure_ascii=False)


SIX_QUESTIONS = payload(
    [
        {"text": "蔚来为什么要做营销 Agent", "driver_index": 1},
        {"text": "直营体系的获客成本结构如何", "driver_index": 0},
        {"text": "营销 Agent 的用户是谁", "driver_index": 2},
        {"text": "竞品的销售助手做到什么程度", "driver_index": 0},
        {"text": "端侧与云端的边界在哪", "driver_index": 1},
        {"text": "这个岗位缺的是什么能力", "driver_index": 2},
    ]
)


def test_generated_question_count_stays_within_calibrated_range() -> None:
    plan = generate_plan(make_draft(), FakeLlm(SIX_QUESTIONS))

    assert 5 <= len(plan.questions) <= 8


def test_question_count_is_capped_when_model_returns_too_many() -> None:
    too_many = payload([{"text": f"问题{i}", "driver_index": 0} for i in range(12)])

    plan = generate_plan(make_draft(), FakeLlm(too_many))

    assert len(plan.questions) == 8


def test_every_question_carries_a_jd_driver() -> None:
    plan = generate_plan(make_draft(), FakeLlm(SIX_QUESTIONS))

    assert all(q.driver for q in plan.questions)
    # 引用编号的问题应还原成职责原文，不能留在「通用」
    assert plan.questions[0].driver == RESP_A
    assert plan.questions[2].driver == RESP_B


def test_out_of_range_driver_index_falls_back_to_generic() -> None:
    invented = payload([{"text": "某个问题", "driver_index": 99}])

    plan = generate_plan(make_draft(), FakeLlm(invented))

    assert plan.questions[0].driver == "通用"


def test_missing_driver_index_falls_back_to_generic() -> None:
    invented = payload([{"text": "某个问题"}])

    plan = generate_plan(make_draft(), FakeLlm(invented))

    assert plan.questions[0].driver == "通用"


def test_coverage_modules_are_complete() -> None:
    plan = generate_plan(make_draft(), FakeLlm(SIX_QUESTIONS))

    assert len(PORTER) == 5
    assert len(CANVAS) == 9
    assert len(plan.modules) == 14


def test_incomplete_coverage_is_rejected() -> None:
    plan = Plan(
        company="A",
        industry="B",
        questions=(Question(text="q", driver="通用"),),
        modules=PORTER[:-1],
        mode="通用版",
    )

    with pytest.raises(ValueError, match="覆盖模块"):
        plan.validate()


def test_questions_can_be_added_and_removed() -> None:
    plan = generate_plan(make_draft(), FakeLlm(SIX_QUESTIONS))

    added = plan.add_question("我额外关心的问题")
    assert len(added.questions) == len(plan.questions) + 1
    assert added.questions[-1].text == "我额外关心的问题"

    removed = added.remove_question(0)
    assert len(removed.questions) == len(added.questions) - 1
    assert len(plan.questions) == 6


def test_question_text_can_be_edited() -> None:
    plan = generate_plan(make_draft(), FakeLlm(SIX_QUESTIONS))

    edited = plan.update_question(0, "改写后的问题")

    assert edited.questions[0].text == "改写后的问题"
    assert edited.questions[0].driver == plan.questions[0].driver


def test_mode_is_custom_when_position_is_known() -> None:
    plan = generate_plan(make_draft(position="AI 产品经理"), FakeLlm(SIX_QUESTIONS))

    assert plan.mode == "定制版"


def test_mode_falls_back_to_generic_without_position() -> None:
    plan = generate_plan(make_draft(position=""), FakeLlm(SIX_QUESTIONS))

    assert plan.mode == "通用版"


def test_submit_produces_brief_with_contract_fields() -> None:
    plan = generate_plan(make_draft(), FakeLlm(SIX_QUESTIONS))

    brief: Brief = plan.to_brief(analog_products=("扣子空间", "Manus"))

    assert brief.company == "NIO 蔚来"
    assert brief.industry == "智能电动车"
    assert len(brief.questions) == len(plan.questions)
    assert brief.analog_products == ("扣子空间", "Manus")
    assert brief.mode == "定制版"


def test_generate_calls_model_exactly_once() -> None:
    llm = FakeLlm(SIX_QUESTIONS)

    generate_plan(make_draft(), llm)

    assert llm.calls == 1


def test_empty_question_list_is_rejected() -> None:
    with pytest.raises(ValueError, match="必答问题"):
        generate_plan(make_draft(), FakeLlm(payload([])))


class FlakyLlm:
    """按顺序回放多个响应，用来模拟模型偶发吐出非法 JSON。"""

    def __init__(self, payloads: list[str]) -> None:
        self.payloads = payloads
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        index = min(self.calls, len(self.payloads) - 1)
        self.calls += 1
        return self.payloads[index]


def test_invalid_json_triggers_exactly_one_retry() -> None:
    llm = FlakyLlm(["这不是 JSON", SIX_QUESTIONS])

    plan = generate_plan(make_draft(), llm)

    assert llm.calls == 2
    assert 5 <= len(plan.questions) <= 8


def test_persistent_invalid_json_gives_up_after_one_retry() -> None:
    llm = FlakyLlm(["这不是 JSON"])

    with pytest.raises(ModelOutputError):
        generate_plan(make_draft(), llm)

    assert llm.calls == 2
