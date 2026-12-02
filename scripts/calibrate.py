"""标定实验脚本（issue 01）。

目的只有一个：把「5 分钟 / 5 元出一份报告」从估算变成数字。

用法：
    python scripts/calibrate.py --dry-run            # 按高峰价算（保守）
    python scripts/calibrate.py --dry-run --offpeak  # 按空闲价算
    python scripts/calibrate.py --run                # 真实跑一次（未实现）

单价来源：DeepSeek 官方价目表，2026-12-02 核对。
高峰时段为北京时间工作日 09:00-12:00、14:00-18:00；其余时段及周末、
法定节假日执行空闲价，恰为高峰的一半。
只取缓存未命中价 —— 宁可高估，不可低估。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

load_dotenv()

from market_research.calibration import (  # noqa: E402
    CalibrationLedger,
    Call,
    Price,
)

# 真实单价（元 / 百万 token）。切换厂商只改这两张表，不动逻辑。
# 模型 ID 以服务端返回为准：deepseek-flash / deepseek-v4-pro。
PEAK_PRICES: dict[str, Price] = {
    "deepseek-flash": Price(input_per_million=2.0, output_per_million=8.0),
    "deepseek-v4-pro": Price(input_per_million=9.0, output_per_million=27.0),
}

OFFPEAK_PRICES: dict[str, Price] = {
    "deepseek-flash": Price(input_per_million=1.0, output_per_million=4.0),
    "deepseek-v4-pro": Price(input_per_million=4.5, output_per_million=13.5),
}

# 模型型号走配置，不写死在逻辑里。换厂商只改 .env。
LIGHT_MODEL = os.environ.get("LLM_LIGHT_MODEL", "deepseek-flash")
FLAGSHIP_MODEL = os.environ.get("LLM_FLAGSHIP_MODEL", "deepseek-v4-pro")

# 默认全部走轻量。要升级某段，在 .env 里写 LLM_FLAGSHIP_SECTIONS=优化建议
FLAGSHIP_SECTIONS: set[str] = {
    s.strip() for s in os.environ.get("LLM_FLAGSHIP_SECTIONS", "").split(",") if s.strip()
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

TARGET_COST_YUAN = 5.0
TARGET_SECONDS = 300
# 检索阶段可并行；撰写段只能串行。判定按实际架构算，不拿串行耗时吓自己。
PARALLELISM = 4


def build_ledger(
    profile: dict[str, dict[str, int]],
    prices: dict[str, Price],
) -> CalibrationLedger:
    ledger = CalibrationLedger(prices)
    for section, spec in profile.items():
        model = FLAGSHIP_MODEL if section in FLAGSHIP_SECTIONS else LIGHT_MODEL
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
    seconds = report_ms / 1000 / PARALLELISM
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
    parser.add_argument("--offpeak", action="store_true", help="按空闲时段半价计算")
    parser.add_argument("--run", action="store_true", help="真实跑一次（未实现）")
    args = parser.parse_args()

    if args.run:
        print("真实运行尚未实现，依赖两件未完成的事：")
        print("  ① 检索与接口的调用路径（issue 05 / 06 未做）")
        print("  ② .env 里填 LLM_LIGHT_MODEL / LLM_FLAGSHIP_MODEL 与对应 API Key")
        print("当前请用 --dry-run。")
        return 1

    if not args.dry_run:
        parser.print_help()
        return 2

    prices = OFFPEAK_PRICES if args.offpeak else PEAK_PRICES
    pricing_note = "空闲时段价（工作日 9-12、14-18 之外）" if args.offpeak else "高峰时段价"
    print("# 标定：三档画像的成本与耗时\n")
    print(f"> 单价取自 DeepSeek 官方价目表，按{pricing_note}，只计缓存未命中。\n")

    for name, profile in PROFILES.items():
        ledger = build_ledger(profile, prices)
        report = ledger.report()
        print(f"## {name} 档\n")
        print(report.to_markdown())
        print()
        print(f"结论：{verdict(report.total_cost, report.total_elapsed_ms)}")
        print()
        print(
            "以上为串行耗时。并行度 "
            f"{PARALLELISM} 之后约 {report.total_elapsed_ms / 1000 / PARALLELISM:.0f} 秒。\n"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
