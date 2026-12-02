"""模型客户端：把 .env 里的配置变成可直接调用的对象。

只做一件事 —— 给定 system 与 user，返回文本。温度固定 0：抽取和判断都
不需要创造性，需要可重复。

两条边界处理写在这里而不是下游，因为下游看到空字符串只能猜原因：
输出被 token 上限截断，和模型真的返回空，是两种完全不同的故障。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI


class LlmOutputError(RuntimeError):
    """模型没有返回可用的文本。"""


@dataclass
class ChatClient:
    """OpenAI 兼容接口的客户端。DeepSeek、通义、智谱都能用同一份实现。"""

    model: str
    api_key: str
    base_url: str
    max_tokens: int = 16000
    reasoning_effort: str | None = "none"
    client: Any = None
    last_usage: dict[str, int] = field(default_factory=dict)
    _client: Any = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._client = self.client or OpenAI(api_key=self.api_key, base_url=self.base_url)

    def complete(self, system: str, user: str) -> str:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": self.max_tokens,
            "temperature": 0,
        }
        # 抽取类任务关掉思维链：实测 12000 token 全被思考吃光、正文输出为 0。
        # 这个任务只需要照着材料抄，不需要推理。
        if self.reasoning_effort:
            kwargs["reasoning_effort"] = self.reasoning_effort

        resp = self._client.chat.completions.create(**kwargs)
        usage = getattr(resp, "usage", None)
        if usage is not None:
            self.last_usage = {
                "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
            }

        choice = resp.choices[0]
        content = choice.message.content or ""
        if choice.finish_reason == "length":
            raise LlmOutputError(
                f"输出被截断：已达 max_tokens={self.max_tokens}，"
                f"已产出 {len(content)} 字符。提高上限或拆分任务。"
            )
        if not content.strip():
            raise LlmOutputError(
                f"模型返回空内容（finish_reason={choice.finish_reason}）。"
                "常见原因是推理 token 吃光了配额，尝试提高 max_tokens。"
            )
        return content


class MissingConfigError(RuntimeError):
    """环境变量缺失。宁可报错，也不要用空 Key 去请求然后拿到 401。"""


def from_env(prefix: str = "LLM_LIGHT", max_tokens: int = 16000) -> ChatClient:
    model = os.environ.get(f"{prefix}_MODEL", "")
    api_key = os.environ.get(f"{prefix}_API_KEY", "")
    base_url = os.environ.get(f"{prefix}_API_BASE", "")

    missing = [
        name
        for name, value in (
            (f"{prefix}_MODEL", model),
            (f"{prefix}_API_KEY", api_key),
            (f"{prefix}_API_BASE", base_url),
        )
        if not value
    ]
    if missing:
        raise MissingConfigError(f"缺少环境变量：{', '.join(missing)}。检查 .env 是否已填。")

    effort = os.environ.get(f"{prefix}_REASONING_EFFORT", "none").strip() or None
    return ChatClient(
        model=model,
        api_key=api_key,
        base_url=base_url,
        max_tokens=max_tokens,
        reasoning_effort=effort,
    )
