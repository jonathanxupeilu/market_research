"""生成一份单页页面 —— 行业层 + 公司层 + 财务层 + 判断层 + 两个再分析视图。

只产出 HTML。PDF 是页面右上角「生成 PDF 文件」按钮触发浏览器打印，
不在脚本里默认生成 —— 每次跑都出一份 PDF，等于每次都要重排一次版。

这个脚本是「已经知道公司、行业、岗位」时的入口，也就是调试屏 3 用的。
真要从一份 JD 跑到报告，走 `scripts/pipeline.py`；两者跑的是同一条管线。

用法：
    python scripts/report.py --industry 智能电动车 --company 蔚来 NIO   # 命中缓存则零成本
    python scripts/report.py --no-cache                                # 全部重跑
    python scripts/report.py --refresh analysis                        # 只重算生命周期与价值链
    python scripts/report.py --refresh finance                         # 只重新拉财务接口
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dotenv import load_dotenv  # noqa: E402

from market_research.pipeline import LAYERS, Job, PipelineError, run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--industry", default="智能电动车")
    parser.add_argument("--company", default="蔚来 NIO")
    parser.add_argument("--role", default="AI 产品经理－端侧智能体方向")
    parser.add_argument("--focus", default="", help="额外关注点，来自 JD 或使用者补充")
    parser.add_argument("--out", type=Path, default=Path("output/report.html"))
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument(
        "--refresh",
        default="",
        help=f"只强制重跑某几层：{' / '.join(LAYERS)}，逗号分隔",
    )
    parser.add_argument("--cache-root", type=Path, default=Path(".cache"))
    parser.add_argument(
        "--answers",
        type=Path,
        default=Path("answers.sample.json"),
        help="输入页填好的 answers.json（只有产品判断）；默认取示例文件",
    )
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(relativeCreated)6.0fs %(message)s",
    )
    load_dotenv()

    job = Job(
        industry=args.industry,
        company=args.company,
        role=args.role,
        focus=args.focus,
        answers=args.answers,
        out=args.out,
        cache_root=args.cache_root,
        no_cache=args.no_cache,
        refresh=frozenset(x.strip() for x in args.refresh.split(",") if x.strip()),
        max_tokens=args.max_tokens,
    )
    try:
        outcome = run(job)
    except PipelineError as err:
        print(err)
        return 2

    print(
        f"已写入 {outcome.out}（{outcome.kb} KB，七个维度，"
        f"{outcome.facts} 条来源，总耗时 {outcome.seconds} 秒）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
