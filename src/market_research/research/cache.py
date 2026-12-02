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

from .models import (
    Cell,
    ChainAnalysis,
    ChainTier,
    CompanyLayer,
    Concentration,
    Fact,
    FinanceLayer,
    FinancePeriod,
    Hit,
    IndustryAnalysis,
    IndustryLayer,
    RdAction,
    RDPeople,
    RDSpend,
    Security,
    Segment,
    StageAnalysis,
    StageSignal,
    TrendYear,
)

DEFAULT_TTL_DAYS = 30


@dataclass
class IndustryCache:
    root: Path
    ttl_days: int = DEFAULT_TTL_DAYS

    def path_for(self, industry: str) -> Path:
        return self.root / f"{_safe_name(industry)}.json"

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


def _safe_name(name: str) -> str:
    return "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip() or "unnamed"


def _cells_payload(cells: tuple[Cell, ...]) -> list[dict[str, Any]]:
    return [asdict(c) for c in cells]


def _cells_from_dict(raw: Any) -> tuple[Cell, ...]:
    return tuple(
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
        for c in raw
    )


def _hits_from_dict(raw: Any) -> tuple[Hit, ...]:
    return tuple(
        Hit(
            title=str(h["title"]),
            url=str(h["url"]),
            content=str(h.get("content") or ""),
            score=float(h.get("score") or 0.0),
        )
        for h in raw or []
    )


def _layer_from_dict(data: dict[str, Any]) -> IndustryLayer:
    return IndustryLayer(
        industry=str(data["industry"]),
        cells=_cells_from_dict(data["cells"]),
        hits=_hits_from_dict(data.get("hits")),
    )


@dataclass
class CompanyCache:
    """公司层缓存。键是公司名，不叠行业 —— 一家公司只做一份。

    过期时间与行业层分开给：公司层的「近期动作」半年前就该作废，
    比市场份额掉得更快。
    """

    root: Path
    ttl_days: int = 14

    def path_for(self, company: str) -> Path:
        return self.root / f"{_safe_name(company)}.json"

    def load(self, company: str, today: date | None = None) -> CompanyLayer | None:
        path = self.path_for(company)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        if saved_at is None or ((today or date.today()) - saved_at).days > self.ttl_days:
            return None
        try:
            return CompanyLayer(
                company=str(data["company"]),
                industry=str(data.get("industry") or ""),
                cells=_cells_from_dict(data["cells"]),
                hits=_hits_from_dict(data.get("hits")),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, layer: CompanyLayer, today: date | None = None) -> Path:
        path = self.path_for(layer.company)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": (today or date.today()).isoformat(),
            "company": layer.company,
            "industry": layer.industry,
            "cells": _cells_payload(layer.cells),
            "hits": [asdict(h) for h in layer.hits],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def age_days(self, company: str, today: date | None = None) -> int | None:
        path = self.path_for(company)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        return None if saved_at is None else ((today or date.today()) - saved_at).days


def is_expired(saved_at: date, today: date, ttl_days: int = DEFAULT_TTL_DAYS) -> bool:
    return today - saved_at > timedelta(days=ttl_days)


@dataclass
class AnalysisCache:
    """生命周期与价值链的缓存，键是行业。

    两个视图都是从行业层推出来的，行业层没变它们就不该变 ——
    所以过期时间跟行业层一致，行业层一刷新，这里跟着失效（用 --refresh industry 时一并重算）。
    """

    root: Path
    ttl_days: int = DEFAULT_TTL_DAYS

    def path_for(self, industry: str) -> Path:
        return self.root / f"{_safe_name(industry)}.json"

    def load(self, industry: str, today: date | None = None) -> IndustryAnalysis | None:
        path = self.path_for(industry)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        if saved_at is None or ((today or date.today()) - saved_at).days > self.ttl_days:
            return None
        try:
            return IndustryAnalysis(
                stage=_stage_from_dict(data.get("stage")),
                chain=_chain_from_dict(data.get("chain")),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, industry: str, analysis: IndustryAnalysis, today: date | None = None) -> Path:
        path = self.path_for(industry)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": (today or date.today()).isoformat(),
            "stage": asdict(analysis.stage) if analysis.stage else None,
            "chain": asdict(analysis.chain) if analysis.chain else None,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def age_days(self, industry: str, today: date | None = None) -> int | None:
        path = self.path_for(industry)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        return None if saved_at is None else ((today or date.today()) - saved_at).days


def _stage_from_dict(raw: Any) -> StageAnalysis | None:
    if not isinstance(raw, dict):
        return None
    signals = tuple(
        StageSignal(
            name=str(s["name"]),
            text=str(s["text"]),
            fact=Fact(
                claim=str(s["fact"]["claim"]),
                url=str(s["fact"]["url"]),
                quote=str(s["fact"]["quote"]),
                year=s["fact"].get("year"),
                metric=s["fact"].get("metric"),
                is_summary=bool(s["fact"].get("is_summary", True)),
            ),
        )
        for s in raw.get("signals") or []
    )
    actions = tuple(
        RdAction(layer=str(a.get("layer") or ""), action=str(a["action"]), why=str(a["why"]))
        for a in raw.get("actions") or []
    )
    return StageAnalysis(
        stage=str(raw["stage"]),
        reason=str(raw.get("reason") or ""),
        signals=signals,
        actions=actions,
        concentration=_concentration_from_dict(raw.get("concentration")),
        evidence=_hits_from_dict(raw.get("evidence")),
        note=str(raw.get("note") or ""),
    )


def _concentration_from_dict(raw: Any) -> Concentration | None:
    if not isinstance(raw, dict) or not raw.get("fact"):
        return None
    fact = raw["fact"]
    return Concentration(
        metric=str(raw.get("metric") or ""),
        value=str(raw.get("value") or ""),
        scope=str(raw.get("scope") or ""),
        fact=Fact(
            claim=str(fact["claim"]),
            url=str(fact["url"]),
            quote=str(fact["quote"]),
            year=fact.get("year"),
            metric=fact.get("metric"),
            is_summary=bool(fact.get("is_summary", True)),
        ),
    )


def _chain_from_dict(raw: Any) -> ChainAnalysis | None:
    if not isinstance(raw, dict):
        return None
    tiers = tuple(
        ChainTier(
            name=str(t["name"]),
            role=str(t.get("role") or ""),
            nodes=tuple(str(n) for n in t.get("nodes") or []),
        )
        for t in raw.get("tiers") or []
    )
    return ChainAnalysis(tiers=tiers)


@dataclass
class FinanceCache:
    """财务层缓存，键是公司。

    过期只给 3 天：财报披露是季度事件，但接口会在披露后几天里补数据、
    改口径，缓存一个季度就会把「刚出的季报」漏掉。
    """

    root: Path
    ttl_days: int = 3

    def path_for(self, company: str) -> Path:
        return self.root / f"{_safe_name(company)}.json"

    def load(self, company: str, today: date | None = None) -> FinanceLayer | None:
        path = self.path_for(company)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        if saved_at is None or ((today or date.today()) - saved_at).days > self.ttl_days:
            return None
        try:
            security = data["security"]
            source = data.get("source")
            return FinanceLayer(
                security=Security(
                    code=str(security["code"]),
                    name=str(security["name"]),
                    market=str(security["market"]),
                    secucode=str(security["secucode"]),
                ),
                periods=tuple(
                    FinancePeriod(
                        label=str(p["label"]),
                        report_date=str(p["report_date"]),
                        revenue=p.get("revenue"),
                        revenue_yoy=p.get("revenue_yoy"),
                        gross_margin=p.get("gross_margin"),
                        net_margin=p.get("net_margin"),
                        net_profit=p.get("net_profit"),
                        roe=p.get("roe"),
                        debt_ratio=p.get("debt_ratio"),
                        currency=str(p.get("currency") or "CNY"),
                    )
                    for p in data.get("periods") or []
                ),
                readings=tuple(str(r) for r in data.get("readings") or []),
                segments=tuple(
                    Segment(
                        name=str(s["name"]),
                        revenue=float(s["revenue"]),
                        share=s.get("share"),
                        gross_margin=s.get("gross_margin"),
                    )
                    for s in data.get("segments") or []
                ),
                segment_basis=str(data.get("segment_basis") or ""),
                rd=(
                    RDSpend(
                        amount=float(rd["amount"]),
                        label=str(rd.get("label") or ""),
                        revenue_share=rd.get("revenue_share"),
                        people=rd.get("people"),
                        is_total=bool(rd.get("is_total", True)),
                    )
                    if (rd := data.get("rd"))
                    else None
                ),
                trend=tuple(
                    TrendYear(
                        year=str(t["year"]),
                        revenue=float(t["revenue"]),
                        rd=t.get("rd"),
                        rd_yoy=t.get("rd_yoy"),
                        capex=t.get("capex"),
                        ocf=t.get("ocf"),
                        currency=str(t.get("currency") or "CNY"),
                    )
                    for t in data.get("trend") or []
                ),
                rd_people=(
                    RDPeople(
                        people=int(people["people"]),
                        total=int(people["total"]),
                        ratio=float(people["ratio"]),
                        label=str(people.get("label") or ""),
                    )
                    if (people := data.get("rd_people"))
                    else None
                ),
                source=(
                    Fact(
                        claim=str(source["claim"]),
                        url=str(source["url"]),
                        quote=str(source["quote"]),
                        year=source.get("year"),
                        metric=source.get("metric"),
                        is_summary=bool(source.get("is_summary", False)),
                    )
                    if source
                    else None
                ),
                note=str(data.get("note") or ""),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, company: str, layer: FinanceLayer, today: date | None = None) -> Path:
        path = self.path_for(company)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": (today or date.today()).isoformat(),
            "security": asdict(layer.security),
            "periods": [asdict(p) for p in layer.periods],
            "readings": list(layer.readings),
            "segments": [asdict(s) for s in layer.segments],
            "segment_basis": layer.segment_basis,
            "rd": asdict(layer.rd) if layer.rd else None,
            "trend": [asdict(t) for t in layer.trend],
            "rd_people": asdict(layer.rd_people) if layer.rd_people else None,
            "source": asdict(layer.source) if layer.source else None,
            "note": layer.note,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def age_days(self, company: str, today: date | None = None) -> int | None:
        path = self.path_for(company)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        return None if saved_at is None else ((today or date.today()) - saved_at).days
