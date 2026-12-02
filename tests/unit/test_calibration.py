"""一次调用花了多少钱。"""

import pytest

from market_research.calibration import CalibrationLedger, Call, Price, UnknownModelError

PRICES = {
    "light": Price(input_per_million=2.0, output_per_million=8.0),
    "flagship": Price(input_per_million=15.0, output_per_million=60.0),
}


def test_one_call_costs_input_plus_output() -> None:
    ledger = CalibrationLedger(PRICES)
    ledger.record(
        Call(
            section="行业趋势",
            model="light",
            input_tokens=500_000,
            output_tokens=100_000,
            elapsed_ms=12_000,
        )
    )

    report = ledger.report()

    assert report.total_cost == pytest.approx(1.8)


def test_costs_and_elapsed_are_grouped_by_section() -> None:
    ledger = CalibrationLedger(PRICES)
    ledger.record(Call("行业趋势", "light", 500_000, 100_000, 12_000))
    ledger.record(Call("行业趋势", "light", 100_000, 20_000, 3_000))
    ledger.record(Call("公司位置", "flagship", 200_000, 50_000, 40_000))

    report = ledger.report()

    trend = report.by_section["行业趋势"]
    assert trend.cost == pytest.approx(2.16)
    assert trend.calls == 2
    assert trend.elapsed_ms == 15_000

    position = report.by_section["公司位置"]
    assert position.cost == pytest.approx(6.0)

    assert report.total_cost == pytest.approx(8.16)
    assert report.total_elapsed_ms == 55_000


def test_unknown_model_is_rejected_at_record_time() -> None:
    ledger = CalibrationLedger(PRICES)

    with pytest.raises(UnknownModelError) as exc:
        ledger.record(Call("行业趋势", "unknown-model", 1_000, 1_000, 100))

    assert "unknown-model" in str(exc.value)
    assert ledger.report().total_cost == 0.0


def test_table_lists_every_section_and_a_total_row() -> None:
    ledger = CalibrationLedger(PRICES)
    ledger.record(Call("行业趋势", "light", 500_000, 100_000, 12_000))
    ledger.record(Call("公司位置", "flagship", 200_000, 50_000, 40_000))

    lines = ledger.report().to_markdown().splitlines()

    assert lines[0] == "| 段 | 调用 | 输入token | 输出token | 花费(元) | 耗时(s) |"
    assert "| 行业趋势 | 1 | 500000 | 100000 | 1.80 | 12.0 |" in lines
    assert "| 公司位置 | 1 | 200000 | 50000 | 6.00 | 40.0 |" in lines
    assert "| 合计 | 2 | 700000 | 150000 | 7.80 | 52.0 |" in lines
