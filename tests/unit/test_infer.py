"""行业名不再让人填。

手填错一次，整份报告讲的是别人的生意：爱回收填「O2O」，报告写医药 O2O。
这一格本来就能从公司名判断 —— 有检索、有公司名，判断行业是机器的活。
但「能判断」不等于「一定判对」，所以下面守两条：判不出来要交白卷，不许猜；
模型又写回交易方式时，这个结果不许用。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from market_research.pipeline import Job, PipelineError, run
from market_research.research.generate import UnverifiableLayerError
from market_research.research.infer import (
    GuessCache,
    IndustryGuess,
    judge_by_materials,
)
from market_research.research.models import Hit

HITS = (
    Hit(
        title="爱回收 Q1 营收 61.6 亿，净利润大增近 8 成",
        url="https://readhub.cn/topic/8tGNaviGGJs",
        content="万物新生（爱回收）一季度 1P 产品销售收入 57.3 亿元，3P 平台服务收入 4.3 亿元。",
        score=0.9,
    ),
    Hit(
        title="爱回收：三强格局下的贴身肉搏",
        url="https://xueqiu.com/1848684893/414008838",
        content="国内二手 3C 回收市场形成闲鱼、爱回收、转转三强格局。",
        score=0.8,
    ),
)


def _json(obj: dict[str, str]) -> str:
    return json.dumps(obj, ensure_ascii=False)


class FakeLlm:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.user = ""

    def complete(self, system: str, user: str) -> str:
        self.user = user
        return self.answer


def guess(answer: str) -> IndustryGuess:
    return judge_by_materials("爱回收", HITS, FakeLlm(answer))


def test_reads_the_industry_out_of_the_materials() -> None:
    got = guess(
        '{"industry": "二手3C回收", "reason": "1P 自营卖二手 3C", '
        '"url": "https://readhub.cn/topic/8tGNaviGGJs"}'
    )
    assert got.industry == "二手3C回收"
    assert got.confident is True, "引到了材料才算有依据"
    assert got.urls == ("https://readhub.cn/topic/8tGNaviGGJs",)


def test_prompt_carries_the_materials_themselves() -> None:
    llm = FakeLlm('{"industry": "二手3C回收", "reason": "1P 自营", "url": ""}')
    judge_by_materials("爱回收", HITS, llm)
    assert "1P 产品销售收入" in llm.user, "判断必须踩在材料上，不能让模型凭印象答"
    assert "O2O" in llm.user, "反面例子要写进要求里：交易方式不是行业"


def test_drops_the_tail_models_like_to_add() -> None:
    got = guess('{"industry": "二手3C回收行业", "reason": "x", "url": ""}')
    assert got.industry == "二手3C回收"


@pytest.mark.parametrize("industry", ["O2O", "SaaS", "电商", "平台"])
def test_refuses_a_trade_word_even_when_the_model_insists(industry: str) -> None:
    """模型又写回交易方式，说明它没听懂要求 —— 这个结果不能用，交白卷。"""
    got = guess(json.dumps({"industry": industry, "reason": "x", "url": ""}, ensure_ascii=False))
    assert got.industry == ""
    assert "交易方式" in got.reason


def test_refuses_to_use_the_company_name_as_the_industry() -> None:
    assert guess('{"industry": "爱回收", "reason": "x", "url": ""}').industry == ""


def test_refuses_a_whole_sentence() -> None:
    long = "互联网二手电子产品回收与再销售及以旧换新服务"
    assert guess(_json({"industry": long})).industry == ""


def test_keeps_the_name_but_flags_it_when_the_quote_has_no_source() -> None:
    got = guess('{"industry": "二手3C回收", "reason": "1P 自营", "url": "https://编的.example"}')
    assert got.industry == "二手3C回收"
    assert got.confident is False, "引不到原文时要让人核对，不能装作有依据"


def test_blank_when_the_materials_say_nothing() -> None:
    got = guess('{"industry": "", "reason": "材料没说靠什么赚钱", "url": ""}')
    assert got.ok is False
    assert "材料没说" in got.reason


def test_blank_without_any_material() -> None:
    assert judge_by_materials("爱回收", (), FakeLlm("{}")).ok is False


def test_guess_cache_round_trip(tmp_path: Path) -> None:
    cache = GuessCache(root=tmp_path)
    assert cache.load("爱回收") is None
    cache.save("爱回收", IndustryGuess(industry="二手3C回收", reason="1P 自营", confident=True))
    again = cache.load("爱回收")
    assert again is not None
    assert again.industry == "二手3C回收"


# ---------- 落点在管线：行业空着就自动判断 ----------


class _Unused:
    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"这一步不该走到：{name}")


def _job(tmp_path: Path) -> Job:
    return Job(industry="", company="爱回收", role="AI产品经理", cache_root=tmp_path)


def test_pipeline_says_why_it_cannot_guess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("market_research.pipeline.from_env", lambda **_: _Unused())
    monkeypatch.setattr("market_research.pipeline.search_from_env", lambda **_: _Unused())
    monkeypatch.setattr(
        "market_research.pipeline.infer",
        lambda *_: IndustryGuess(reason="材料看不出这门生意"),
    )
    with pytest.raises(PipelineError) as caught:
        run(_job(tmp_path))
    assert caught.value.layer == "industry"
    assert "材料看不出这门生意" in str(caught.value), "判不出来要说清为什么，人才知道填什么"
    assert "二手3C回收" in str(caught.value)


def test_pipeline_uses_the_guessed_name_for_every_layer_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("market_research.pipeline.from_env", lambda **_: _Unused())
    monkeypatch.setattr("market_research.pipeline.search_from_env", lambda **_: _Unused())
    monkeypatch.setattr(
        "market_research.pipeline.infer",
        lambda *_: IndustryGuess(industry="二手3C回收", reason="1P 自营卖二手 3C", confident=True),
    )

    def stop(**_kwargs: object) -> object:
        raise UnverifiableLayerError("到此为止")

    monkeypatch.setattr("market_research.pipeline.IndustryResearcher", stop)

    lines: list[str] = []
    with pytest.raises(PipelineError):
        run(_job(tmp_path), emit=lines.append)

    assert any("二手3C回收" in line for line in lines), "推断结果要打在进度里，别悄悄换掉"
    # 下游的缓存键也得跟着推断值走，否则下次还按空行业名去找。
    assert (tmp_path / "industry-name" / "爱回收.json").exists()
