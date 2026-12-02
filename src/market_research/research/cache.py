"""行业层缓存。

同一行业只该付一次检索和判断的钱。投十家公司若都在智能电动车行业，
行业层就复用十次 —— 这是「5 分钟、2 元」真正站得住的原因。

过期是硬要求：行业层里全是市场份额、渗透率这类会变的数，
一份半年前的缓存比没有缓存更危险。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .models import Cell, Fact, Hit, IndustryLayer

DEFAULT_TTL_DAYS = 30


@dataclass
class IndustryCache:
    root: Path
    ttl_days: int = DEFAULT_TTL_DAYS

    def path_for(self, industry: str) -> Path:
        safe = "".join(ch for ch in industry if ch not in '\\/:*?"<>|').strip() or "unnamed"
        return self.root / f"{safe}.json"

    def load(self, industry: str, today: date | None = None) -> IndustryLayer | None:
        """命中返回行业层，未命中或过期返回 None。"""
        path = self.path_for(industry)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

        saved_at = _parse_date(data.get("saved_at"))
        if saved_at is None:
            return None
        now = today or date.today()
        if (now - saved_at).days > self.ttl_days:
            return None

        try:
            return _layer_from_dict(data)
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, layer: IndustryLayer, today: date | None = None) -> Path:
        path = self.path_for(layer.industry)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": (today or date.today()).isoformat(),
            "industry": layer.industry,
            "cells": [asdict(c) for c in layer.cells],
            "hits": [asdict(h) for h in layer.hits],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def age_days(self, industry: str, today: date | None = None) -> int | None:
        """缓存里那份材料生成于几天前。命中时告诉使用者，不能让它悄悄变旧。"""
        path = self.path_for(industry)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        return None if saved_at is None else ((today or date.today()) - saved_at).days


def _parse_date(raw: Any) -> date | None:
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return None


def _layer_from_dict(data: dict[str, Any]) -> IndustryLayer:
    cells = tuple(
        Cell(
            name=str(c["name"]),
            status=c["status"],
            text=str(c.get("text") or ""),
            facts=tuple(
                Fact(
                    claim=str(f["claim"]),
                    url=str(f["url"]),
                    quote=str(f["quote"]),
                    year=f.get("year"),
                    metric=f.get("metric"),
                    is_summary=bool(f.get("is_summary", True)),
                )
                for f in c.get("facts") or []
            ),
            note=str(c.get("note") or ""),
        )
        for c in data["cells"]
    )
    hits = tuple(
        Hit(
            title=str(h["title"]),
            url=str(h["url"]),
            content=str(h.get("content") or ""),
            score=float(h.get("score") or 0.0),
        )
        for h in data.get("hits") or []
    )
    return IndustryLayer(industry=str(data["industry"]), cells=cells, hits=hits)


def is_expired(saved_at: date, today: date, ttl_days: int = DEFAULT_TTL_DAYS) -> bool:
    return today - saved_at > timedelta(days=ttl_days)
