"""标定实验脚本（issue 01）。

目的只有一个：把「5 分钟 / 5 元出一份报告」从估算变成数字。

用法：
    python scripts/calibrate.py --dry-run     # 用三档假设画像算账，不联网
    python scripts/calibrate.py --run         # 真实跑一次，需先配好 .env（未实现）

注意：DEFAULT_PRICES 里的单价是**占位值**，必须替换成你实际在用的模型报价。
     占位值算出来的结论只能看量级，不能当结论用。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from market_research.calibration import (  # noqa: E402
    CalibrationLedger,
    Call,
    Price,
)

# 占位单价（元 / 百万 token）。替换成真实报价后结论才有效。
DEFAULT_PRICES = {
    "light": Price(input_per_million=2.0, output_per_million=8.0),
    "flagship": Price(input_per_million=15.0, output_per_million=60.0),
}

# 三档画像：每段多少次调用、每次多少 token、每次多久。
# 一档 = 一种检索深度假设，用来看「钱和时间」怎么随深度走。
PROFILES: dict[str, dict[str, dict[str, int]]] = {
    "省": {
        "行业趋势": {"calls": 3, "in": 40_000, "out": 2_500, "ms": 8_000},
        "竞争格局": {"calls": 3, "in": 40_000, "out": 2_500, "ms": 8_000},
        "上下游": {"calls": 2, "in": 30_000, "out": 2_000, "ms": 7_000},
        "商业画布": {"calls": 2, "in": 30_000, "out": 2_000, "ms": 7_000},
        "公司位置": {"calls": 2, "in": 25_000, "out": 2_000, "ms": 6_000},
        "产品优缺点": {"calls": 2, "in": 25_000, "out": 2_500, "ms": 7_000},
        "优化建议": {"calls": 2, "in": 20_000, "out": 3_000, "ms": 9_000},
    },
    "标准": {
        "行业趋势": {"calls": 5, "in": 70_000, "out": 3_000, "ms": 9_000},
        "竞争格局": {"calls": 5, "in": 70_000, "out": 3_000, "ms": 9_000},
        "上下游": {"calls": 3, "in": 50_000, "out": 2_500, "ms": 8_000},
        "商业画布": {"calls": 3, "in": 50_000, "out": 2_500, "ms": 8_000},
        "公司位置": {"calls": 3, "in": 45_000, "out": 2_500, "ms": 7_000},
        "产品优缺点": {"calls": 4, "in": 45_000, "out": 3_000, "ms": 8_000},
        "优化建议": {"calls": 3, "in": 35_000, "out": 4_000, "ms": 10_000},
    },
    "深": {
        "行业趋势": {"calls": 8, "in": 110_000, "out": 4_000, "ms": 10_000},
        "竞争格局": {"calls": 8, "in": 110_000, "out": 4_000, "ms": 10_000},
        "上下游": {"calls": 5, "in": 80_000, "out": 3_000, "ms": 9_000},
        "商业画布": {"calls": 5, "in": 80_000, "out": 3_000, "ms": 9_000},
        "公司位置": {"calls": 5, "in": 70_000, "out": 3_000, "ms": 8_000},
        "产品优缺点": {"calls": 6, "in": 70_000, "out": 4_000, "ms": 9_000},
        "优化建议": {"calls": 4, "in": 55_000, "out": 5_000, "ms": 12_000},
    },
}

# 判断建议用哪个档位：前三段（行业、格局、上下游）要吃检索，用轻量模型；
# 后两段（建议、成品）要下判断，用旗舰模型。
MODEL_BY_SECTION = {
    "优化建议": "flagship",
}

TARGET_COST_YUAN = 5.0
TARGET_SECONDS = 300


def build_ledger(profile: dict[str, dict[str, int]]) -> CalibrationLedger:
    ledger = CalibrationLedger(DEFAULT_PRICES)
    for section, spec in profile.items():
        model = MODEL_BY_SECTION.get(section, "light")
        for _ in range(spec["calls"]):
            ledger.record(
                Call(
                    section=section,
                    model=model,
                    input_tokens=spec["in"],
                    output_tokens=spec["out"],
                    elapsed_ms=spec["ms"],
                )
            )
    return ledger


def verdict(report_cost: float, report_ms: int) -> str:
    seconds = report_ms / 1000
    within_cost = report_cost <= TARGET_COST_YUAN
    within_time = seconds <= TARGET_SECONDS
    if within_cost and within_time:
        return "成立：花费与耗时都在目标内"
    if not within_cost and not within_time:
        return "不成立：钱和时间都超"
    if not within_cost:
        return "不成立：时间够，钱超"
    return "不成立：钱够，时间超"


def main() -> int:
    parser = argparse.ArgumentParser(description="标定实验")
    parser.add_argument("--dry-run", action="store_true", help="用假设画像算账，不联网")
    parser.add_argument("--run", action="store_true", help="真实跑一次（未实现）")
    args = parser.parse_args()

    if args.run:
        print("真实运行尚未实现。需要先确定：① 轻量/旗舰模型具体型号与报价（写进 .env）")
        print("② 检索与接口的调用路径（05/06 两片未做）。当前请用 --dry-run。")
        return 1

    if not args.dry_run:
        parser.print_help()
        return 2

    print("# 标定：三档画像的成本与耗时\n")
    print("> 单价为占位值，替换成真实报价后结论才有效。\n")

    for name, profile in PROFILES.items():
        ledger = build_ledger(profile)
        report = ledger.report()
        print(f"## {name} 档\n")
        print(report.to_markdown())
        print()
        print(f"结论：{verdict(report.total_cost, report.total_elapsed_ms)}")
        print()
        print("以上为串行耗时。若检索阶段并行度 4，耗时约 "
              f"{report.total_elapsed_ms / 1000 / 4:.0f} 秒。\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
