"""生成一份报告 HTML。

用法：
    python scripts/report.py --industry 智能电动车            # 命中缓存则零成本
    python scripts/report.py --industry 智能电动车 --no-cache  # 强制重跑
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dotenv import load_dotenv  # noqa: E402

from market_research.llm import from_env  # noqa: E402
from market_research.render.adapt import sections_from_industry  # noqa: E402
from market_research.render.html import render_report  # noqa: E402
from market_research.render.models import Report  # noqa: E402
from market_research.research.cache import IndustryCache  # noqa: E402
from market_research.research.generate import (  # noqa: E402
    IndustryResearcher,
    UnverifiableLayerError,
)
from market_research.research.search import from_env as search_from_env  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--industry", default="智能电动车")
    parser.add_argument("--company", default="蔚来 NIO")
    parser.add_argument("--role", default="AI 产品经理－端侧智能体方向")
    parser.add_argument("--out", type=Path, default=Path("output/report.html"))
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--cache-root", type=Path, default=Path(".cache/industry"))
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(relativeCreated)6.0fs %(message)s",
    )
    load_dotenv()

    cache = IndustryCache(root=args.cache_root)
    layer = None if args.no_cache else cache.load(args.industry)
    if layer is not None:
        age = cache.age_days(args.industry) or 0
        print(f"命中缓存（{age} 天前），未产生费用")
    else:
        started = time.time()
        try:
            layer = IndustryResearcher(
                searcher=search_from_env(max_results=5),
                llm=from_env(max_tokens=args.max_tokens),
            ).research(args.industry)
        except UnverifiableLayerError as err:
            print(f"未通过校验：{err}")
            return 2
        cache.save(layer)
        print(f"行业层生成完成，耗时 {time.time() - started:.0f} 秒")

    report = Report(
        company=args.company,
        role=args.role,
        industry=layer.industry,
        version="定制版",
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        sections=sections_from_industry(layer),
    )

    html = render_report(report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")
    print(f"已写入 {args.out}（{len(html) // 1024} KB，{report.sections.__len__()} 节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
