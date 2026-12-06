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


def test_second_screen_keeps_questions_and_judgement() -> None:
    html = read("screen2.html")
    assert "brief.questions" in html, "改过的问题一刷新就没了，等于让人重等 20 秒模型"
    assert "brief.product" in html, "产品判断是最贵的人工输入，写了十分钟不该丢"
    assert "saveQuestions()" in html
    assert "restoreQuestions()" in html, "本地有就直接摆出来，别每次都让模型重抽"


def test_second_screen_resumes_the_job_it_left_running() -> None:
    html = read("screen2.html")
    assert "/api/jobs/latest?factor=" in html, "刷新后要按输入指纹问一句：我这份是不是还在跑"
    assert "resumeJob()" in html
    assert "data.joined" in html, "服务端说「已经有一轮在跑」时，页面要接上它的日志"
    assert "submitting" in html, "两次 async 之间双击能钻进来，得单独挡一道"


def test_industry_is_guessed_from_the_company_name() -> None:
    html = read("screen2.html")
    assert "/api/industry" in html, "行业名按公司名判断，别再让人手填"
    assert "guessIndustry" in html
    stat = html.split("function refreshStat(){")[1].split("function pointAtProblem")[0]
    assert "缺行业" not in stat, "留空会在生成时自动判断，不该再当成阻塞条件"
    assert "modeWord(industry)" in stat, "填成交易方式才要拦"


def test_guessed_industry_never_overwrites_what_the_user_typed() -> None:
    html = read("screen2.html")
    assert "indEdited" in html, "人改过的值要压过自动判断，否则一敲公司名就把人写的东西换掉"
    assert "if(S.indEdited && !force) return;" in html
