"""一条 JD 进来，一页报告出去 —— 三屏背后的那条命令。

屏 1 贴 JD、屏 2 改问题、屏 3 看报告，命令行这里一次跑完，中间结果打印出来。
它也是验收工具：本机服务（`scripts/demo.py`）走的是同一条路，两边结果必须一致。

用法：
    python scripts/pipeline.py --jd docs/samples/nio-a159233-jd.md
    python scripts/pipeline.py --url "https://www.zhipin.com/job_detail/xxx.html"
    python scripts/pipeline.py --jd note.txt --answers answers.sample.json
    python scripts/pipeline.py --jd note.txt --dry-run     # 只跑到必答问题，不检索、不花钱

--company / --industry / --role 用来盖掉解析结果：模型认错了公司名，人工得能改回来。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dotenv import load_dotenv  # noqa: E402

from market_research.jd import Draft, FetchFailed, JdFetcher, JdParser  # noqa: E402
from market_research.llm import from_env  # noqa: E402
from market_research.pipeline import (  # noqa: E402
    LAYERS,
    Job,
    PipelineError,
    normalize_company,
    run,
)
from market_research.plan import MAX_QUESTIONS, generate_plan  # noqa: E402

# focus 是交给写判断那一步的额外上下文。职责原文比岗位名有用得多：
# 「端侧智能体的场景定义与量产落地」这种话，只有原文里才有。
FOCUS_LIMIT = 400


def _read_source(args: argparse.Namespace, fetcher: JdFetcher) -> tuple[str, str, str]:
    """返回 (正文, 来源标记, 类型)。抓不到链接就直说要粘正文，不抛异常。"""
    if args.url:
        got = fetcher.fetch(args.url)
        if isinstance(got, FetchFailed):
            raise SystemExit(f"{got.reason}\n{got.hint}")
        return got.text, got.url, "link"
    if args.jd == "-":
        return sys.stdin.read(), "stdin", "text"
    path = Path(args.jd)
    if not path.exists():
        raise SystemExit(f"找不到 JD 文件：{path}")
    return path.read_text(encoding="utf-8"), str(path), "text"


def _show_draft(draft: Draft) -> None:
    print("\n屏 1 · 解析结果")
    print(f"  公司：{draft.company or '（未识别，用 --company 指定）'}")
    print(f"  行业：{draft.industry or '（未识别，用 --industry 指定）'}")
    print(f"  岗位：{draft.position or '（未识别）'}")
    print(f"  职责：{len(draft.responsibilities)} 条")
    for item in draft.responsibilities[:6]:
        print(f"    · {item}")
    if draft.missing:
        print(f"  没读到：{'、'.join(draft.missing)}")


def _focus_of(draft: Draft) -> str:
    """职责原文压成一行，超长截断。它的唯一用途是让判断那一步知道「面的是哪个岗」。"""
    body = "；".join(draft.responsibilities)
    text = f"岗位：{draft.position}；职责：{body}"
    return text[:FOCUS_LIMIT]


def main() -> int:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--jd", help="JD 文件路径，或 - 表示从标准输入读")
    source.add_argument("--url", help="职位页链接；抓不到会提示粘正文")
    parser.add_argument("--company", default="", help="覆盖解析出的公司名")
    parser.add_argument("--industry", default="", help="覆盖解析出的行业")
    parser.add_argument("--role", default="", help="覆盖解析出的岗位名")
    parser.add_argument("--answers", type=Path, default=Path("answers.sample.json"))
    parser.add_argument("--out", type=Path, default=Path("output/report.html"))
    parser.add_argument("--cache-root", type=Path, default=Path(".cache"))
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument(
        "--refresh", default="", help=f"只强制重跑某几层：{' / '.join(LAYERS)}"
    )
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument(
        "--dry-run", action="store_true", help="只跑到必答问题，不检索、不写页面、不花钱"
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(relativeCreated)6.0fs %(message)s",
    )
    load_dotenv()

    llm = from_env(max_tokens=args.max_tokens)
    text, ref, kind = _read_source(args, JdFetcher())
    draft = JdParser(llm).parse(text, ref, kind)  # type: ignore[arg-type]
    draft = draft.with_overrides(
        {
            k: v
            for k, v in (
                ("company", args.company),
                ("industry", args.industry),
                ("position", args.role),
            )
            if v
        }
    )
    _show_draft(draft)

    company = draft.company or args.company
    if not company:
        print("\n没有公司名，后面的检索无从下手。用 --company 指定，或补全 JD 正文。")
        return 2
    if clean := normalize_company(company):
        if clean != company:
            print(f"\n公司名归一：{company} → {clean}（括号里是工商全称，不参与检索）")
        company = clean

    plan = generate_plan(draft, llm)
    plan.validate()
    print(f"\n屏 2 · 必答问题（{len(plan.questions)}/{MAX_QUESTIONS} 条）")
    for index, question in enumerate(plan.questions, start=1):
        print(f"  {index}. [{question.driver}] {question.text}")

    if args.dry_run:
        print("\n--dry-run：到这里停，未检索、未花钱。")
        return 0

    job = Job(
        industry=draft.industry or args.industry,
        company=company,
        role=draft.position or args.role,
        focus=_focus_of(draft),
        responsibilities=draft.responsibilities,
        answers=args.answers,
        out=args.out,
        cache_root=args.cache_root,
        no_cache=args.no_cache,
        refresh=frozenset(x.strip() for x in args.refresh.split(",") if x.strip()),
        max_tokens=args.max_tokens,
    )

    print("\n屏 3 · 开始跑各层")
    try:
        outcome = run(job)
    except PipelineError as err:
        print(f"\n断了：{err}（层：{err.layer}）")
        return 2

    print(
        f"\n已写入 {outcome.out}（{outcome.kb} KB，七个维度，"
        f"{outcome.facts} 条来源，总耗时 {outcome.seconds} 秒）"
    )
    if outcome.cached:
        print(f"其中命中缓存的层：{'、'.join(outcome.cached)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
