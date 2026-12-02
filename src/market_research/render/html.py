"""HTML 渲染。

一套 CSS 同时伺候屏幕和打印：屏幕上是一份能滚的报告，打印出来是一份 A4 文件。
不写两套模板 —— 打印时塌掉的交互，本来也不该是报告的主体。
"""

from __future__ import annotations

import re
from datetime import date
from html import escape

from .models import FactView, Report, Section

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
STALE_AFTER_YEARS = 2

STATUS_LABEL = {"有结论": "", "无公开信息": "无公开信息", "不适用": "不适用"}

FONT_SANS = '-apple-system,"PingFang SC","Microsoft YaHei",sans-serif'
FONT_SERIF = '"Songti SC","SimSun",Georgia,serif'

CSS = """
:root{--ink:#1a1a1a;--sub:#5b5b5b;--line:#d8d4cc;--paper:#fff;
  --wash:#f6f4f0;--accent:#8b2f1d}
*{box-sizing:border-box}
body{margin:0;background:#ecebe7;color:var(--ink);font:16px/1.75 @SERIF@}
main{max-width:820px;margin:0 auto;padding:56px 64px 72px;background:var(--paper)}
.kicker{font:500 12px/1.4 @SANS@;letter-spacing:.18em;color:var(--accent)}
h1{font:500 40px/1.25 @SERIF@;margin:14px 0 6px;letter-spacing:-.01em}
.role{font:400 16px/1.6 @SANS@;color:var(--sub);margin:0}
.meta{font:400 12px/1.6 @SANS@;color:var(--sub);
  margin:18px 0 0;padding-top:16px;border-top:1px solid var(--line)}
.hl{margin:44px 0 0;padding:26px 30px;background:var(--wash);
  border-left:3px solid var(--accent)}
.hl h2{margin:0 0 12px}
.hl ol{margin:0;padding-left:20px}
.hl li{margin:7px 0;font:400 15px/1.7 @SANS@}
h2{font:500 21px/1.4 @SERIF@;margin:0 0 4px}
.toc{margin:26px 0 0;padding:0}
.toc h2{font:500 11px/1 @SANS@;letter-spacing:.16em;color:var(--sub);
  margin:0 0 12px;text-transform:uppercase}
.toc ol{margin:0;padding:0;list-style:none;columns:2;column-gap:36px}
.toc li{font:400 12px/1.95 @SANS@;break-inside:avoid}
.toc a{color:var(--ink);text-decoration:none}
.toc .n{color:var(--accent);margin-right:6px}
.sec{margin:44px 0 0;padding-top:26px;border-top:1px solid var(--line)}
.sec.first{margin-top:30px;padding-top:0;border-top:none}
.sec .hd{display:flex;align-items:baseline;gap:10px;margin-bottom:2px;
  break-after:avoid}
.sec .no{font:500 12px/1 @SANS@;color:var(--accent);letter-spacing:.1em}
.sub{font:400 12px/1.6 @SANS@;color:var(--sub);margin:0 0 12px}
.body{margin:12px 0 0}
.cite{color:inherit;text-decoration:none;border-bottom:1px dotted var(--accent)}
.cite sup{font:500 9px/1 @SANS@;color:var(--accent);
  padding-left:1px;vertical-align:super}
.note{margin:14px 0 0;padding:10px 14px;background:var(--wash);
  font:400 13px/1.65 @SANS@;color:var(--sub)}
.src-count{margin:14px 0 0;padding:10px 14px;background:var(--wash);
  font:400 11px/1.75 @SANS@;color:var(--sub);list-style:none}
.src-count li{margin:2px 0}
.src-count .lb{display:block;margin-bottom:4px;color:var(--sub)}
.src-count a{color:var(--accent);text-decoration:none;margin-right:6px}
.gap .gapnote{margin:10px 0 0;padding:18px 20px;border:1px dashed var(--line);
  font:400 13px/1.7 @SANS@;color:var(--sub)}
.tag{font:500 11px/1 @SANS@;color:var(--sub);border:1px solid var(--line);
  border-radius:3px;padding:3px 6px;margin-left:8px;vertical-align:middle}
.app,.unres{margin:52px 0 0;padding-top:26px;border-top:2px solid var(--ink)}
.src-row{display:flex;gap:12px;padding:12px 0;
  border-bottom:1px solid var(--line);break-inside:avoid}
.src-idx{font:500 11px/1.6 @SANS@;color:var(--accent);min-width:18px}
.src-claim{margin:0;font:400 14px/1.6 @SANS@}
.src-row blockquote{margin:6px 0;padding-left:12px;
  border-left:2px solid var(--line);font:400 13px/1.7 @SERIF@;color:var(--sub)}
.src-meta{margin:5px 0 0;font:400 11px/1.6 @SANS@;color:var(--sub)}
.src-meta2{margin:1px 0 0;font:400 11px/1.6 @SANS@;color:var(--sub)}
.src-meta a{color:var(--sub);text-decoration:none;border-bottom:1px solid var(--line)}
.app-intro{margin:8px 0 6px;font:400 12px/1.65 @SANS@;color:var(--sub)}
.unres ul{margin:10px 0 0;padding:0;list-style:none}
.unres li{padding:10px 0;border-bottom:1px solid var(--line);
  break-inside:avoid;font:400 14px/1.65 @SANS@}
.unres .need{display:block;color:var(--sub);font-size:12px;margin-top:3px}
@page{size:A4;margin:16mm 15mm}
@media print{
  body{background:#fff;font-size:11pt}
  main{max-width:none;margin:0;padding:0}
  .hl{background:#f6f4f0;print-color-adjust:exact;-webkit-print-color-adjust:exact}
  .sec .hd,.sub{break-after:avoid}
  .body,.gapnote,.src-row{break-inside:auto;orphans:3;widows:3}
  .src-row,.unres li{break-inside:avoid}
  .note,.src-count{break-inside:avoid}
  a{color:var(--ink);text-decoration:none}
  .cite{border-bottom:none}
  .cite sup{color:var(--accent)}
}
""".replace("@SANS@", FONT_SANS).replace("@SERIF@", FONT_SERIF)


def _is_model_number(text: str, start: int) -> bool:
    head = text[:start].rstrip()
    return bool(head) and head[-1].isascii() and head[-1].isalpha()


def _fact_index(
    text: str, facts: tuple[FactView, ...], refs: dict[FactView, int], used: set[int]
) -> int | None:
    """找出这个数字该挂到哪条事实上。"""
    for fact in facts:
        idx = refs[fact]
        if idx in used:
            continue
        if text in fact.claim.replace(",", ""):
            return idx
    return None


def _annotate(text: str, facts: tuple[FactView, ...], refs: dict[FactView, int]) -> tuple[str, int]:
    """把正文里的数字包成可点的引用标记。

    找不到对应事实的数字原样输出 —— 校验层已经拦过，走到这里说明是版本号之类的非数据数字。
    """
    if not facts:
        return escape(text), 0

    out: list[str] = []
    last = 0
    used: set[int] = set()

    for match in NUMBER.finditer(text):
        if _is_model_number(text, match.start()):
            continue
        num = match.group(0).replace(",", "")
        idx = _fact_index(num, facts, refs, used)
        if idx is None:
            continue
        out.append(escape(text[last : match.start()]))
        out.append(
            f'<a class="cite" href="#src-{idx}">{escape(match.group(0))}<sup>{idx}</sup></a>'
        )
        last = match.end()
        used.add(idx)

    out.append(escape(text[last:]))
    return "".join(out), len(used)


def _clip(text: str, limit: int = 38) -> str:
    """来源标题常带站点后缀和一堆竖线，原样排进去整行都是噪音。"""
    return text if len(text) <= limit else text[:limit] + "…"


def _short_url(url: str) -> str:
    """长链接在纸上会折成三行，没有信息量。域名加一截路径足够认出来。"""
    rest = url.split("://", 1)[-1]
    host, _, path = rest.partition("/")
    if not path:
        return host
    tail = path[:26] + "…" if len(path) > 26 else path
    return f"{host}/{tail}"


def _render_section(
    section: Section, no: int, refs: dict[FactView, int], first: bool = False
) -> str:
    status = section.status
    cls = "sec first" if first else "sec"
    tag = STATUS_LABEL.get(status, "")
    head = (
        f'<div class="hd"><span class="no">{no:02d}</span>'
        f"<h2>{escape(section.title)}</h2>"
        + (f'<span class="tag">{escape(tag)}</span>' if tag else "")
        + "</div>"
    )
    sub = f'<p class="sub">{escape(section.subtitle)}</p>' if section.subtitle else ""

    if status == "有结论":
        annotated, cited = _annotate(section.body, section.facts, refs)
        body = f'<p class="body">{annotated}</p>'
        count = ""
        if section.facts and cited == 0:
            items = "".join(
                f'<li><a href="#src-{refs[f]}">{refs[f]}</a>{escape(f.claim)}</li>'
                for f in section.facts
            )
            count = (
                f'<ul class="src-count"><span class="lb">'
                f"本节依据以下 {len(section.facts)} 条材料，正文为概括表述：</span>"
                f"{items}</ul>"
            )
        note = f'<p class="note">{escape(section.note)}</p>' if section.note else ""
        return (
            f'<section class="{cls}" id="{escape(section.key)}">'
            f"{head}{sub}{body}{count}{note}</section>"
        )

    reason = section.note or "本节暂无公开信息。"
    return (
        f'<section class="{cls} gap" id="{escape(section.key)}">{head}{sub}'
        f'<p class="gapnote">{escape(reason)}</p></section>'
    )


def _render_appendix(facts: list[FactView], refs: dict[FactView, int], today: date) -> str:
    if not facts:
        return ""
    rows: list[str] = []
    for fact in facts:
        idx = refs[fact]
        stale = fact.year is not None and today.year - fact.year >= STALE_AFTER_YEARS
        title = _clip(fact.source_title or fact.url)
        link = (
            f'<a href="{escape(fact.url)}" title="{escape(fact.url)}">'
            f"{escape(_short_url(fact.url))}</a>"
        )
        extra: list[str] = []
        if fact.year:
            extra.append(f"{fact.year} 年")
        if fact.metric:
            extra.append(escape(fact.metric))
        if not fact.is_summary:
            extra.append("全文")
        if stale:
            extra.append("数据已超两年，仅作参考")
        meta2 = f'<p class="src-meta2">{" · ".join(extra)}</p>' if extra else ""
        rows.append(
            f'<div class="src-row" id="src-{idx}"><span class="src-idx">{idx}</span><div>'
            f'<p class="src-claim">{escape(fact.claim)}</p>'
            f"<blockquote>{escape(fact.quote)}</blockquote>"
            f'<p class="src-meta">{escape(title)} · {link}</p>{meta2}'
            f"</div></div>"
        )
    intro = (
        '<p class="app-intro">以下均为检索摘要，点击链接可核对原文。正文里的数字标着对应编号。</p>'
    )
    return f'<section class="app"><h2>来源</h2>{intro}{"".join(rows)}</section>'


def _render_unresolved(report: Report) -> str:
    if not report.unresolved:
        return ""
    items = "".join(
        f'<li>{escape(u.question)}<span class="need">建议补：{escape(u.need)}</span></li>'
        for u in report.unresolved
    )
    return f'<section class="unres"><h2>未解决项</h2><ul>{items}</ul></section>'


def render_report(report: Report) -> str:
    all_facts: list[FactView] = []
    refs: dict[FactView, int] = {}
    for section in report.sections:
        for fact in section.facts:
            if fact not in refs:
                refs[fact] = len(all_facts) + 1
                all_facts.append(fact)

    body = "".join(
        _render_section(section, i, refs, first=(i == 1))
        for i, section in enumerate(report.sections, start=1)
    )

    toc = ""
    if len(report.sections) > 3:
        items = "".join(
            f'<li><a href="#{escape(s.key)}"><span class="n">{i:02d}</span>'
            f"{escape(s.title)}</a></li>"
            for i, s in enumerate(report.sections, start=1)
        )
        toc = f'<nav class="toc"><h2>目录</h2><ol>{items}</ol></nav>'

    highlights = ""
    if report.highlights:
        lis = "".join(f"<li>{escape(h)}</li>" for h in report.highlights)
        highlights = f'<section class="hl"><h2>三条判断</h2><ol>{lis}</ol></section>'

    today = _today(report.generated_at)
    appendix = _render_appendix(all_facts, refs, today)

    return (
        "<!doctype html>\n"
        '<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(report.company)} · 公司与行业理解</title>"
        f"<style>{CSS}</style></head><body><main>"
        f'<div class="kicker">公司与行业理解 · {escape(report.version)}</div>'
        f"<h1>{escape(report.company)}</h1>"
        f'<p class="role">{escape(report.role)}</p>'
        f'<p class="meta">{escape(report.industry)} · 生成于 {escape(report.generated_at[:10])}'
        f" · 共 {len(all_facts)} 条来源</p>"
        f"{toc}{highlights}{body}{appendix}{_render_unresolved(report)}"
        "</main></body></html>"
    )


def _today(generated_at: str) -> date:
    try:
        return date.fromisoformat(generated_at[:10])
    except ValueError:
        return date.today()
