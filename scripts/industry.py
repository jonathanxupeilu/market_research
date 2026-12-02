"""跑一次行业层，检查「每个数字都能追溯」这条不变量在真实材料下站不站得住。

用法：
    python scripts/industry.py --industry 智能电动车
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dotenv import load_dotenv  # noqa: E402

from market_research.llm import from_env  # noqa: E402
from market_research.research.cache import IndustryCache  # noqa: E402
from market_research.research.generate import (  # noqa: E402
    IndustryResearcher,
    UnverifiableLayerError,
)
from market_research.research.models import IndustryLayer  # noqa: E402
from market_research.research.search import from_env as search_from_env  # noqa: E402
from market_research.research.validate import downgrade_stale  # noqa: E402


def render(layer: IndustryLayer) -> str:
    lines = [
        f"# {layer.industry} · 行业层",
        "",
        f"材料 {len(layer.hits)} 篇，事实 {layer.fact_count} 条",
        "",
    ]
    by_name = {h.url: h for h in layer.hits}
    for cell in layer.cells:
        mark = {"有结论": "有", "无公开信息": "缺", "不适用": "—"}[cell.status]
        lines.append(f"## [{mark}] {cell.name}")
        if cell.text:
            lines.append(cell.text)
        if cell.note:
            lines.append(f"（{cell.note}）")
        for fact in cell.facts:
            src = by_name.get(fact.url)
            label = "摘要" if fact.is_summary else "全文"
            stale = "，**参考**" if downgrade_stale(fact, 2026) else ""
            lines.append(
                f"- {fact.claim}  ← 引文「{fact.quote[:50]}」"
                f" | {label}{stale} | {src.title if src else fact.url}"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--industry", default="智能电动车")
    parser.add_argument("--focus", default="")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--max-tokens", type=int, default=5000)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--verbose", action="store_true", help="打印各阶段耗时")
    parser.add_argument("--no-cache", action="store_true", help="忽略缓存强制重跑")
    parser.add_argument("--cache-root", type=Path, default=Path(".cache/industry"))
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(relativeCreated)6.0fs %(message)s",
    )
    load_dotenv()

    cache = IndustryCache(root=args.cache_root)
    if not args.no_cache:
        cached = cache.load(args.industry)
        if cached is not None:
            age = cache.age_days(args.industry) or 0
            print(f"# 命中缓存（{age} 天前生成），未产生检索与模型费用\n")
            text = render(cached)
            print(text)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(text, encoding="utf-8")
            return 0

    researcher = IndustryResearcher(
        searcher=search_from_env(max_results=5),
        llm=from_env(max_tokens=args.max_tokens),
    )

    started = time.time()
    try:
        layer = researcher.research(args.industry, year=args.year, focus=args.focus)
    except UnverifiableLayerError as err:
        print(f"未通过校验：{err}")
        return 2
    elapsed = time.time() - started

    cache.save(layer)
    text = render(layer)
    print(text)
    print(f"\n耗时 {elapsed:.1f} 秒")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
