"""必答问题清单与兜底模块的数据形态。

Plan 是不可变的：每次增删改都返回新对象。确认门的「撤销」因此天然可用，
不需要额外维护历史。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

Mode = Literal["定制版", "通用版"]

# 条数上限来自 01 的标定：超过 8 条，每条分到的检索预算不足以支撑结论。
MAX_QUESTIONS = 8


@dataclass(frozen=True)
class Question:
    """一条必答问题。driver 说明它由 JD 的哪条职责驱动。"""

    text: str
    driver: str = "通用"


@dataclass(frozen=True)
class Module:
    """兜底模块的一格。group 区分波特五力与商业画布。"""

    name: str
    group: str


@dataclass(frozen=True)
class Brief:
    """确认门通过后，交给编排器的输入契约。"""

    company: str
    industry: str
    questions: tuple[str, ...]
    analog_products: tuple[str, ...]
    mode: Mode


@dataclass(frozen=True)
class Plan:
    company: str
    industry: str
    questions: tuple[Question, ...]
    modules: tuple[Module, ...]
    mode: Mode

    def validate(self) -> None:
        """检查这份清单能不能交给编排器。

        只查两条：问题不为空且不超上限；覆盖模块一格不少。
        「一格不少」是硬约束 —— 少一格就意味着报告会出现静默留白。
        """
        from .templates import COVERAGE

        expected = {(m.group, m.name) for m in COVERAGE}
        actual = {(m.group, m.name) for m in self.modules}
        missing = expected - actual
        if missing:
            raise ValueError(f"覆盖模块不完整，缺 {len(missing)} 格：{sorted(missing)}")

        if not self.questions:
            raise ValueError("必答问题不能为空")
        if len(self.questions) > MAX_QUESTIONS:
            raise ValueError(
                f"必答问题 {len(self.questions)} 条，超过上限 {MAX_QUESTIONS} 条。"
                "条数过多会让每条分到的检索预算不足以支撑结论。"
            )

    def add_question(self, text: str, driver: str = "通用") -> Plan:
        return replace(self, questions=(*self.questions, Question(text=text, driver=driver)))

    def remove_question(self, index: int) -> Plan:
        if not 0 <= index < len(self.questions):
            raise IndexError(f"问题下标越界：{index}")
        remaining = self.questions[:index] + self.questions[index + 1 :]
        return replace(self, questions=remaining)

    def update_question(self, index: int, text: str) -> Plan:
        if not 0 <= index < len(self.questions):
            raise IndexError(f"问题下标越界：{index}")
        updated = self.questions[index]
        replaced = (Question(text=text, driver=updated.driver),)
        questions = self.questions[:index] + replaced + self.questions[index + 1 :]
        return replace(self, questions=questions)

    def to_brief(self, analog_products: Sequence[str] = ()) -> Brief:
        self.validate()
        return Brief(
            company=self.company,
            industry=self.industry,
            questions=tuple(q.text for q in self.questions),
            analog_products=tuple(analog_products),
            mode=self.mode,
        )
