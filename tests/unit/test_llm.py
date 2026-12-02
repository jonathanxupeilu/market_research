"""模型客户端的行为边界。

重点是别把上游的「空响应」当成正常结果往下传 —— 那会让错误在下游
变成一句莫名其妙的「模型没有返回 JSON」，排查成本高得多。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from market_research.llm import ChatClient, LlmOutputError


def fake_client(content: str | None, finish_reason: str = "stop") -> Any:
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message, finish_reason=finish_reason)
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    resp = SimpleNamespace(choices=[choice], usage=usage)

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            return resp

    return SimpleNamespace(chat=SimpleNamespace(completions=Completions()))


def make(content: str | None, finish_reason: str = "stop") -> ChatClient:
    return ChatClient(
        model="deepseek-flash",
        api_key="k",
        base_url="http://x",
        client=fake_client(content, finish_reason),
    )


def test_normal_reply_is_returned() -> None:
    assert make('{"a":1}').complete(system="s", user="u") == '{"a":1}'


def test_empty_reply_raises_instead_of_passing_through() -> None:
    with pytest.raises(LlmOutputError, match="空"):
        make("").complete(system="s", user="u")


def test_truncated_reply_names_the_token_limit() -> None:
    """finish_reason=length 说明输出被截断，报错要指出是 token 不够，而不是格式不对。"""
    with pytest.raises(LlmOutputError, match="max_tokens"):
        make('{"a":', finish_reason="length").complete(system="s", user="u")


def test_usage_is_recorded_for_cost_accounting() -> None:
    client = make('{"a":1}')
    client.complete(system="s", user="u")

    assert client.last_usage == {"prompt_tokens": 10, "completion_tokens": 5}


def test_reasoning_effort_is_sent_when_configured() -> None:
    """抽取任务关掉思维链。实测不关会让思考吃光 max_tokens，正文输出为 0。"""
    seen: dict[str, Any] = {}

    class Completions:
        def create(self, **kwargs: Any) -> Any:
            seen.update(kwargs)
            message = SimpleNamespace(content='{"a":1}')
            return SimpleNamespace(
                choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None
            )

    client = ChatClient(
        model="m",
        api_key="k",
        base_url="http://x",
        client=SimpleNamespace(chat=SimpleNamespace(completions=Completions())),
    )

    client.complete(system="s", user="u")

    assert seen["reasoning_effort"] == "none"
