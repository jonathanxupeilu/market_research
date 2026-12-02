"""模型客户端：把 .env 里的配置变成可直接调用的对象。

只做一件事 —— 给定 system 与 user，返回文本。温度固定 0：抽取和判断都
不需要创造性，需要可重复。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from openai import OpenAI


@dataclass
class ChatClient:
    """OpenAI 兼容接口的客户端。DeepSeek、通义、智谱都能用同一份实现。"""

    model: str
    api_key: str
    base_url: str
    max_tokens: int = 2000
    _client: OpenAI = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)

    def complete(self, system: str, user: str) -> str:
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=self.max_tokens,
            temperature=0,
        )
        return resp.choices[0].message.content or ""


class MissingConfigError(RuntimeError):
    """环境变量缺失。宁可报错，也不要用空 Key 去请求然后拿到 401。"""


def from_env(prefix: str = "LLM_LIGHT", max_tokens: int = 2000) -> ChatClient:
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

    return ChatClient(model=model, api_key=api_key, base_url=base_url, max_tokens=max_tokens)
