"""JD 摄入与解析。"""

from __future__ import annotations

from .fetch import JdFetcher, html_to_text
from .models import Draft, FetchedText, FetchFailed, HttpGet, Kind, LlmClient
from .parse import JdParser

__all__ = [
    "Draft",
    "FetchFailed",
    "FetchedText",
    "HttpGet",
    "JdFetcher",
    "JdParser",
    "Kind",
    "LlmClient",
    "html_to_text",
]
