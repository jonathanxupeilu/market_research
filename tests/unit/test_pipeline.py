"""管线层：公司名怎么归一，判断层缓存按什么存，页面传回来的东西怎么还原。

前两处容易出静默错误 —— 归一错了会白跑一次检索，缓存键错了会让
同一份 JD 跑两次给出两套建议，而页面上看不出任何异常。
第三处是输入侧：页面上的字段是人手改过的，这里多补一个字都是错的。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from market_research.pipeline import (
    draft_from_payload,
    normalize_company,
    write_answers,
)
from market_research.research.models import Synthesis
from market_research.research.synthesize import SynthesisCache


def test_company_name_drops_the_registered_full_name() -> None:
    """JD 页脚常带工商全称（括号里那截）：它只做展示，不参与检索。"""
    assert normalize_company("NIO 蔚来（上海蔚来汽车有限公司）") == "NIO 蔚来"
    assert normalize_company("蔚来(NIO Inc.)") == "蔚来"


def test_company_name_keeps_plain_names_untouched() -> None:
    assert normalize_company("  蔚来 NIO  ") == "蔚来 NIO"
    assert normalize_company("比亚迪") == "比亚迪"


def test_synthesis_cache_separates_roles_of_the_same_company(tmp_path: Path) -> None:
    """同一家公司、两个岗位，建议本来就该不一样，不能共用一份缓存。"""
    cache = SynthesisCache(root=tmp_path)

    one = cache.path_for("蔚来 NIO", "智能电动车", "AI 产品经理－端侧智能体方向")
    two = cache.path_for("蔚来 NIO", "智能电动车", "智能座舱产品经理")

    assert one != two


def test_synthesis_cache_without_role_keeps_the_old_file_name(tmp_path: Path) -> None:
    """没给岗位时不能改名：改名等于把已经付过钱的缓存全部作废。"""
    cache = SynthesisCache(root=tmp_path)

    assert cache.path_for("蔚来 NIO", "智能电动车") == tmp_path / "蔚来 NIO-智能电动车.json"


def test_synthesis_cache_round_trips_one_role(tmp_path: Path) -> None:
    cache = SynthesisCache(root=tmp_path)
    result = Synthesis(highlights=("一",), suggestions=("二",))

    cache.save("蔚来 NIO", "智能电动车", result, "AI 产品经理", today=date(2026, 12, 2))
    got = cache.load("蔚来 NIO", "智能电动车", "AI 产品经理", today=date(2026, 12, 3))

    assert got == result
    assert cache.load("蔚来 NIO", "智能电动车", "另一个岗位", today=date(2026, 12, 3)) is None


def test_draft_from_payload_keeps_what_the_page_sent() -> None:
    """屏 2 传回来的字段是人工改过的，包括把行业从站点分类改成检索词。"""
    draft = draft_from_payload(
        {
            "company": " NIO 蔚来 ",
            "industry": "智能电动车",
            "position": "AI 产品经理－端侧智能体方向",
            "responsibilities": ["设计端侧交互框架", "  ", "建立质量评估体系"],
            "requirements": [],
        }
    )

    assert draft.company == "NIO 蔚来"
    assert draft.industry == "智能电动车"
    assert draft.responsibilities == ("设计端侧交互框架", "建立质量评估体系"), "空条目要掉"
    assert draft.requirements == ()


def test_draft_from_payload_does_not_invent_missing_fields() -> None:
    """缺的字段留空，不填「未知」。后半段靠空值判断「这块没读到」。"""
    draft = draft_from_payload({"company": "蔚来"})

    assert draft.company == "蔚来"
    assert draft.industry == ""
    assert draft.position == ""
    assert draft.responsibilities == ()


def test_draft_from_payload_survives_a_broken_body() -> None:
    draft = draft_from_payload({"responsibilities": "不是列表"})

    assert draft.company == ""
    assert draft.responsibilities == ()


def test_write_answers_keeps_only_the_product_block(tmp_path: Path) -> None:
    """answers.json 只认产品判断。别的键是页面顺手带过来的，写进去只会误导。

    财务落点曾经也在里面，现在改成按固定范式生成，所以就算页面还传上来，
    也不许落盘 —— 否则下一轮会以为「这是人写的」。
    """
    path = write_answers(
        tmp_path / "answers.json",
        {
            "product_judgement": {"claim": "强在座舱"},
            "finance_read": {"claim": "钱在收"},
            "unexpected": {"x": 1},
        },
    )

    assert path is not None
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert set(saved) == {"product_judgement"}


def test_write_answers_skips_an_empty_block(tmp_path: Path) -> None:
    """两块都没填就不写文件 —— 写个空壳进去，报告里会多出两个空框。"""
    assert write_answers(tmp_path / "a.json", {}) is None
    assert write_answers(tmp_path / "a.json", None) is None
    assert write_answers(tmp_path / "a.json", {"product_judgement": None}) is None
    assert not (tmp_path / "a.json").exists()
