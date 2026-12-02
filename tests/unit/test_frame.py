"""财务落点的固定范式。

这块不给人工填，所以它的可靠性和「产品判断」不是一回事：
每个字都得能追到本页上的数字或 JD 原句，句式固定、格数固定，
换一家公司只是把数换掉。下面几条测试守的就是这件事 ——
尤其是「数变了句子要变」，否则它就退化成一段放之四海皆准的空话。
"""

from __future__ import annotations

from market_research.render.adapt import finance_read
from market_research.research.models import FinanceLayer, RDSpend, Security, TrendYear

JD = (
    "负责营销 Agent 端侧智能体产品的整体定义与规划",
    "设计对话到结果交付的完整体验",
    "研究用户真实需求，定义高价值任务场景",
    "设计端侧 AI 交互框架与体验规范",
    "设计入口、任务流、主动服务、权限授权与隐私提示",
    "协同算法、客户端、服务端、数据与设计团队落地",
    "设计降级、澄清和失败反馈机制",
    "建立产品数据与质量评估体系",
)

# 蔚来 2023 / 2025 的实际量级：研发与资本开支同时收，营收反而涨。
CUTTING = (
    TrendYear(year="2023", revenue=55_620_000_000, rd=13_430_000_000, capex=14_340_000_000),
    TrendYear(year="2025", revenue=87_490_000_000, rd=10_600_000_000, capex=6_070_000_000),
)


def layer(*years: TrendYear, is_total: bool = False, name: str = "蔚来") -> FinanceLayer:
    market = "A股" if is_total else "美股"
    security = Security(code="NIO", name=name, market=market, secucode="NIO.N")
    return FinanceLayer(
        security=security,
        periods=(),
        rd=RDSpend(
            amount=10_600_000_000,
            revenue_share=12.1,
            label="研发投入" if is_total else "研发费用",
            is_total=is_total,
        ),
        trend=years,
    )


def test_three_cells_from_numbers_and_jd() -> None:
    read = finance_read(layer(*CUTTING), JD)

    assert read is not None
    assert [c.label for c in read.cards] == ["战略", "团队", "我"]
    assert "研发费用 -21%" in read.claim
    assert "资本开支 -58%" in read.claim
    assert "营收却 +57%" in read.claim
    assert "2.0 倍" in read.cards[1].text, "研发盘子少 21%、营收多 57%，每元投入的产出该是 2 倍"
    assert "8 条" in read.cards[2].text


def test_every_cell_carries_what_it_rests_on() -> None:
    read = finance_read(layer(*CUTTING), JD)

    assert read is not None
    assert read.cards[0].basis.startswith("研发费用 -21% · 资本开支 -58% · 营收 +57%")
    assert "2023→2025" in read.cards[0].basis, "区间不写清，读者没法复算"
    assert "JD 职责原文 8 条" in read.cards[2].basis
    assert all(c.basis for c in read.cards), "没有依据的格子就是瞎猜，不许出现"


def test_numbers_change_the_sentence() -> None:
    """同一套句式，数变了话就得跟着变 —— 否则它就是一段空话。"""
    growth = layer(
        TrendYear(year="2024", revenue=10_000_000_000, rd=1_000_000_000, capex=800_000_000),
        TrendYear(year="2025", revenue=14_000_000_000, rd=1_400_000_000, capex=2_000_000_000),
    )
    read = finance_read(growth, JD)

    assert read is not None
    assert "还在加" in read.cards[0].text, "资本开支在涨，不能说成「两手同时收」"
    assert "两手同时收" not in read.cards[0].text
    # 资本开支在涨优先说「还在铺产能」——它比「投入和规模同向」更是这个阶段的特征
    assert "还在铺产能" in read.claim


def test_window_starts_at_the_rd_peak() -> None:
    """起点取研发峰值年，和上面那句「钱挪到哪了」用同一个刻度。

    各取各的区间，同一页会出现「资本开支 -58%」和「资本开支 +49%」两句相反的话，
    读者只会认为整页都在编。
    """
    longer = layer(
        TrendYear(year="2021", revenue=36_000_000_000, rd=4_600_000_000, capex=6_000_000_000),
        *CUTTING,
    )
    read = finance_read(longer, JD)

    assert read is not None
    assert "2023→2025" in read.cards[0].basis, "2021 还在补贴式投入，不能当起点"
    assert "-21%" in read.claim
    assert "+131%" not in read.claim


def test_without_jd_the_chain_stops_at_the_team() -> None:
    """没有 JD 就没有「我」那一格 —— 这一格靠职责原文，不靠想象。"""
    read = finance_read(layer(*CUTTING))

    assert read is not None
    assert [c.label for c in read.cards] == ["战略", "团队"]
    assert "没有 JD 输入" in read.note


def test_a_share_label_says_investment_not_expense() -> None:
    """A 股是研发投入（含资本化），美港股只有费用化那一块，标签不能混。"""
    read = finance_read(layer(*CUTTING, is_total=True, name="比亚迪"), JD)

    assert read is not None
    assert "研发投入 -21%" in read.claim


def test_one_year_is_not_a_trend() -> None:
    only = layer(TrendYear(year="2025", revenue=87_490_000_000, rd=10_600_000_000))
    assert finance_read(only) is None
    assert finance_read(None) is None
