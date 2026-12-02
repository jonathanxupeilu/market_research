"""JD 的数据形态与外部依赖协议。

这里只有数据和对外的接口约定，没有实现 —— 让解析逻辑与抓取逻辑可以
各自替换、各自测试。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal, Protocol

Kind = Literal["link", "text"]

# 允许人工覆盖的字段。超出这个范围说明调用方搞错了，直接报错而不是静默忽略。
OVERRIDABLE = ("company", "industry", "position")


@dataclass(frozen=True)
class Draft:
    """一次 JD 解析的结果。draft 模式下的产物，供确认门展示与修改。"""

    company: str
    industry: str
    position: str
    responsibilities: tuple[str, ...]
    requirements: tuple[str, ...]
    missing: tuple[str, ...]
    kind: Kind
    source_ref: str

    def with_overrides(self, overrides: Mapping[str, str]) -> Draft:
        """返回覆盖后的新对象。原对象不变 —— draft 要能随时回到初始值。"""
        unknown = set(overrides) - set(OVERRIDABLE)
        if unknown:
            raise ValueError(f"不支持覆盖的字段：{sorted(unknown)}")
        return replace(
            self,
            company=overrides.get("company", self.company),
            industry=overrides.get("industry", self.industry),
            position=overrides.get("position", self.position),
        )


@dataclass(frozen=True)
class FetchedText:
    """抓取成功的正文。"""

    text: str
    url: str


@dataclass(frozen=True)
class FetchFailed:
    """抓取失败。不抛异常 —— 失败是预期路径，要变成给使用者的提示。"""

    reason: str
    hint: str


class LlmClient(Protocol):
    """模型客户端。只暴露一个方法，方便测试时替换成假实现。"""

    def complete(self, system: str, user: str) -> str: ...


class HttpGet(Protocol):
    """最小 HTTP 约定。返回 (状态码, 正文)，异常自行抛出。"""

    def get(self, url: str, headers: dict[str, str] | None = None) -> tuple[int, str]: ...
