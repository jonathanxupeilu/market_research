"""财务层：数字必须和接口给的一模一样。

这一层的风险不是编造，而是「顺手加工」——把 33954604000 写成 340 亿、
把同比 -0.1% 抹成 0、把缺的字段补成 0。测试盯的就是这些。
"""

from __future__ import annotations

from typing import Any

from market_research.research.cache import FinanceCache
from market_research.research.finance import (
    FinanceError,
    fetch_finance,
    money,
    readings,
    resolve_security,
    shift_sentence,
)
from market_research.research.models import FinancePeriod, Security, TrendYear


class FakeFetcher:
    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes

    def get(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        key = params.get("input") or params.get("reportName") or ""
        for name, payload in self.routes.items():
            if name in key:
                if isinstance(payload, Exception):
                    raise payload
                return payload
        raise FinanceError(f"没有这条路由：{key}")


SUGGEST = {
    "QuotationCodeTable": {
        "Data": [
            {
                "Code": "NIO",
                "Name": "蔚来",
                "Classify": "UsStock",
                "MktNum": "106",
            },
            {"Code": "09866", "Name": "蔚来-SW", "Classify": "HK", "MktNum": "116"},
        ]
    }
}


def us_rows() -> dict[str, Any]:
    return {
        "result": {
            "data": [
                {
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "DATE_TYPE": "单季报",
                    "REPORT_TYPE": "2026/Q3",
                    "CURRENCY": "人民币",
                    "CURRENCY_ABBR": "CNY",
                    "OPERATE_INCOME": 33954604000,
                    "OPERATE_INCOME_YOY": 55.7988379763,
                    "GROSS_PROFIT_RATIO": 17.2419092268,
                    "NET_PROFIT_RATIO": -0.0966702483,
                    "PARENT_HOLDER_NETPROFIT": -228677000,
                    "ROE_AVG": -5.3050286499,
                    "DEBT_ASSET_RATIO": 89.0888110766,
                },
                {
                    "REPORT_DATE": "2026-06-30 00:00:00",
                    "DATE_TYPE": "单季报",
                    "REPORT_TYPE": "2026/Q2",
                    "CURRENCY": "人民币",
                    "CURRENCY_ABBR": "CNY",
                    "OPERATE_INCOME": 26000000000,
                    "OPERATE_INCOME_YOY": 41.3,
                    "GROSS_PROFIT_RATIO": 15.1,
                    "NET_PROFIT_RATIO": -2.4,
                    "PARENT_HOLDER_NETPROFIT": -600000000,
                    "DEBT_ASSET_RATIO": 88.1,
                },
                {
                    # 累计口径混进来，趋势图必须只用单季，否则柱子和柱子不可比
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "DATE_TYPE": "累计季报",
                    "REPORT_TYPE": "2026/Q9",
                    "CURRENCY": "人民币",
                    "CURRENCY_ABBR": "CNY",
                    "OPERATE_INCOME": 91624120000,
                },
            ]
        }
    }


def test_resolves_us_listing_with_market_suffix() -> None:
    security = resolve_security("蔚来 NIO", FakeFetcher({"蔚来": SUGGEST}))

    assert security is not None
    assert security.secucode == "NIO.N"
    assert security.market == "美股"


def test_unknown_company_returns_none() -> None:
    empty = {"QuotationCodeTable": {"Data": []}}
    assert resolve_security("不存在公司", FakeFetcher({"不存在公司": empty})) is None


def test_only_single_quarter_rows_are_used() -> None:
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(security, FakeFetcher({"GMAININDICATOR": us_rows()}))

    assert [p.label for p in layer.periods] == ["2026Q3", "2026Q2"]
    assert layer.periods[0].revenue == 33954604000
    # 接口写「人民币」，展示要用代码，否则金额前面的符号会丢
    assert layer.periods[0].currency == "CNY"


def test_source_quote_keeps_raw_fields() -> None:
    """来源里存的是接口原始字段，不是我们加工过的「339.5 亿」。"""
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(security, FakeFetcher({"GMAININDICATOR": us_rows()}))

    assert layer.source is not None
    assert "OPERATE_INCOME=3.395e+10" in layer.source.quote
    assert "339.5 亿" in layer.source.claim
    assert layer.source.url.startswith("https://emweb.securities.eastmoney.com/")


def test_missing_result_is_reported_not_faked() -> None:
    security = Security(code="XXXX", name="无", market="港股", secucode="XXXX.HK")
    layer = fetch_finance(security, FakeFetcher({"HKF10": {"result": None, "message": "无数据"}}))

    assert not layer.ok
    assert "无数据" in layer.note


def test_interface_error_degrades_to_empty_layer() -> None:
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(security, FakeFetcher({"GMAININDICATOR": FinanceError("超时")}))

    assert not layer.ok
    assert "超时" in layer.note


def test_network_failure_becomes_empty_layer() -> None:
    """断网时财务层返回空，不能让整份报告崩掉。"""

    from market_research.research.finance import HttpxFetcher

    fetcher = HttpxFetcher()
    try:
        fetcher.get("https://127.0.0.1:9/none", {})
    except FinanceError as err:
        assert "网络不可用" in str(err)
    except Exception as err:  # noqa: BLE001
        raise AssertionError(f"应该是 FinanceError，实际是 {type(err).__name__}") from err
    else:
        raise AssertionError("本地关闭端口不该连得上")


def test_money_uses_yi_yuan() -> None:
    assert money(33954604000) == "¥339.5 亿"
    assert money(-228677000) == "-¥2.3 亿", "负号在货币符号外，跟财务报表一致"
    assert money(None) == "—"


def test_readings_state_gap_to_last_year() -> None:
    periods = (
        FinancePeriod(
            label="2026Q3",
            report_date="2026-09-30",
            revenue=33954604000,
            revenue_yoy=55.8,
            gross_margin=17.2,
            net_margin=-0.1,
            net_profit=-228677000,
            debt_ratio=89.1,
        ),
        FinancePeriod(label="2025Q3", report_date="2025-09-30", revenue=1.0, gross_margin=13.0),
    )

    lines = readings(periods)

    assert any("+55.8%" in line for line in lines)
    assert any("+4.2 个百分点" in line for line in lines), "毛利率要和去年同期同季度比"
    assert any("高杠杆" in line for line in lines)


def test_a_share_yoy_is_ratio_not_percent() -> None:
    """A 股这套接口的同比是小数，不乘 100 会写成年增 0.7%。"""
    rows = {
        "result": {
            "data": [
                {
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "REPORT_DATE_NAME": "2026三季报",
                    "CURRENCY": "人民币",
                    "CURRENCY_ABBR": "CNY",
                    "TOTALOPERATEREVE": 566303672000,
                    "TOTALOPERATEREVETZ": 0.0067,
                    "XSMLL": 18.5,
                    "XSJLL": 3.98,
                    "PARENTNETPROFIT": 22344978000,
                    "ZCFZL": 70.6,
                }
            ]
        }
    }
    security = Security(code="002594", name="比亚迪", market="A股", secucode="002594.SZ")
    layer = fetch_finance(security, FakeFetcher({"MAINFINADATA": rows}))

    assert layer.periods[0].revenue_yoy is not None
    assert abs(layer.periods[0].revenue_yoy - 0.67) < 0.001


def test_finance_cache_round_trip(tmp_path) -> None:
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(security, FakeFetcher({"GMAININDICATOR": us_rows()}))
    cache = FinanceCache(root=tmp_path / "finance")
    cache.save("蔚来 NIO", layer)

    loaded = cache.load("蔚来 NIO")

    assert loaded is not None
    assert loaded.security.secucode == "NIO.N"
    assert loaded.periods[0].revenue == 33954604000
    assert loaded.source is not None


def test_expired_cache_is_ignored(tmp_path) -> None:
    from datetime import date

    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(security, FakeFetcher({"GMAININDICATOR": us_rows()}))
    cache = FinanceCache(root=tmp_path / "finance")
    cache.save("蔚来 NIO", layer, today=date(2026, 1, 1))

    assert cache.load("蔚来 NIO", today=date(2026, 3, 1)) is None


# ── 收入构成与研发投入 ──────────────────────────────────────────
def us_income() -> dict[str, Any]:
    """美股利润长表：同一报告日有单季和累计两套数，这里两套都给，逼代码自己选。"""
    rows = [
        ("单季报", "2026年 第三季报", "004001999", "营业收入", 33954604000),
        ("单季报", "2026年 第三季报", "004001001", "主营收入", 30802275000),
        ("单季报", "2026年 第三季报", "004001002", "其他业务收入", 3152329000),
        ("单季报", "2026年 第三季报", "004007001", "研发费用", 2343488000),
        ("累计季报", "2026年 三季报", "004001999", "营业收入", 91624120000),
        ("累计季报", "2026年 三季报", "004001001", "主营收入", 82644212000),
        ("累计季报", "2026年 三季报", "004001002", "其他业务收入", 8979908000),
        ("累计季报", "2026年 三季报", "004007001", "研发费用", 6373430000),
    ]
    return {
        "result": {
            "data": [
                {
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "REPORT_TYPE": kind,
                    "REPORT_TYPE_DETAILS": detail,
                    "STD_ITEM_CODE": code,
                    "ITEM_NAME": name,
                    "AMOUNT": amount,
                }
                for kind, detail, code, name, amount in rows
            ]
        }
    }


def test_us_segments_pick_the_group_matching_reported_revenue() -> None:
    """单季营收 339.5 亿，就不能拿累计口径的 916 亿去算占比。"""
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(
        security, FakeFetcher({"GMAININDICATOR": us_rows(), "USF10_FN_INCOME": us_income()})
    )

    assert [s.name for s in layer.segments] == ["主营收入", "其他业务收入"]
    assert [s.share for s in layer.segments] == [90.7, 9.3]
    assert layer.segment_basis == "2026Q3", "口径标签要和上面的营收卡一致"


def test_us_rd_is_expensed_amount_not_total_investment() -> None:
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(
        security, FakeFetcher({"GMAININDICATOR": us_rows(), "USF10_FN_INCOME": us_income()})
    )

    assert layer.rd is not None
    assert layer.rd.amount == 2343488000
    assert layer.rd.revenue_share == 6.9
    assert layer.rd.is_total is False, "利润表只有费用化研发，不能标成研发投入"
    assert layer.rd.label == "2026Q3"


def test_segments_failure_keeps_the_main_finance_block() -> None:
    """收入构成是加餐，它挂了不能让整块财务跟着不见。"""
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(
        security,
        FakeFetcher({"GMAININDICATOR": us_rows(), "USF10_FN_INCOME": FinanceError("封了")}),
    )

    assert layer.ok
    assert layer.segments == ()
    assert layer.rd is None
    assert layer.periods[0].revenue == 33954604000


def a_share_mainop() -> dict[str, Any]:
    base = {
        "REPORT_DATE": "2026-06-30 00:00:00",
        "REPORT_NAME": "2026中报",
    }

    def row(kind: str, name: str, revenue: float, share: float, margin: float) -> dict[str, Any]:
        return {
            **base,
            "MAINOP_TYPE": kind,
            "ITEM_NAME": name,
            "MAIN_BUSINESS_INCOME": revenue,
            "MBI_RATIO": share,
            "GROSS_RPOFIT_RATIO": margin,
        }

    return {
        "result": {
            "data": [
                row("1", "交通运输设备及电气制造业", 275341358000, 0.798518, 0.223279),
                row("2", "汽车、汽车相关产品及其他产品", 275341358000, 0.798518, 0.223279),
                row("2", "电子及其他产品", 69404994000, 0.201282, 0.050386),
                # 占比 0.02% 的碎块：列出来只会让人以为漏了什么
                row("2", "其他", 69069000, 0.0002, 0.194559),
            ]
        }
    }


def a_share_main_rows() -> dict[str, Any]:
    return {
        "result": {
            "data": [
                {
                    "REPORT_DATE": "2026-09-30 00:00:00",
                    "REPORT_DATE_NAME": "2026三季报",
                    "CURRENCY_ABBR": "CNY",
                    "TOTALOPERATEREVE": 566303672000,
                    "TOTALOPERATEREVETZ": 0.0067,
                    # 三季报不披露研发投入
                    "RDEXPEND": None,
                    "XSMLL": 18.5,
                },
                {
                    "REPORT_DATE": "2025-12-31 00:00:00",
                    "REPORT_DATE_NAME": "2025年报",
                    "CURRENCY_ABBR": "CNY",
                    "TOTALOPERATEREVE": 803964958000,
                    "RDEXPEND": 63441379000,
                    "RDPERSONNEL": 127665,
                    "XSMLL": 19.4,
                },
            ]
        }
    }


def test_a_share_segments_use_product_breakdown_and_skip_dust() -> None:
    security = Security(code="002594", name="比亚迪", market="A股", secucode="002594.SZ")
    layer = fetch_finance(
        security, FakeFetcher({"MAINFINADATA": a_share_main_rows(), "MAINOP": a_share_mainop()})
    )

    assert [s.name for s in layer.segments] == ["汽车、汽车相关产品及其他产品", "电子及其他产品"]
    assert layer.segments[0].share == 79.9
    assert layer.segments[0].gross_margin == 22.3
    assert layer.segment_basis == "按产品 · 2026中报"


def test_rd_keeps_the_period_it_was_actually_disclosed_in() -> None:
    """三季报没有研发投入，就得标 2025 年报 —— 不能挪到最新一期上。"""
    security = Security(code="002594", name="比亚迪", market="A股", secucode="002594.SZ")
    layer = fetch_finance(
        security, FakeFetcher({"MAINFINADATA": a_share_main_rows(), "MAINOP": a_share_mainop()})
    )

    assert layer.periods[0].label == "2026三季报"
    assert layer.rd is not None
    assert layer.rd.label == "2025年报"
    assert layer.rd.amount == 63441379000
    assert layer.rd.people == 127665
    assert layer.rd.is_total is True


def test_finance_cache_keeps_segments_and_rd(tmp_path) -> None:
    security = Security(code="002594", name="比亚迪", market="A股", secucode="002594.SZ")
    layer = fetch_finance(
        security, FakeFetcher({"MAINFINADATA": a_share_main_rows(), "MAINOP": a_share_mainop()})
    )
    cache = FinanceCache(root=tmp_path / "finance")
    cache.save("比亚迪", layer)

    loaded = cache.load("比亚迪")

    assert loaded is not None
    assert [s.share for s in loaded.segments] == [79.9, 20.1]
    assert loaded.segment_basis == "按产品 · 2026中报"
    assert loaded.rd is not None and loaded.rd.people == 127665


# ── 历年趋势：研发费用、资本开支、自由现金流 ──────────────────────
def us_annual_income() -> dict[str, Any]:
    rows = [
        # 年报
        ("2025-12-31", "2025/FY", "004001999", "营业收入", 87487510000),
        ("2025-12-31", "2025/FY", "004007001", "研发费用", 10604993000),
        ("2024-12-31", "2024/FY", "004001999", "营业收入", 65731559000),
        ("2024-12-31", "2024/FY", "004007001", "研发费用", 13_037_304_000),
        # 同一天的第四季度单季：混进来会把年报读成季报
        ("2025-12-31", "2025/Q4", "004001999", "营业收入", 34650241000),
        ("2025-12-31", "2025/Q4", "004007001", "研发费用", 2025954000),
    ]
    return {
        "result": {
            "data": [
                {
                    "REPORT_DATE": date,
                    "REPORT": report,
                    "STD_ITEM_CODE": code,
                    "ITEM_NAME": name,
                    "AMOUNT": amount,
                }
                for date, report, code, name, amount in rows
            ]
        }
    }


def us_cashflow() -> dict[str, Any]:
    rows = [
        ("2025-12-31", "2025/FY", "003999", "经营活动产生的现金流量净额", 2992612000),
        # 美股这一行给负数
        ("2025-12-31", "2025/FY", "005002", "购买固定资产", -6065226000),
        ("2024-12-31", "2024/FY", "003999", "经营活动产生的现金流量净额", -7849168000),
        ("2024-12-31", "2024/FY", "005002", "购买固定资产", -9142293000),
        ("2025-12-31", "2025/Q4", "003999", "经营活动产生的现金流量净额", 111),
    ]
    return {
        "result": {
            "data": [
                {
                    "REPORT_DATE": date,
                    "REPORT": report,
                    "STD_ITEM_CODE": code,
                    "ITEM_NAME": name,
                    "AMOUNT": amount,
                }
                for date, report, code, name, amount in rows
            ]
        }
    }


def _us_layer() -> Any:
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    return fetch_finance(
        security,
        FakeFetcher(
            {
                "GMAININDICATOR": us_rows(),
                "USF10_FN_INCOME": us_annual_income(),
                "USSK_FN_CASHFLOW": us_cashflow(),
            }
        ),
    )


def test_trend_keeps_only_fiscal_years() -> None:
    """2025-12-31 那天既有年报也有第四季度单季，混了就把 346 亿当年营收。"""
    layer = _us_layer()

    assert [t.year for t in layer.trend] == ["2024", "2025"]
    assert layer.trend[-1].revenue == 87487510000
    assert layer.trend[-1].rd == 10604993000


def test_capex_is_positive_and_fcf_is_subtraction() -> None:
    layer = _us_layer()

    latest = layer.trend[-1]
    assert latest.capex == 6065226000, "美股接口给负数，页面上要讲「花了多少」"
    assert latest.ocf == 2992612000
    assert latest.fcf == 2992612000 - 6065226000


def test_rd_yoy_uses_the_year_before() -> None:
    layer = _us_layer()

    assert layer.trend[-1].rd_yoy is not None
    assert round(layer.trend[-1].rd_yoy, 1) == -18.7


def test_trend_readings_say_which_way_cash_went() -> None:
    layer = _us_layer()
    text = "".join(layer.readings)

    assert "同比 -18.7%" in text
    assert "连续 2 年为负" in text
    assert "自由现金流" in text
    assert "收窄" in text, "缺口从 169.9 亿缩到 30.7 亿，要说收窄而不是扩大"


def test_shift_starts_from_the_rd_peak_not_the_first_year() -> None:
    """起点取研发峰值年：第一年往往还在补贴式投入，看不出「从哪年开始收手」。"""
    trend = (
        TrendYear(year="2023", revenue=100e9, rd=10e9, capex=10e9, ocf=1e9),
        TrendYear(year="2024", revenue=120e9, rd=9e9, capex=8e9, ocf=-2e9),
        TrendYear(year="2025", revenue=150e9, rd=8e9, capex=6e9, ocf=3e9),
    )
    text = shift_sentence(trend)

    assert text.startswith("2023 → 2025 年："), "区间要写出来，否则「降了」没有参照"
    assert "研发投入 ¥100.0 亿 → ¥80.0 亿（-20%）" in text
    assert "资本开支 ¥100.0 亿 → ¥60.0 亿（-40%）" in text
    assert "同期营收 ¥1,000.0 亿 → ¥1,500.0 亿（+50%）" in text, (
        "营收是判断「在收手还是在缩表」的参照系"
    )


def test_shift_calls_the_number_by_the_right_name() -> None:
    """A 股拿到的是研发投入（含资本化），美港股只有利润表的研发费用。

    两个数差着资本化那一段，标签写错，后面推的战略全是错的。
    """
    trend = (
        TrendYear(year="2023", revenue=100e9, rd=10e9, capex=10e9),
        TrendYear(year="2025", revenue=150e9, rd=8e9, capex=6e9),
    )

    assert "研发投入" in shift_sentence(trend)
    assert "研发费用" in shift_sentence(trend, "研发费用")
    assert "研发投入" not in shift_sentence(trend, "研发费用")


def test_shift_stays_silent_when_rd_is_missing_or_flat() -> None:
    """没有研发数就没有「挪向哪」的结论，只剩一行营收差额没意义。"""
    assert shift_sentence(()) == ""
    assert shift_sentence((TrendYear(year="2025", revenue=1000.0),)) == ""

    flat = (
        TrendYear(year="2024", revenue=100e9, rd=9e9, capex=8e9),
        TrendYear(year="2025", revenue=100e9, rd=9e9, capex=8e9),
    )
    assert shift_sentence(flat) == "", "数字全都没动就不该硬凑一句"


def test_trend_survives_a_broken_cashflow_interface() -> None:
    """现金流挂了，季度那张卡还得在 —— 加餐不能把主菜端走。"""
    security = Security(code="NIO", name="蔚来", market="美股", secucode="NIO.N")
    layer = fetch_finance(
        security,
        FakeFetcher(
            {
                "GMAININDICATOR": us_rows(),
                "USF10_FN_INCOME": us_annual_income(),
                "USSK_FN_CASHFLOW": FinanceError("封了"),
            }
        ),
    )

    assert layer.ok
    assert layer.trend == ()
    assert layer.periods[0].revenue == 33954604000


def a_share_annual_rows() -> dict[str, Any]:
    def row(date: str, name: str, revenue: float, rd: float, people: int, staff: int) -> dict:
        return {
            "REPORT_DATE": date,
            "REPORT_DATE_NAME": name,
            "CURRENCY_ABBR": "CNY",
            "TOTALOPERATEREVE": revenue,
            "RDEXPEND": rd,
            "RDPERSONNEL": people,
            "STAFF_NUM": staff,
            "XSMLL": 19.0,
        }

    return {
        "result": {
            "data": [
                row("2026-09-30 00:00:00", "2026三季报", 566303672000, None, None, None),
                row("2025-12-31 00:00:00", "2025年报", 803964958000, 63441379000, 127665, 869622),
                row("2024-12-31 00:00:00", "2024年报", 777102455000, 54160964000, 121598, 968872),
            ]
        }
    }


def a_share_cashflow() -> dict[str, Any]:
    return {
        "result": {
            "data": [
                {
                    "REPORT_DATE": "2025-12-31 00:00:00",
                    "NETCASH_OPERATE": 59_135_544_000,
                    "CONSTRUCT_LONG_ASSET": 156_807_853_000,
                },
                {
                    "REPORT_DATE": "2024-12-31 00:00:00",
                    "NETCASH_OPERATE": 133_450_000_000,
                    "CONSTRUCT_LONG_ASSET": 97360000000,
                },
            ]
        }
    }


def test_a_share_trend_and_rd_people_ratio() -> None:
    security = Security(code="002594", name="比亚迪", market="A股", secucode="002594.SZ")
    layer = fetch_finance(
        security,
        FakeFetcher(
            {
                "MAINFINADATA": a_share_annual_rows(),
                "GCASHFLOW": a_share_cashflow(),
                "MAINOP": a_share_mainop(),
            }
        ),
    )

    assert [t.year for t in layer.trend] == ["2024", "2025"]
    assert layer.trend[-1].fcf == 59_135_544_000 - 156_807_853_000
    assert layer.rd_people is not None
    assert layer.rd_people.people == 127665
    assert layer.rd_people.total == 869622
    assert layer.rd_people.ratio == 14.7


def test_finance_cache_keeps_the_trend(tmp_path) -> None:
    """缓存漏字段的后果是「代码明明改了，页面没变」—— 上一次就这么栽过。"""
    security = Security(code="002594", name="比亚迪", market="A股", secucode="002594.SZ")
    layer = fetch_finance(
        security,
        FakeFetcher(
            {
                "MAINFINADATA": a_share_annual_rows(),
                "GCASHFLOW": a_share_cashflow(),
                "MAINOP": a_share_mainop(),
            }
        ),
    )
    cache = FinanceCache(root=tmp_path / "finance")
    cache.save("比亚迪", layer)

    loaded = cache.load("比亚迪")

    assert loaded is not None
    assert [t.year for t in loaded.trend] == ["2024", "2025"]
    assert loaded.trend[-1].capex == 156_807_853_000
    assert loaded.rd_people is not None and loaded.rd_people.ratio == 14.7
