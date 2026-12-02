"""JD 摄入与解析的命令行入口（issue 03 的验收工具）。

用法：
    python -m uv run python scripts/parse_jd.py --file docs/samples/nio-a159233-jd.md
    python -m uv run python scripts/parse_jd.py --url "https://www.zhipin.com/job_detail/xxx.html"

抓不住链接会自动降级提示粘贴，不中断。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from market_research.jd import Draft, FetchFailed, JdFetcher, JdParser, Kind  # noqa: E402
from market_research.llm import from_env  # noqa: E402

load_dotenv()


def render(draft: Draft) -> str:
    lines = [
        f"# 解析结果：{draft.company or '（未识别）'}",
        "",
        "| 字段 | 值 |",
        "| --- | --- |",
        f"| 公司 | {draft.company or '—'} |",
        f"| 行业 | {draft.industry or '—'} |",
        f"| 岗位 | {draft.position or '—'} |",
        f"| 来源类型 | {draft.kind} |",
        f"| 来源 | {draft.source_ref} |",
        "",
        f"## 职责条目（{len(draft.responsibilities)} 条）",
        "",
    ]
    lines += [f"{i}. {item}" for i, item in enumerate(draft.responsibilities, 1)] or ["（无）"]
    lines += ["", f"## 任职要求（{len(draft.requirements)} 条）", ""]
    lines += [f"{i}. {item}" for i, item in enumerate(draft.requirements, 1)] or ["（无）"]

    if draft.missing:
        lines += ["", "## 未读到（需人工补充）", ""]
        lines += [f"- {item}" for item in draft.missing]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="解析 JD 为结构化草案")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", type=Path, help="本地 JD 文本文件")
    group.add_argument("--url", help="JD 链接")
    parser.add_argument("--max-tokens", type=int, default=1500, help="输出上限")
    args = parser.parse_args()

    if args.url:
        result = JdFetcher().fetch(args.url)
        if isinstance(result, FetchFailed):
            print(f"抓取失败：{result.reason}")
            print(f"建议：{result.hint}")
            print("\n降级方式：把正文存成文件，用 --file 再跑一次。")
            return 2
        text: str = result.text
        ref: str = result.url
        kind: Kind = "link"
    else:
        text = args.file.read_text(encoding="utf-8")
        ref = str(args.file)
        kind = "text"

    llm = from_env(max_tokens=args.max_tokens)
    draft = JdParser(llm).parse(text=text, ref=ref, kind=kind)
    print(render(draft))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
