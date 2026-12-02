"""JD 摄入与解析的验收测试（issue 03）。

只测外部行为：给定一份 JD 文本或一个链接，能拿到什么、拿不到时怎么办。
不测 prompt 长什么样、不测内部调用顺序。
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from market_research.jd import Draft, FetchFailed, JdFetcher, JdParser

JSON_FULL = """
{
  "company": "NIO 蔚来",
  "industry": "智能电动车",
  "position": "AI 产品经理－端侧智能体方向",
  "responsibilities": [
    "负责营销 Agent 端侧智能体产品的整体定义与规划",
    "研究用户在信息获取、内容创作等场景下的真实需求"
  ],
  "requirements": ["3-5 年产品经验", "有端侧产品经验"]
}
"""

JSON_NO_REQUIREMENTS = """
{
  "company": "NIO 蔚来",
  "industry": "智能电动车",
  "position": "AI 产品经理－端侧智能体方向",
  "responsibilities": ["负责营销 Agent 端侧智能体产品"],
  "requirements": []
}
"""


class FakeLlm:
    """假模型客户端。记录调用次数，回放预设内容。"""

    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        return self.payload


class FakeHttp:
    """假 HTTP 客户端。用于模拟登录墙、超时等抓取失败。"""

    def __init__(self, status_code: int, body: str) -> None:
        self.status_code = status_code
        self.body = body
        self.calls = 0

    def get(self, url: str, headers: dict[str, str] | None = None) -> tuple[int, str]:
        self.calls += 1
        return self.status_code, self.body


def test_pasted_jd_text_parses_into_draft() -> None:
    parser = JdParser(FakeLlm(JSON_FULL))

    draft = parser.parse(text="岗位职责：……", ref="docs/samples/nio-a159233-jd.md")

    assert draft.company == "NIO 蔚来"
    assert draft.industry == "智能电动车"
    assert draft.position == "AI 产品经理－端侧智能体方向"
    assert len(draft.responsibilities) == 2
    assert draft.requirements == ("3-5 年产品经验", "有端侧产品经验")
    assert draft.source_ref == "docs/samples/nio-a159233-jd.md"


def test_missing_requirements_are_marked_not_invented() -> None:
    parser = JdParser(FakeLlm(JSON_NO_REQUIREMENTS))

    draft = parser.parse(text="岗位职责：……", ref="nio")

    assert draft.requirements == ()
    assert "任职要求" in draft.missing


def test_parsed_draft_can_be_overridden_by_hand() -> None:
    parser = JdParser(FakeLlm(JSON_FULL))
    draft = parser.parse(text="岗位职责：……", ref="nio")

    overridden = draft.with_overrides({"industry": "汽车研发/制造"})

    assert overridden.industry == "汽车研发/制造"
    assert overridden.company == "NIO 蔚来"
    assert draft.industry == "智能电动车"


def test_code_fence_wrapped_json_is_still_parsed() -> None:
    parser = JdParser(FakeLlm(f"```json\n{JSON_FULL}\n```"))

    draft = parser.parse(text="岗位职责：……", ref="nio")

    assert draft.company == "NIO 蔚来"


def test_parser_calls_model_exactly_once() -> None:
    llm = FakeLlm(JSON_FULL)

    JdParser(llm).parse(text="岗位职责：……", ref="nio")

    assert llm.calls == 1


def test_blocked_page_returns_hint_instead_of_raising() -> None:
    fetcher = JdFetcher(http=FakeHttp(status_code=403, body="请登录后查看完整内容"))

    result = fetcher.fetch("https://www.zhipin.com/job_detail/xxx.html")

    assert isinstance(result, FetchFailed)
    assert "粘贴" in result.hint


def test_fetched_page_is_returned_as_plain_text() -> None:
    body = (
        "<html><body><p>岗位职责：负责营销 Agent 端侧智能体产品的定义与规划</p>"
        "<p>任职要求：3-5 年产品经验</p></body></html>"
    )
    fetcher = JdFetcher(http=FakeHttp(status_code=200, body=body))

    result = fetcher.fetch("https://example.com/job/1")

    assert not isinstance(result, FetchFailed)
    assert "岗位职责" in result.text


def test_js_shell_page_is_treated_as_blocked() -> None:
    """实测 BOSS 直聘：返回 200，正文 82 字，全是导航和「正在加载中」。"""
    body = (
        "<html><head><script src='/a.js'></script></head><body>"
        "<title>请稍候 - BOSS直聘</title>"
        "<div>B  O  S  S</div>"
        "<div>正在加载中...</div>"
        "<div>首页 公司 校园 搜索 消息 我的简历 投递记录 收藏</div>"
        "<footer>copyright BOSS直聘 京ICP备14013441号-5</footer>"
        "</body></html>"
    )
    fetcher = JdFetcher(http=FakeHttp(status_code=200, body=body))

    result = fetcher.fetch("https://www.zhipin.com/job_detail/xxx.html")

    assert isinstance(result, FetchFailed)
    assert "粘贴" in result.hint


def test_empty_text_is_rejected_before_spending_a_call() -> None:
    llm = FakeLlm(JSON_FULL)
    parser = JdParser(llm)

    with pytest.raises(ValueError):
        parser.parse(text="   ", ref="nio")

    assert llm.calls == 0


def test_draft_keeps_source_kind_for_downstream_display() -> None:
    parser = JdParser(FakeLlm(JSON_FULL))

    from_link = parser.parse(text="岗位职责：……", ref="https://x", kind="link")
    from_text = parser.parse(text="岗位职责：……", ref="pasted", kind="text")

    assert from_link.kind == "link"
    assert from_text.kind == "text"


def test_draft_is_immutable() -> None:
    draft = Draft(
        company="A",
        industry="B",
        position="C",
        responsibilities=(),
        requirements=(),
        missing=(),
        kind="text",
        source_ref="r",
    )

    with pytest.raises(FrozenInstanceError):
        draft.company = "changed"  # type: ignore[misc]
