"""输入页的两条硬约束：改字段要重算，缺东西要指路。

页面是纯前端，没有类型检查兜底，只能从字符串层面卡住这两件事。
两个都出自真实故障：行业那一格改对了，底栏不重算，按钮永远点不动；
按钮被 disable 掉之后，点了没反应，读者只看到一个灰块，不知道差什么。
"""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "market_research" / "web"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_changing_a_field_recomputes_the_run_button() -> None:
    html = read("screen2.html")
    assert "['f-company', 'f-industry', 'f-position']" in html, "三个字段都要挂监听"
    handler = html.split("['f-company', 'f-industry', 'f-position']")[1][:420]
    assert "refreshStat()" in handler, "改了字段不重算，按钮会一直停在灰态"
    assert "industryCheck()" in handler, "行业改对了，旁边的状态标签也得跟着变绿"


def test_blocked_button_is_clickable_and_points_at_the_field() -> None:
    html = read("screen2.html")
    stat = html.split("function refreshStat(){")[1].split("function pointAtProblem")[0]

    assert "classList.add('blocked')" in stat, "缺东西时标成 blocked，别把按钮真的 disable 掉"
    assert "disabled = true" not in stat, "一个点不动的按钮不会告诉你为什么点不动"
    assert "pointAtProblem()" in html
    assert "scrollIntoView" in html, "点下去要能滚到出问题的那一格"
    assert ".deny{" in html, "被指到的那一格得有可见的高亮"


def test_first_screen_keeps_the_last_draft() -> None:
    html = read("screen1.html")
    assert "brief.last" in html, "从第二步退回第一步，JD 和解析结果不该丢"
