"""draft 模式：一份 JD 进来，两屏内容出去（issue 04 的验收工具）。

第一屏 = JD 草案（公司/行业/岗位/职责/要求）
第二屏 = 必答问题清单 + 兜底模块 + 版本标记

不检索、不撰写，只做两次抽取与设计，成本可忽略。

用法：
    python -m uv run python scripts/draft.py --file docs/samples/nio-a159233-jd.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from market_research.jd import Draft, FetchFailed, JdFetcher, JdParser, Kind  # noqa: E402
from market_research.llm import from_env  # noqa: E402
from market_research.plan import Brief, Plan, generate_plan  # noqa: E402

load_dotenv()


def render_screen_one(draft: Draft) -> str:
    lines = [
        "## 第一屏：JD 草案",
        "",
        "| 字段 | 值 |",
        "| --- | --- |",
        f"| 公司 | {draft.company or '—'} |",
        f"| 行业 | {draft.industry or '—'} |",
        f"| 岗位 | {draft.position or '—'} |",
        f"| 职责条目 | {len(draft.responsibilities)} 条 |",
        f"| 任职要求 | {len(draft.requirements)} 条 |",
        f"| 来源 | {draft.source_ref} |",
    ]
    if draft.missing:
        lines += ["", f"未读到：{'、'.join(draft.missing)}"]
    return "\n".join(lines)


def render_screen_two(plan: Plan) -> str:
    lines = [
        "## 第二屏：确认门",
        "",
        f"版本：**{plan.mode}**　　必答问题：{len(plan.questions)} 条　　"
        f"覆盖模块：{len(plan.modules)} 格",
        "",
        "### 必答问题",
        "",
        "| # | 问题 | 驱动来源 |",
        "| --- | --- | --- |",
    ]
    for i, q in enumerate(plan.questions, 1):
        driver = q.driver if len(q.driver) <= 30 else q.driver[:28] + "…"
        lines.append(f"| {i} | {q.text} | {driver} |")

    lines += ["", "### 兜底模块", ""]
    for group in ("五力", "画布"):
        names = [m.name for m in plan.modules if m.group == group]
        lines.append(f"- **{group}**（{len(names)} 格）：{'、'.join(names)}")
    return "\n".join(lines)


def render_brief(brief: Brief) -> str:
    lines = [
        "## 提交后交给编排器的输入契约",
        "",
        "```json",
        "{",
        f'  "目标公司": "{brief.company}",',
        f'  "目标行业": "{brief.industry}",',
        f'  "版本": "{brief.mode}",',
        f'  "必答问题": {len(brief.questions)} 条,',
        f'  "类比产品": {list(brief.analog_products)},',
        "}",
        "```",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="JD → draft 两屏")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", type=Path, help="本地 JD 文本文件")
    group.add_argument("--url", help="JD 链接")
    args = parser.parse_args()

    if args.url:
        fetched = JdFetcher().fetch(args.url)
        if isinstance(fetched, FetchFailed):
            print(f"抓取失败：{fetched.reason}")
            print(f"建议：{fetched.hint}")
            return 2
        text: str = fetched.text
        ref: str = fetched.url
        kind: Kind = "link"
    else:
        text = args.file.read_text(encoding="utf-8")
        ref = str(args.file)
        kind = "text"

    llm = from_env(max_tokens=1500)
    draft = JdParser(llm).parse(text=text, ref=ref, kind=kind)
    plan = generate_plan(draft, llm)
    brief = plan.to_brief()

    print("# draft 模式\n")
    print(render_screen_one(draft))
    print()
    print(render_screen_two(plan))
    print()
    print(render_brief(brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
