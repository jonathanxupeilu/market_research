"""连通性自检：确认 .env 里的模型与 Key 可用，并量真实 token 消耗。

这是标定实验里「真实运行」的第一步 —— 不先证明通道通，后面所有成本数字
都只是算术题。

用法：
    python -m uv run python scripts/check_llm.py                    # 最小探针
    python -m uv run python scripts/check_llm.py --file 材料.md      # 量真实文本的 token
    python -m uv run python scripts/check_llm.py --model deepseek-v4-pro --prompt "..."
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI

load_dotenv()

DEFAULT_PROMPT = "用一句话说明什么是波特五力模型。"


def main() -> int:
    parser = argparse.ArgumentParser(description="模型连通性自检")
    parser.add_argument(
        "--model",
        default=os.environ.get("LLM_LIGHT_MODEL", "deepseek-flash"),
        help="模型 ID，默认取 .env 的 LLM_LIGHT_MODEL",
    )
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, help="探针问题")
    parser.add_argument(
        "--file",
        type=Path,
        help="把该文件正文附在问题后面，用来量真实材料吃多少 token",
    )
    parser.add_argument("--max-tokens", type=int, default=300, help="输出上限")
    args = parser.parse_args()

    key = os.environ.get("LLM_LIGHT_API_KEY", "")
    base = os.environ.get("LLM_LIGHT_API_BASE", "")
    if not key or not base:
        print("缺 LLM_LIGHT_API_KEY 或 LLM_LIGHT_API_BASE，检查 .env 是否存在且已填。")
        return 1

    user_content = args.prompt
    if args.file is not None:
        body = args.file.read_text(encoding="utf-8")
        user_content = f"{args.prompt}\n\n---\n{body}"
        print(f"附带材料：{args.file.name}，{len(body)} 字符")

    client = OpenAI(api_key=key, base_url=base)

    started = time.monotonic()
    try:
        resp = client.chat.completions.create(
            model=args.model,
            messages=[{"role": "user", "content": user_content}],
            max_tokens=args.max_tokens,
        )
    except APIError as err:
        print(f"调用失败：{type(err).__name__}")
        print(f"  {err}")
        print("\n常见原因：模型 ID 写错、Key 无效、账户余额为 0。")
        return 1
    elapsed = time.monotonic() - started

    print(f"模型：{resp.model}")
    print(f"耗时：{elapsed:.2f} s")
    if resp.usage is not None:
        print(
            f"token：输入 {resp.usage.prompt_tokens} / "
            f"输出 {resp.usage.completion_tokens} / "
            f"合计 {resp.usage.total_tokens}"
        )
    answer = (resp.choices[0].message.content or "").strip()
    print(f"回答：{answer[:300]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
