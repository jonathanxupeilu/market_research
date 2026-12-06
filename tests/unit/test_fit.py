"""行业名填错的两道闸。

这条 bug 的形态值得记住：每一层单独看都合格，合起来是一份自相矛盾的报告。
公司层老老实实写「二手 3C 回收」，行业层老老实实写「医药 O2O」，
两边的事实都能引到原文 —— 校验一条都不会报。
所以下面守的不是「有没有结论」，而是「两层讲的是不是同一门生意」。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from market_research.pipeline import Job, PipelineError, run
from market_research.research.fit import FitCache, FitVerdict, judge, mode_hint, mode_word
from market_research.research.models import Cell, CompanyLayer, IndustryLayer

AISHOUHOU = CompanyLayer(
    company="爱回收",
    industry="二手3C回收",
    cells=(
        Cell(
            name="业务构成",
            status="有结论",
            text="收入以 1P 自营产品销售为主，3P 平台服务收入体量较小；合规翻新是重要拉动力。",
        ),
    ),
)

DRUG_O2O = IndustryLayer(
    industry="O2O",
    cells=(
        Cell(
            name="行业趋势",
            status="有结论",
            text="医药O2O成为院外药品市场增长主线，直送店模式增速快于大盘。",
        ),
    ),
)

RECOMMERCE = IndustryLayer(
    industry="二手3C回收",
    cells=(
        Cell(
            name="行业趋势",
            status="有结论",
            text="二手3C回收渗透率仍低，合规翻新与 toC 零售是主要增长点。",
        ),
    ),
)


class FakeLlm:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append(user)
        return self.answer


# ---------- 第一道：交易方式不是行业 ----------


@pytest.mark.parametrize("word", ["O2O", "o2o", "SAAS", "  B2C ", "电商", "平台"])
def test_mode_word_catches_bare_transaction_words(word: str) -> None:
    assert mode_word(word), f"「{word}」是交易方式，不该被当成行业放行"


@pytest.mark.parametrize(
    "word", ["二手3C回收", "智能电动车", "二手电商", "医药O2O", "社区生鲜零售"]
)
def test_mode_word_leaves_real_industries_alone(word: str) -> None:
    """「二手电商」含「电商」两个字，但它是行业；只有整串相等才算命中。"""
    assert mode_word(word) is None


def test_mode_hint_tells_you_what_to_write_instead() -> None:
    hint = mode_hint("O2O")
    assert hint is not None
    assert "不是行业" in hint
    assert "二手 3C 回收" in hint, "只说错、不给改法，用户只能猜"


# ---------- 第二道：两层是不是同一门生意 ----------


def test_judge_rejects_a_mismatch_and_names_the_fix() -> None:
    llm = FakeLlm('{"same": false, "reason": "公司做回收，材料讲医药", "better": "二手3C回收"}')
    verdict = judge(AISHOUHOU, DRUG_O2O, llm)
    assert verdict.same is False
    assert verdict.better == "二手3C回收"
    assert "医药" in llm.calls[0], "判断前要把两层的结论都摆出来"
    assert "1P 自营" in llm.calls[0]


def test_judge_accepts_a_bigger_industry() -> None:
    llm = FakeLlm('{"same": true, "reason": "行业比公司大一圈", "better": ""}')
    assert judge(AISHOUHOU, RECOMMERCE, llm).same is True


def test_judge_stays_out_of_the_way_when_the_model_rambles() -> None:
    """判不出来就放行。误杀一份对的报告，比放过一份错的更伤使用者。"""
    verdict = judge(AISHOUHOU, DRUG_O2O, FakeLlm("我觉得这两份材料……嗯，说不好。"))
    assert verdict.same is True


def test_judge_stays_out_of_the_way_when_same_is_not_a_bool() -> None:
    assert judge(AISHOUHOU, DRUG_O2O, FakeLlm('{"same": "no"}')).same is True


def test_judge_wants_a_reason_before_it_blocks() -> None:
    """一个字的理由都没有的否定，只能算模型在瞎猜。"""
    assert judge(AISHOUHOU, DRUG_O2O, FakeLlm('{"same": false, "reason": ""}')).same is True


# ---------- 缓存 ----------


def test_verdict_cache_round_trip(tmp_path: Path) -> None:
    cache = FitCache(root=tmp_path)
    assert cache.load("爱回收", "O2O") is None
    cache.save("爱回收", "O2O", FitVerdict(same=False, reason="不同生意", better="二手3C回收"))
    again = cache.load("爱回收", "O2O")
    assert again is not None
    assert again.same is False
    assert again.better == "二手3C回收"


# ---------- 落点在管线入口 ----------


@dataclass
class _NoCall:
    """管线不该走到模型那一步 —— 走到就说明闸装晚了。"""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"行业名填成交易方式时就该停，不该调用 {name}")


def test_pipeline_stops_before_spending_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("market_research.pipeline.from_env", lambda **_: _NoCall())
    monkeypatch.setattr("market_research.pipeline.search_from_env", lambda **_: _NoCall())
    job = Job(industry="O2O", company="爱回收", role="AI产品经理", cache_root=tmp_path)
    with pytest.raises(PipelineError) as caught:
        run(job)
    assert caught.value.layer == "industry"
    assert "二手 3C 回收" in str(caught.value)
