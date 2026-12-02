"""财务数据层：从公开接口取合并口径的财务指标。

为什么这一层不经过模型：财务数字必须和接口里的字段一模一样，
模型抄错一位小数，读者没法发现。所以这里直接读接口、直接格式化，
「读数」也只是把字段翻译成人话，不做解释、不做预测。

接口是东方财富的公开 F10 数据（美股 / 港股 / A 股各一套报表），
不需要密钥，但随时可能改字段或限流 —— 所以失败一律返回空，
渲染层看到空就不画这块，绝不用占位数顶替。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .models import (
    Fact,
    FinanceLayer,
    FinancePeriod,
    RDPeople,
    RDSpend,
    Security,
    Segment,
    TrendYear,
)

log = logging.getLogger(__name__)

DATACENTER = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
SUGGEST = "https://searchapi.eastmoney.com/api/suggest/get"
SUGGEST_TOKEN = "D43BF722C8E33BDC906FB84D85E326E8"

MAX_PERIODS = 6
"""趋势图最多画六期。再长一屏放不下，也没人从八根柱子里多看出什么。"""


@dataclass(frozen=True)
class MarketSpec:
    """一个市场的报表名、字段映射、代码后缀。

    三个市场的字段名完全不同（营收：OPERATE_INCOME / TOTALOPERATEREVE），
    在这里一次对齐，下游只认 canonical 名，不必到处写 if 市场。
    """

    report: str
    suffix: str
    board: str
    f10: str
    fields: dict[str, tuple[str, ...]]
    label_key: str
    quarterly: bool
    yoy_is_ratio: bool = False


MARKETS: dict[str, MarketSpec] = {
    "美股": MarketSpec(
        report="RPT_USF10_FN_GMAININDICATOR",
        suffix=".N",
        board="美股",
        f10="https://emweb.securities.eastmoney.com/PC_USF10/FinancialAnalysis/index?type=web&code={code}",
        fields={
            "revenue": ("OPERATE_INCOME",),
            "revenue_yoy": ("OPERATE_INCOME_YOY",),
            "gross_margin": ("GROSS_PROFIT_RATIO",),
            "net_margin": ("NET_PROFIT_RATIO",),
            "net_profit": ("PARENT_HOLDER_NETPROFIT",),
            "roe": ("ROE_AVG",),
            "debt_ratio": ("DEBT_ASSET_RATIO",),
        },
        label_key="REPORT_TYPE",
        quarterly=True,
    ),
    "港股": MarketSpec(
        report="RPT_HKF10_FN_MAININDICATOR",
        suffix=".HK",
        board="港股",
        f10="https://emweb.securities.eastmoney.com/PC_HKF10/NewFinancialAnalysis/index?type=web&code={code}",
        fields={
            "revenue": ("OPERATE_INCOME",),
            "revenue_yoy": ("OPERATE_INCOME_YOY",),
            "gross_margin": ("GROSS_PROFIT_RATIO",),
            "net_margin": ("NET_PROFIT_RATIO",),
            "net_profit": ("HOLDER_PROFIT",),
            "roe": ("ROE_AVG",),
            "debt_ratio": ("DEBT_ASSET_RATIO",),
        },
        label_key="REPORT_TYPE",
        quarterly=False,
    ),
    "A股": MarketSpec(
        report="RPT_F10_FINANCE_MAINFINADATA",
        suffix=".SZ",
        board="A股",
        f10="https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/index?type=web&code={code}",
        fields={
            "revenue": ("TOTALOPERATEREVE",),
            "revenue_yoy": ("TOTALOPERATEREVETZ",),
            "gross_margin": ("XSMLL",),
            "net_margin": ("XSJLL",),
            "net_profit": ("PARENTNETPROFIT",),
            "roe": ("ROEJQ",),
            "debt_ratio": ("ZCFZL",),
        },
        label_key="REPORT_DATE_NAME",
        quarterly=False,
        yoy_is_ratio=True,
    ),
}

MARKET_OF_CLASSIFY = {"UsStock": "美股", "HK": "港股", "AStock": "A股"}

CURRENCY_SIGN = {"CNY": "¥", "USD": "$", "HKD": "HK$"}
CURRENCY_ALIAS = {"人民币": "CNY", "美元": "USD", "港元": "HKD", "港币": "HKD"}

# 收入构成：A 股走「主营构成」宽表，美港股只能从利润表长表里取分项科目。
MAINOP_REPORT = "RPT_F10_FN_MAINOP"
INCOME_REPORT = {"美股": "RPT_USF10_FN_INCOME", "港股": "RPT_HKF10_FN_INCOME"}

INCOME_ITEMS: dict[str, dict[str, str]] = {
    # 美股与港股用的是同一套 STD_ITEM_CODE，但研发费用所在科目不同：
    # 美股 004007001，港股 004010010。硬编码科目号是因为接口没有名字可查。
    "美股": {"total": "004001999", "main": "004001001", "other": "004001002", "rd": "004007001"},
    "港股": {"total": "004001999", "main": "004001001", "other": "004001002", "rd": "004010010"},
}

MAINOP_TYPE_PRODUCT = "2"
"""主营构成的分类方式：1 按行业、2 按产品、3 按地区。优先按产品。"""

# 现金流：A 股是宽表（一行一期），美港股是长表（一行一个科目）。
# 报表名不好猜：美股/港股是 USSK / HKSK，不是 USF10 / HKF10。
CASHFLOW_REPORT = {
    "美股": "RPT_USSK_FN_CASHFLOW",
    "港股": "RPT_HKSK_FN_CASHFLOW",
    "A股": "RPT_F10_FINANCE_GCASHFLOW",
}
CASH_ITEMS: dict[str, dict[str, str]] = {
    # 同样是「买固定资产」，美股给负数、港股给正数，取绝对值统一成正的资本开支。
    "美股": {"ocf": "003999", "capex": "005002"},
    "港股": {"ocf": "003999", "capex": "005005"},
    "A股": {"ocf": "NETCASH_OPERATE", "capex": "CONSTRUCT_LONG_ASSET"},
}

MAX_YEARS = 5
"""年度趋势最多五年。再做长，页面撑不住，判断也用不上十年前的数字。"""

MAX_SEGMENTS = 5
"""收入构成最多列五块。再多就是长尾，读者记不住，页面也撑不开。"""

MIN_SEGMENT_SHARE = 1.0
"""占比不到百分之一的碎块不进页面。A 股主营构成里常有一个「其他 0.0%」，
列出来只会让人以为漏了什么。"""



class FinanceError(RuntimeError):
    """接口不可用。上层据此把这节留空，不用假数据顶替。"""


class Fetcher(Protocol):
    def get(self, url: str, params: dict[str, str]) -> dict[str, Any]: ...


@dataclass
class HttpxFetcher:
    timeout: float = 20.0

    def get(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, params=params)
        except httpx.HTTPError as err:
            # 断网、超时、DNS 挂了都要变成 FinanceError：
            # 财务只是页面上的一块，不该因为它连不上整份报告就跑不出来。
            raise FinanceError(f"网络不可用：{err}") from err
        if resp.status_code != 200:
            raise FinanceError(f"接口返回 {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as err:
            raise FinanceError(f"接口返回的不是 JSON：{err}") from err
        if not isinstance(payload, dict):
            raise FinanceError("接口返回结构异常")
        return payload


def _num(raw: Any) -> float | None:
    """接口里缺失值给 null，也有给 '-' 的。两种都当没有。"""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _pick(row: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = _num(row.get(key))
        if value is not None:
            return value
    return None


def _label(raw: dict[str, Any], spec: MarketSpec) -> str:
    text = str(raw.get(spec.label_key) or "").strip()
    # 美股报表给 "2026/Q3"，其余给 "2026三季报" / "2026年三季报"。统一成一眼能读的短标签。
    if "/" in text:
        year, _, quarter = text.partition("/")
        return f"{year}Q{quarter.replace('Q', '')}"
    return text.replace("年", "")


def _report_date(raw: dict[str, Any]) -> str:
    return str(raw.get("REPORT_DATE") or "")[:10]


def resolve_security(company: str, fetcher: Fetcher) -> Security | None:
    """公司名 / 股票代码 → 带市场信息的证券。

    「蔚来 NIO」这种混写很常见，所以整串先试一次，不行再按空格拆开逐个试。
    """
    candidates = [company.strip()]
    parts = [p for p in company.replace("/", " ").split() if p.strip()]
    candidates.extend(parts)
    seen: set[str] = set()
    for query in candidates:
        if not query or query in seen:
            continue
        seen.add(query)
        try:
            payload = fetcher.get(
                SUGGEST,
                {"input": query, "type": "14", "token": SUGGEST_TOKEN, "count": "10"},
            )
        except FinanceError as err:
            log.info("[财务] 代码检索失败：%s", err)
            continue
        table = payload.get("QuotationCodeTable") or {}
        for item in table.get("Data") or []:
            market = MARKET_OF_CLASSIFY.get(str(item.get("Classify") or ""))
            if market is None:
                continue
            code = str(item.get("Code") or "").strip()
            if not code:
                continue
            return Security(
                code=code,
                name=str(item.get("Name") or code),
                market=market,
                secucode=_secucode(code, market, str(item.get("MktNum") or "")),
            )
    return None


def _secucode(code: str, market: str, mkt_num: str) -> str:
    if market == "美股":
        return f"{code}.N" if mkt_num == "106" else f"{code}.O"
    if market == "港股":
        return f"{code}.HK"
    # A 股：沪市 1 开头，深市 0/3 开头，北交所 8/4 开头。
    if code.startswith(("6", "9")):
        return f"{code}.SH"
    if code.startswith(("4", "8")):
        return f"{code}.BJ"
    return f"{code}.SZ"


def _to_periods(rows: list[dict[str, Any]], spec: MarketSpec) -> tuple[FinancePeriod, ...]:
    periods: list[FinancePeriod] = []
    for row in rows:
        date = _report_date(row)
        revenue = _pick(row, spec.fields["revenue"])
        if not date or revenue is None:
            continue
        yoy = _pick(row, spec.fields["revenue_yoy"])
        if yoy is not None and spec.yoy_is_ratio:
            # A 股这套接口的同比字段是小数（0.0067 = 0.67%），别的市场是百分数。
            yoy *= 100
        periods.append(
            FinancePeriod(
                label=_label(row, spec) or date,
                report_date=date,
                revenue=revenue,
                revenue_yoy=yoy,
                gross_margin=_pick(row, spec.fields["gross_margin"]),
                net_margin=_pick(row, spec.fields["net_margin"]),
                net_profit=_pick(row, spec.fields["net_profit"]),
                roe=_pick(row, spec.fields["roe"]),
                debt_ratio=_pick(row, spec.fields["debt_ratio"]),
                currency=_currency(row),
            )
        )
    periods.sort(key=lambda p: p.report_date, reverse=True)
    return tuple(periods[:MAX_PERIODS])


def _currency(row: dict[str, Any]) -> str:
    """接口给的是「人民币」，代码字段才是 CNY。展示要用符号，所以统一成代码。"""
    raw = str(row.get("CURRENCY_ABBR") or row.get("CURRENCY") or "CNY").strip()
    return CURRENCY_ALIAS.get(raw, raw)


def _prefer_quarterly(rows: list[dict[str, Any]], spec: MarketSpec) -> list[dict[str, Any]]:
    """美股同一期有两个口径（单季报 / 累计季报）。趋势图用单季，柱子之间才可比。"""
    if not spec.quarterly:
        return rows
    single = [r for r in rows if str(r.get("DATE_TYPE") or "") == "单季报"]
    return single or rows


def _rows(
    fetcher: Fetcher,
    report: str,
    secucode: str,
    *,
    size: int = 60,
    extra_filter: str = "",
) -> list[dict[str, Any]]:
    """拉一次 F10 报表。失败抛 FinanceError，由调用方决定是整块留白还是只丢一小节。"""
    payload = fetcher.get(
        DATACENTER,
        {
            "reportName": report,
            "columns": "ALL",
            "filter": f'(SECUCODE="{secucode}")' + extra_filter,
            "pageSize": str(size),
            "sortColumns": "REPORT_DATE",
            "sortTypes": "-1",
            "source": "HSF10",
            "client": "PC",
        },
    )
    result = payload.get("result")
    if not isinstance(result, dict):
        message = str(payload.get("message") or "接口没有返回数据")
        raise FinanceError(message)
    return [r for r in result.get("data") or [] if isinstance(r, dict)]


def fetch_finance(security: Security, fetcher: Fetcher) -> FinanceLayer:
    spec = MARKETS[security.market]
    try:
        # 多拉一些：趋势要用五年年报，最早那年还得有上一年才能算同比
        rows = _rows(fetcher, spec.report, security.secucode, size=MAX_PERIODS * 6)
    except FinanceError as err:
        return FinanceLayer(security=security, note=f"财务接口不可用：{err}")

    periods = _to_periods(_prefer_quarterly(rows, spec), spec)
    if not periods:
        return FinanceLayer(security=security, note="该证券没有可解析的财务数据。")

    # 收入构成与研发是加餐：拿不到就少这两块，不能让主口径跟着一起没了。
    try:
        segments, basis = _segments(security, fetcher, rows, periods[0])
    except FinanceError as err:
        log.info("[财务] 收入构成取不到：%s", err)
        segments, basis = (), ""
    rd = _rd_from_rows(rows) if security.market == "A股" else None
    if rd is None and security.market != "A股":
        try:
            rd = _rd_overseas(security, fetcher, periods[0])
        except FinanceError as err:
            log.info("[财务] 研发费用取不到：%s", err)

    # 历年趋势要再拉一次现金流表。同样当加餐处理：挂了就少这一块。
    try:
        trend = _trend(security, fetcher, rows)
    except FinanceError as err:
        log.info("[财务] 现金流取不到：%s", err)
        trend = ()
    rd_people = _rd_people(rows) if security.market == "A股" else None

    url = spec.f10.format(code=security.code)
    return FinanceLayer(
        security=security,
        periods=periods,
        segments=segments,
        segment_basis=basis,
        rd=rd,
        trend=trend,
        rd_people=rd_people,
        source=Fact(
            claim=_claim(periods[0], security),
            url=url,
            quote=_quote(periods[0]),
            metric=f"{security.market} F10 · 合并口径",
            is_summary=False,
        ),
        readings=readings(periods) + trend_readings(trend),
    )


# ── 收入构成 ────────────────────────────────────────────────────
def _segments(
    security: Security,
    fetcher: Fetcher,
    rows: list[dict[str, Any]],
    latest: FinancePeriod,
) -> tuple[tuple[Segment, ...], str]:
    if security.market == "A股":
        return _segments_a_share(security, fetcher)
    return _segments_overseas(security, fetcher, latest)


def _segments_overseas(
    security: Security, fetcher: Fetcher, latest: FinancePeriod
) -> tuple[tuple[Segment, ...], str]:
    """美港股：从利润表长表里取「主营 / 其他」两个科目。

    同一报告日在接口里会有单季报和累计季报两套数，混用会得出
    「单季营收配中报占比」这种错配。所以按报表类型整组取，
    再挑营收与页面上那张卡最接近的一组 —— 让拆解和上面的数字对得上。
    """
    items = INCOME_ITEMS[security.market]
    rows = _rows(
        fetcher,
        INCOME_REPORT[security.market],
        security.secucode,
        size=400,
        extra_filter=f"(REPORT_DATE='{latest.report_date}')",
    )
    groups: dict[str, dict[str, tuple[str, float]]] = {}
    labels: dict[str, str] = {}
    for row in rows:
        kind = str(row.get("REPORT_TYPE") or "").strip()
        code = str(row.get("STD_ITEM_CODE") or "").strip()
        amount = _num(row.get("AMOUNT"))
        if not kind or not code or amount is None:
            continue
        groups.setdefault(kind, {})[code] = (str(row.get("ITEM_NAME") or code), amount)
        detail = str(row.get("REPORT_TYPE_DETAILS") or "").strip()
        if detail:
            labels.setdefault(kind, detail.replace("年 ", "").replace(" ", ""))
    if not groups:
        return (), ""

    kind, picked = min(
        groups.items(),
        key=lambda kv: abs(kv[1].get(items["total"], ("", 0.0))[1] - (latest.revenue or 0.0)),
    )
    total = picked.get(items["total"], ("", 0.0))[1]
    parts = [picked[c] for c in (items["main"], items["other"]) if c in picked]
    if len(parts) < 2 or total <= 0:
        return (), ""

    segments = tuple(
        Segment(
            name=name,
            revenue=amount,
            share=round(amount / total * 100, 1),
        )
        for name, amount in sorted(parts, key=lambda p: -p[1])
    )
    return segments, _period_label(labels.get(kind, ""), total, latest)


def _period_label(detail: str, total: float, latest: FinancePeriod) -> str:
    """口径标签要和上面那张营收卡对得上。

    卡片写 2026Q3，构成面板却写「2026年 第三季报」，读者会以为两处不是同一期。
    营收相等就是同一期，直接用卡片上的标签。
    """
    if latest.revenue and abs(total - latest.revenue) <= max(1.0, latest.revenue * 0.01):
        return latest.label
    return detail or latest.label


def _segments_a_share(
    security: Security, fetcher: Fetcher
) -> tuple[tuple[Segment, ...], str]:
    """A 股：主营构成宽表，一格一块业务，还带毛利率。

    优先「按产品」；没有就退到「按行业」。两者都不改名字，
    接口写「汽车、汽车相关产品及其他产品」，页面上就照抄。
    """
    rows = _rows(fetcher, MAINOP_REPORT, security.secucode, size=300)
    if not rows:
        return (), ""
    for want, tag in ((MAINOP_TYPE_PRODUCT, "按产品"), ("1", "按行业")):
        picked = [r for r in rows if str(r.get("MAINOP_TYPE") or "") == want]
        if not picked:
            continue
        latest_date = max(str(r.get("REPORT_DATE") or "") for r in picked)
        same = [r for r in picked if str(r.get("REPORT_DATE") or "") == latest_date]
        segments: list[Segment] = []
        for row in same:
            revenue = _num(row.get("MAIN_BUSINESS_INCOME"))
            if revenue is None or revenue <= 0:
                continue
            share = _num(row.get("MBI_RATIO"))
            margin = _num(row.get("GROSS_RPOFIT_RATIO"))
            if share is not None and share * 100 < MIN_SEGMENT_SHARE:
                continue
            segments.append(
                Segment(
                    name=str(row.get("ITEM_NAME") or "").strip() or "未命名",
                    revenue=revenue,
                    # 接口给的是小数（0.7985），页面上要的是 79.9
                    share=round(share * 100, 1) if share is not None else None,
                    gross_margin=round(margin * 100, 1) if margin is not None else None,
                )
            )
        if not segments:
            continue
        segments.sort(key=lambda s: -s.revenue)
        basis = f"{tag} · {str(same[0].get('REPORT_NAME') or '').strip()}"
        return tuple(segments[:MAX_SEGMENTS]), basis
    return (), ""


# ── 研发投入 ────────────────────────────────────────────────────
def _rd_from_rows(rows: list[dict[str, Any]]) -> RDSpend | None:
    """A 股的研发投入在主要指标宽表里，但只在年报和部分季报披露。

    取最近一个有值的期，并把期次写在页面上 —— 否则「研发投入 634 亿」
    会被当成 2026 三季报的数，实际那是 2025 年报。
    """
    best: tuple[str, RDSpend] | None = None
    for row in rows:
        amount = _num(row.get("RDEXPEND"))
        if amount is None or amount <= 0:
            continue
        date = _report_date(row)
        if best is not None and date <= best[0]:
            continue
        revenue = _num(row.get("TOTALOPERATEREVE"))
        people = _num(row.get("RDPERSONNEL"))
        best = (
            date,
            RDSpend(
                amount=amount,
                label=str(row.get("REPORT_DATE_NAME") or date),
                revenue_share=round(amount / revenue * 100, 1) if revenue else None,
                people=int(people) if people else None,
                is_total=True,
            ),
        )
    return best[1] if best else None


def _rd_overseas(
    security: Security, fetcher: Fetcher, latest: FinancePeriod
) -> RDSpend | None:
    """美港股利润表里的研发费用。是费用化的当期支出，不含资本化部分。"""
    items = INCOME_ITEMS[security.market]
    rows = _rows(
        fetcher,
        INCOME_REPORT[security.market],
        security.secucode,
        size=400,
        extra_filter=f"(REPORT_DATE='{latest.report_date}')",
    )
    # 和收入构成同样的道理：单季与累计两套数不能混，挑营收对得上的那一组。
    groups: dict[str, dict[str, float]] = {}
    labels: dict[str, str] = {}
    for row in rows:
        kind = str(row.get("REPORT_TYPE") or "").strip()
        code = str(row.get("STD_ITEM_CODE") or "").strip()
        amount = _num(row.get("AMOUNT"))
        if not kind or not code or amount is None:
            continue
        groups.setdefault(kind, {})[code] = amount
        detail = str(row.get("REPORT_TYPE_DETAILS") or "").strip()
        if detail:
            labels.setdefault(kind, detail.replace("年 ", "").replace(" ", ""))
    if not groups:
        return None
    kind, picked = min(
        groups.items(),
        key=lambda kv: abs(kv[1].get(items["total"], 0.0) - (latest.revenue or 0.0)),
    )
    amount = picked.get(items["rd"])
    if amount is None or amount <= 0:
        return None
    total = picked.get(items["total"])
    return RDSpend(
        amount=amount,
        label=_period_label(labels.get(kind, ""), total or 0.0, latest),
        revenue_share=round(amount / total * 100, 1) if total else None,
        is_total=False,
    )


# ── 历年趋势 ────────────────────────────────────────────────────
def _annual_year(row: dict[str, Any]) -> str:
    """只认年报。三家市场的季度口径不一样（A 股给累计、美股给单季），
    混着比会得出「营收在涨、现金流在崩」这种假的趋势。
    """
    report = str(row.get("REPORT") or "")
    date = _report_date(row)
    if report.endswith("/FY"):
        return date[:4]
    if str(row.get("REPORT_TYPE") or "") == "年报" and date.endswith("12-31"):
        return date[:4]
    return ""


def _trend(
    security: Security, fetcher: Fetcher, rows: list[dict[str, Any]]
) -> tuple[TrendYear, ...]:
    if security.market == "A股":
        return _trend_a_share(security, fetcher, rows)
    return _trend_overseas(security, fetcher)


def _trend_a_share(
    security: Security, fetcher: Fetcher, rows: list[dict[str, Any]]
) -> tuple[TrendYear, ...]:
    """A 股：营收与研发在主要指标宽表，资本开支在现金流宽表，两张表按年报期对齐。"""
    years: dict[str, dict[str, Any]] = {}
    for row in rows:
        date = _report_date(row)
        if not date.endswith("12-31"):
            continue
        revenue = _num(row.get("TOTALOPERATEREVE"))
        if revenue is None:
            continue
        years[date[:4]] = {
            "revenue": revenue,
            "rd": _num(row.get("RDEXPEND")),
            "currency": _currency(row),
        }

    cash = _rows(fetcher, CASHFLOW_REPORT["A股"], security.secucode, size=40)
    items = CASH_ITEMS["A股"]
    for row in cash:
        date = _report_date(row)
        if not date.endswith("12-31"):
            continue
        slot = years.setdefault(date[:4], {"revenue": None, "currency": _currency(row)})
        slot["ocf"] = _pick(row, (items["ocf"],))
        slot["capex"] = _pick(row, (items["capex"],))
    return _assemble(years)


def _trend_overseas(security: Security, fetcher: Fetcher) -> tuple[TrendYear, ...]:
    """美港股：现金流与利润都是长表，一行一个科目，先按「年 + 科目号」归集再拼。"""
    market = security.market
    cash_items = CASH_ITEMS[market]
    inc_items = INCOME_ITEMS[market]

    cash: dict[str, dict[str, float | None]] = {}
    for row in _rows(fetcher, CASHFLOW_REPORT[market], security.secucode, size=600):
        year = _annual_year(row)
        if not year:
            continue
        code = str(row.get("STD_ITEM_CODE") or "")
        if code:
            cash.setdefault(year, {})[code] = _num(row.get("AMOUNT"))

    income: dict[str, dict[str, float | None]] = {}
    # 长表是「一行一个科目」，一年三百来行，900 只够三年 —— 要五年就得拉满
    for row in _rows(fetcher, INCOME_REPORT[market], security.secucode, size=2600):
        year = _annual_year(row)
        if not year:
            continue
        code = str(row.get("STD_ITEM_CODE") or "")
        if code:
            income.setdefault(year, {})[code] = _num(row.get("AMOUNT"))
            income[year]["_currency"] = _currency(row)  # type: ignore[assignment]

    years: dict[str, dict[str, Any]] = {}
    for year, values in income.items():
        revenue = values.get(inc_items["total"])
        if revenue is None:
            continue
        flows = cash.get(year, {})
        years[year] = {
            "revenue": revenue,
            "rd": values.get(inc_items["rd"]),
            "ocf": flows.get(cash_items["ocf"]),
            "capex": flows.get(cash_items["capex"]),
            "currency": str(values.get("_currency") or "CNY"),
        }
    return _assemble(years)


def _assemble(years: dict[str, dict[str, Any]], limit: int = MAX_YEARS) -> tuple[TrendYear, ...]:
    """按年份从早到晚排，最近 limit 年。同比要拿上一年，哪怕上一年不在窗口里。"""
    usable = {y: v for y, v in years.items() if v.get("revenue")}
    ordered = sorted(usable)
    picked = ordered[-limit:]

    out: list[TrendYear] = []
    for year in picked:
        slot = usable[year]
        rd = slot.get("rd")
        rd_yoy: float | None = None
        prev = usable.get(str(int(year) - 1)) or {}
        prev_rd = prev.get("rd")
        if rd is not None and prev_rd:
            rd_yoy = (rd - prev_rd) / prev_rd * 100
        capex = slot.get("capex")
        out.append(
            TrendYear(
                year=year,
                revenue=float(slot["revenue"]),
                rd=rd,
                rd_yoy=rd_yoy,
                # 接口正负号不一致，页面只讲「花了多少」，所以一律取正
                capex=abs(capex) if capex is not None else None,
                ocf=slot.get("ocf"),
                currency=str(slot.get("currency") or "CNY"),
            )
        )
    return tuple(out)


def _rd_people(rows: list[dict[str, Any]]) -> RDPeople | None:
    """研发人员占比。只有 A 股同时给研发人数和员工总数，美港股不披露，所以只在这里算。"""
    best: tuple[str, RDPeople] | None = None
    for row in rows:
        date = _report_date(row)
        if not date.endswith("12-31"):
            continue
        people = _num(row.get("RDPERSONNEL"))
        total = _num(row.get("STAFF_NUM"))
        if not people or not total or people > total:
            continue
        if best is not None and date <= best[0]:
            continue
        best = (
            date,
            RDPeople(
                people=int(people),
                total=int(total),
                ratio=round(people / total * 100, 1),
                label=str(row.get("REPORT_DATE_NAME") or date),
            ),
        )
    return best[1] if best else None


# ── 把字段翻译成人话 ────────────────────────────────────────────
def money(value: float | None, currency: str = "CNY") -> str:
    if value is None:
        return "—"
    sign = CURRENCY_SIGN.get(currency, "")
    # 负号写在货币符号外面：-¥2.3 亿 比 ¥-2.3 亿 更像财务口径的写法
    mark = "-" if value < 0 else ""
    magnitude = abs(value)
    if magnitude >= 1e8:
        return f"{mark}{sign}{magnitude / 1e8:,.1f} 亿"
    return f"{mark}{sign}{magnitude / 1e4:,.0f} 万"


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"


def _year_ago(periods: tuple[FinancePeriod, ...], latest: FinancePeriod) -> FinancePeriod | None:
    target = f"{int(latest.report_date[:4]) - 1}{latest.report_date[4:]}"
    return next((p for p in periods if p.report_date == target), None)


def _claim(period: FinancePeriod, security: Security) -> str:
    bits = [f"{period.label} 营收 {money(period.revenue, period.currency)}"]
    if period.revenue_yoy is not None:
        bits.append(f"同比 {period.revenue_yoy:+.1f}%")
    if period.gross_margin is not None:
        bits.append(f"毛利率 {_pct(period.gross_margin)}")
    if period.net_profit is not None:
        bits.append(f"归母净利 {money(period.net_profit, period.currency)}")
    return f"{security.name} " + "，".join(bits)


def _quote(period: FinancePeriod) -> str:
    """引文存接口原始字段，不存我们加工后的话。

    读者点开来源看到的是 `OPERATE_INCOME=33954604000` 这种可复核的东西，
    而不是一句「营收 339.5 亿元」—— 后者没法验证，前者能。
    """
    rows = [
        ("REPORT_DATE", period.report_date),
        ("OPERATE_INCOME", period.revenue),
        ("OPERATE_INCOME_YOY", period.revenue_yoy),
        ("GROSS_PROFIT_RATIO", period.gross_margin),
        ("NET_PROFIT_RATIO", period.net_margin),
        ("NET_PROFIT", period.net_profit),
        ("DEBT_ASSET_RATIO", period.debt_ratio),
    ]
    parts: list[str] = []
    for key, value in rows:
        if value is None:
            continue
        parts.append(f"{key}={value}" if isinstance(value, str) else f"{key}={value:.4g}")
    return f"{period.label}｜" + "｜".join(parts) + f"｜CURRENCY={period.currency}"


def readings(periods: tuple[FinancePeriod, ...]) -> tuple[str, ...]:
    """三句话读数。只做算术，不做解释 —— 解释留给建议那节。"""
    if not periods:
        return ()
    latest = periods[0]
    out: list[str] = []

    if latest.revenue_yoy is not None:
        pace = (
            "高速扩张"
            if latest.revenue_yoy >= 30
            else "稳步增长"
            if latest.revenue_yoy >= 10
            else "增速放缓"
            if latest.revenue_yoy >= 0
            else "同比收缩"
        )
        out.append(
            f"{latest.label} 营收 {money(latest.revenue, latest.currency)}，"
            f"同比 {latest.revenue_yoy:+.1f}%，{pace}。"
        )

    if latest.gross_margin is not None:
        line = f"毛利率 {_pct(latest.gross_margin)}"
        prev = _year_ago(periods, latest)
        if prev is not None and prev.gross_margin is not None:
            delta = latest.gross_margin - prev.gross_margin
            line += f"，较去年同期 {'+' if delta >= 0 else ''}{delta:.1f} 个百分点"
        if latest.net_margin is not None:
            line += f"；净利率 {_pct(latest.net_margin)}"
            line += "，仍未盈利。" if latest.net_margin < 0 else "，已实现盈利。"
        else:
            line += "。"
        out.append(line)

    if latest.debt_ratio is not None:
        zone = "高杠杆区间" if latest.debt_ratio >= 80 else "可控区间"
        out.append(f"资产负债率 {_pct(latest.debt_ratio)}，处在{zone}。")

    return tuple(out)


def _rd_streak(trend: tuple[TrendYear, ...]) -> int:
    """研发费用连续朝同一个方向走了几年。数的是「变化次数」：
    两次下降就是连续下降两年，不是三年。
    """
    if trend[-1].rd_yoy is None:
        return 0
    positive = trend[-1].rd_yoy >= 0
    count = 0
    for i in range(len(trend) - 1, 0, -1):
        cur, before = trend[i], trend[i - 1]
        if cur.rd is None or before.rd is None:
            break
        if (cur.rd >= before.rd) != positive:
            break
        count += 1
    return count


def _fcf_negative_years(trend: tuple[TrendYear, ...]) -> int:
    """从最新一年往前数，自由现金流连续为负的年度个数（含负的那一年本身）。"""
    count = 0
    for point in reversed(trend):
        if point.fcf is None or point.fcf >= 0:
            break
        count += 1
    return count


def trend_readings(trend: tuple[TrendYear, ...]) -> tuple[str, ...]:
    """年度趋势的读数。同样只做算术：同比、连续年数、占营收比例。"""
    if len(trend) < 2:
        return ()
    latest, prev = trend[-1], trend[-2]
    out: list[str] = []

    if latest.rd is not None and latest.rd_yoy is not None:
        verb = "增长" if latest.rd_yoy >= 0 else "下降"
        years = _rd_streak(trend)
        tail = f"，连续 {years} 年{verb}" if years >= 2 else ""
        out.append(
            f"{latest.year} 年研发费用 {money(latest.rd, latest.currency)}，"
            f"同比 {latest.rd_yoy:+.1f}%{tail}。"
        )

    fcf, prev_fcf = latest.fcf, prev.fcf
    if fcf is not None and latest.ocf is not None and latest.capex is not None:
        line = (
            f"{latest.year} 年自由现金流 {money(fcf, latest.currency)}"
            f"（经营现金流 {money(latest.ocf, latest.currency)}"
            f" − 资本开支 {money(latest.capex, latest.currency)}）"
        )
        if fcf < 0:
            if prev_fcf is not None and prev_fcf >= 0:
                line += "，由正转负"
            else:
                years = _fcf_negative_years(trend)
                line += f"，连续 {years} 年为负" if years >= 2 else "，当年为负"
        elif prev_fcf is not None and prev_fcf < 0:
            line += "，当年由负转正"
        elif prev_fcf is not None:
            line += "，当年由正转负"
        else:
            line += "，当年为正"
        if prev_fcf is not None and prev_fcf < 0 and fcf < 0:
            change = abs(prev_fcf) - abs(fcf)
            head = "收窄" if change > 0 else "扩大"
            line += f"，缺口较 {prev.year} 年{head} {money(abs(change), latest.currency)}。"
        else:
            line += "。"
        out.append(line)

    if latest.capex is not None and latest.revenue:
        share = latest.capex / latest.revenue * 100
        line = f"资本开支相当于营收的 {_pct(share)}"
        if prev.capex is not None and prev.revenue:
            prev_share = prev.capex / prev.revenue * 100
            delta = share - prev_share
            head = "上升" if delta >= 0 else "下降"
            line += f"，较 {prev.year} 年{head} {abs(delta):.1f} 个百分点"
        out.append(line + "。")

    return tuple(out)


def shift_sentence(trend: tuple[TrendYear, ...], rd_label: str = "研发投入") -> str:
    """一句话说清「钱挪到哪了」：研发、资本开支、营收三组数放在同一区间里比。

    起点取研发费用的峰值年，不取第一年 —— 第一年往往还在补贴式投入，
    看不出转向；峰值年才是「从哪年开始收手」的刻度。三组数共用一个区间，
    读者才能横着看：研发收了、capex 也收了，营收是跟着掉还是照样涨。

    rd_label 跟着口径走：A 股是「研发投入（含资本化）」，美港股只能拿到利润表里的
    「研发费用（当期费用化）」。两个数不是一回事，标签写错，后面所有判断都建在错口径上。
    """
    if len(trend) < 2:
        return ""
    latest = trend[-1]
    peak = max(
        (point for point in trend if point.rd is not None),
        key=lambda point: point.rd or 0.0,
        default=None,
    )
    start = peak if peak is not None and peak.year != latest.year else trend[0]
    if start.year == latest.year:
        return ""

    def step(before: float | None, after: float | None) -> str:
        if not before or after is None:
            return ""
        change = (after / before - 1) * 100
        # 不到半个百分点就当没动：写「+0%」除了占地方没有信息量
        return "" if abs(change) < 0.5 else f"{change:+.0f}%"

    moves = [
        f"{label} {money(before, latest.currency)} → {money(after, latest.currency)}"
        f"（{step(before, after)}）"
        for label, before, after in (
            (rd_label, start.rd, latest.rd),
            ("资本开支", start.capex, latest.capex),
        )
        if before and after is not None and step(before, after)
    ]
    # 营收没有增减的判断意义，但它是「上面两项在收、规模还在长」的参照系，
    # 缺了它，读者会以为公司在缩表。
    revenue = step(start.revenue, latest.revenue)
    if revenue:
        moves.append(
            f"同期营收 {money(start.revenue, latest.currency)} → "
            f"{money(latest.revenue, latest.currency)}（{revenue}）"
        )
    if not moves:
        return ""
    return f"{start.year} → {latest.year} 年：" + "，".join(moves) + "。"
