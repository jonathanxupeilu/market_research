"""检索通道（Tavily）。

只做一件事：给一句查询，拿回若干网页摘要。不做摘要、不做判断，
判断留给模型，追溯留给使用者。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .models import Hit

TAVILY_ENDPOINT = "https://api.tavily.com/search"


class SearchError(RuntimeError):
    """检索失败。宁可中断，也不要用一份残缺的材料去写报告。"""


class Searcher(Protocol):
    def search(self, query: str) -> tuple[Hit, ...]: ...


@dataclass
class TavilySearch:
    api_key: str
    max_results: int = 5
    depth: str = "basic"
    timeout: float = 30.0
    _client: httpx.Client = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._client = httpx.Client(timeout=self.timeout)

    def search(self, query: str) -> tuple[Hit, ...]:
        try:
            resp = self._client.post(
                TAVILY_ENDPOINT,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "query": query,
                    "search_depth": self.depth,
                    "max_results": self.max_results,
                    "include_raw_content": False,
                },
            )
        except httpx.RequestError as err:
            raise SearchError(f"检索请求失败：{err}") from err

        if resp.status_code != 200:
            raise SearchError(f"检索返回 {resp.status_code}：{resp.text[:200]}")

        return _to_hits(resp.json())


def _to_hits(payload: dict[str, Any]) -> tuple[Hit, ...]:
    out: list[Hit] = []
    for item in payload.get("results") or []:
        url = str(item.get("url") or "")
        if not url:
            continue
        out.append(
            Hit(
                title=str(item.get("title") or ""),
                url=url,
                content=str(item.get("content") or ""),
                score=float(item.get("score") or 0.0),
            )
        )
    return tuple(out)


def from_env(max_results: int = 5) -> TavilySearch:
    key = os.environ.get("TAVILY_API_KEY", "")
    if not key:
        raise SearchError("缺少环境变量 TAVILY_API_KEY。检查 .env 是否已填。")
    return TavilySearch(api_key=key, max_results=max_results)
