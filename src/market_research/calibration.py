"""成本账本：记录每次调用，汇总成一张成本表。

标定实验的核心是一张能被信任的账本 —— 算错一分钱，整个预算决策就是错的。
"""

from __future__ import annotations

from dataclasses import dataclass, field

TOKENS_PER_MILLION = 1_000_000


class UnknownModelError(KeyError):
    """价格表里没有这个模型。宁可报错，也不能静默按零计费。"""

    def __init__(self, model: str) -> None:
        super().__init__(model)
        self.model = model

    def __str__(self) -> str:
        return f"价格表里没有模型 {self.model!r}，请先在价格表里登记单价"


@dataclass(frozen=True)
class Price:
    """某模型每百万 token 的单价（人民币元）。"""

    input_per_million: float
    output_per_million: float


@dataclass(frozen=True)
class Call:
    """一次模型调用。"""

    section: str
    model: str
    input_tokens: int
    output_tokens: int
    elapsed_ms: int


@dataclass
class _Tally:
    section: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    elapsed_ms: int = 0


@dataclass(frozen=True)
class SectionCost:
    """一个报告段的汇总。"""

    section: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost: float
    elapsed_ms: int


@dataclass(frozen=True)
class Report:
    """一张成本表。"""

    by_section: dict[str, SectionCost]
    total_cost: float
    total_elapsed_ms: int

    def to_markdown(self) -> str:
        header = "| 段 | 调用 | 输入token | 输出token | 花费(元) | 耗时(s) |"
        divider = "| --- | --- | --- | --- | --- | --- |"
        rows = [
            f"| {sc.section} | {sc.calls} | {sc.input_tokens} | {sc.output_tokens} "
            f"| {sc.cost:.2f} | {sc.elapsed_ms / 1000:.1f} |"
            for sc in self.by_section.values()
        ]
        total_calls = sum(sc.calls for sc in self.by_section.values())
        total_in = sum(sc.input_tokens for sc in self.by_section.values())
        total_out = sum(sc.output_tokens for sc in self.by_section.values())
        rows.append(
            f"| 合计 | {total_calls} | {total_in} | {total_out} "
            f"| {self.total_cost:.2f} | {self.total_elapsed_ms / 1000:.1f} |"
        )
        return "\n".join([header, divider, *rows])


@dataclass
class CalibrationLedger:
    """账本。按段汇总，算出花费与耗时。"""

    prices: dict[str, Price]
    _calls: list[Call] = field(default_factory=list)

    def record(self, call: Call) -> None:
        if call.model not in self.prices:
            raise UnknownModelError(call.model)
        self._calls.append(call)

    def cost_of(self, call: Call) -> float:
        price = self.prices[call.model]
        return (
            call.input_tokens / TOKENS_PER_MILLION * price.input_per_million
            + call.output_tokens / TOKENS_PER_MILLION * price.output_per_million
        )

    def report(self) -> Report:
        tallies: dict[str, _Tally] = {}
        for call in self._calls:
            tally = tallies.setdefault(call.section, _Tally(section=call.section))
            tally.calls += 1
            tally.input_tokens += call.input_tokens
            tally.output_tokens += call.output_tokens
            tally.cost += self.cost_of(call)
            tally.elapsed_ms += call.elapsed_ms

        by_section = {
            name: SectionCost(
                section=name,
                calls=tally.calls,
                input_tokens=tally.input_tokens,
                output_tokens=tally.output_tokens,
                cost=tally.cost,
                elapsed_ms=tally.elapsed_ms,
            )
            for name, tally in tallies.items()
        }
        return Report(
            by_section=by_section,
            total_cost=sum(s.cost for s in by_section.values()),
            total_elapsed_ms=sum(s.elapsed_ms for s in by_section.values()),
        )
