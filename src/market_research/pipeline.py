"""一条 JD 进来，一页报告出去。

三屏背后是同一件事：解析 → 设计 → 检索 → 写 → 渲染。这个模块只负责第四件——
按依赖顺序把五层排好，把上一层的产物交给下一层，断在哪层就报哪层。

单独成module 是因为有两个调用方：命令行（`scripts/pipeline.py`，用来验收和重跑）
和本机服务（`scripts/demo.py`，屏 1 点按钮之后走的就是这里）。两边必须走同一条路，
否则「页面上跑出来的」和「命令行跑出来的」会悄悄分叉。

缓存按层分，命中就打一行「未产生费用」：这份 demo 最贵的一步是等模型，
改版式、调文案不该为此再付一次钱。
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from .jd.models import Draft
from .llm import from_env
from .render.adapt import build
from .render.html import render_report
from .render.models import ProductJudgement, SupportView
from .research.analysis import analyze
from .research.cache import AnalysisCache, CompanyCache, FinanceCache, IndustryCache
from .research.company import CompanyResearcher
from .research.finance import HttpxFetcher, fetch_finance, resolve_security
from .research.fit import FitCache, judge, mode_hint
from .research.generate import IndustryResearcher, UnverifiableLayerError
from .research.infer import GuessCache, infer
from .research.models import FinanceLayer
from .research.search import from_env as search_from_env
from .research.synthesize import SynthesisCache, synthesize

# 层的名字要和 `--refresh` 认的名字一致：命令行写 industry，这里就不能是「行业」。
LAYERS = ("industry", "company", "finance", "synthesis", "analysis")


class PipelineError(RuntimeError):
    """某一层没通过校验。带上层名，好让上层决定是提示重试还是换关键词。"""

    def __init__(self, layer: str, message: str) -> None:
        super().__init__(message)
        self.layer = layer


def draft_from_payload(payload: object) -> Draft:
    """把「页面上传回来的一份 JD」还原成 Draft。

    页面上的字段是人手改过的，所以这里一个都不补：空串就是空串。
    「模型没读到」和「人把它删了」在管道后半段的处理是一样的 —— 都当作没有。
    """
    data = payload if isinstance(payload, dict) else {}

    def text(key: str) -> str:
        return str(data.get(key) or "").strip()

    def items(key: str) -> tuple[str, ...]:
        raw = data.get(key)
        if not isinstance(raw, list):
            return ()
        return tuple(str(x).strip() for x in raw if str(x).strip())

    return Draft(
        company=text("company"),
        industry=text("industry"),
        position=text("position"),
        responsibilities=items("responsibilities"),
        requirements=items("requirements"),
        missing=(),
        kind="text",
        source_ref="屏 1",
    )


def write_answers(path: Path, block: object) -> Path | None:
    """把屏 2 填的产品判断写成 answers.json。

    只有这一块是人工输入的。财务落点按固定范式从数字和 JD 生成，
    不走这条路 —— 半真半填的结论混在一页里，读者分不清哪句能核。
    空着就不写文件：报告里那节自然不出现，好过写个空壳进去让它印两个空框。
    """
    if not isinstance(block, dict):
        return None
    data = {k: block[k] for k in ("product_judgement",) if block.get(k)}
    if not data:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


@dataclass(frozen=True)
class Job:
    """跑一次报告要的全部输入。除了 answers，别的都能从一份 JD 里读出来。"""

    industry: str
    company: str
    role: str
    focus: str = ""
    responsibilities: tuple[str, ...] = ()
    """JD 里抽出来的职责原文。财务落点的最后一格要引用它，没有就只推到「团队」。"""
    answers: Path | None = None
    out: Path = Path("output/report.html")
    cache_root: Path = Path(".cache")
    no_cache: bool = False
    refresh: frozenset[str] = frozenset()
    max_tokens: int = 12000

    def stale(self, name: str) -> bool:
        return self.no_cache or name in self.refresh


@dataclass(frozen=True)
class Outcome:
    out: Path
    kb: int
    facts: int
    seconds: int
    cached: tuple[str, ...]
    """这次从缓存里拿的层。用来在页面上说清「这 90 秒里有多少是白捡的」。"""


Emit = Callable[[str], None]


def normalize_company(name: str) -> str:
    """把 JD 里的公司全称压成检索用的简称。

    JD 页脚往往写「NIO 蔚来（上海蔚来汽车有限公司）」，括号里是工商全称。
    这个串直接拿去做检索和缓存键，等于每次都是一家「新公司」——缓存全废，
    还得重跑一遍公司层。括号里的东西不参与判断，只做展示，所以这里砍掉。
    """
    head = name.split("（")[0].split("(")[0]
    return " ".join(head.split()).strip(" ·-—")


def _product(block: object) -> ProductJudgement | None:
    """产品判断属于输入，不属于检索。用 answers.json 带进来，生成时定稿。

    允许写示意数字（观点本来查不到），但要 self-report：每条支撑标事实还是推断，
    整块标 is_sample，页脚才会印那句「标 * 的数字为示意值」。
    """
    if not isinstance(block, dict):
        return None
    claim = str(block.get("claim") or "").strip()
    if not claim:
        return None
    supports: list[SupportView] = []
    for item in (block.get("supports") or [])[:3]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("claim") or "").strip()
        if not text:
            continue
        kind = "事实" if str(item.get("kind") or "").strip() == "事实" else "推断"
        supports.append(
            SupportView(claim=text, evidence=str(item.get("evidence") or "").strip(), kind=kind)
        )
    return ProductJudgement(
        claim=claim,
        supports=tuple(supports),
        is_sample=bool(block.get("is_sample")),
    )


def load_answers(path: Path | None) -> ProductJudgement | None:
    """输入侧的产品判断。文件缺了不算失败，报告里少一节而已。

    财务的落点不在这里 —— 它按固定范式从数字和 JD 原文生成，不收人工输入。
    """
    if path is None:
        return None
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    return _product(raw.get("product_judgement"))


def _fetch_finance(company: str, cache: FinanceCache, emit: Emit) -> FinanceLayer | None:
    """拉财务数据。接口挂掉只是少一块，不该让整页失败。"""
    fetcher = HttpxFetcher()
    security = resolve_security(company, fetcher)
    if security is None:
        emit(f"财务层跳过：没找到「{company}」对应的上市主体")
        return None
    layer = fetch_finance(security, fetcher)
    if not layer.ok:
        emit(f"财务层跳过：{layer.note}")
        return None
    cache.save(company, layer)
    latest = layer.periods[0]
    emit(f"财务层：{security.name}（{security.market}）{latest.label}，{len(layer.periods)} 期")
    return layer


def run(job: Job, emit: Emit | None = None) -> Outcome:
    """把五层跑完，写出一页 HTML。

    emit 收到的是给人看的进度行 —— 命令行直接打印，服务端推进页面的进度条。
    不返回中间层：调用方要的是那一页，中间的层留在缓存里。
    """
    say = emit or print
    started = time.time()
    cached: list[str] = []

    # 先拦「O2O 这类交易方式当行业名」：它不花钱，但会一路跑到底，产出一份
    # 每条都有据、每句都和公司无关的报告。拦在入口，比事后解释便宜。
    hint = mode_hint(job.industry)
    if hint:
        raise PipelineError("industry", hint)

    def since() -> str:
        return f"{time.time() - started:.0f} 秒"

    llm = from_env(max_tokens=job.max_tokens)
    searcher = search_from_env(max_results=5)

    # 行业名交给人填最容易错：招聘站给的是站点分类，人顺手写个自己熟悉的说法，
    # 都可能填成交易方式。这一格机器能从公司名判断，就别让人填。
    # 填了就按填的走 —— 人改过的值是最后的决定。
    industry = job.industry.strip()
    if not industry:
        guess_cache = GuessCache(root=job.cache_root / "industry-name")
        guess = guess_cache.load(job.company) or infer(job.company, searcher, llm)
        guess_cache.save(job.company, guess)
        if not guess.ok:
            raise PipelineError(
                "industry",
                f"行业名没判断出来（{guess.reason}）。手动填一个「品类加环节」，"
                "比如「二手3C回收」而不是「O2O」。",
            )
        industry = guess.industry
        say(f"行业名自动判断：「{industry}」—— {guess.reason}")

    industry_cache = IndustryCache(root=job.cache_root / "industry")
    layer = None if job.stale("industry") else industry_cache.load(industry)
    if layer is not None:
        cached.append("industry")
        say(f"行业层命中缓存（{industry_cache.age_days(industry)} 天前），未产生费用")
    else:
        try:
            layer = IndustryResearcher(searcher=searcher, llm=llm).research(industry)
        except UnverifiableLayerError as err:
            raise PipelineError("industry", f"行业层未通过校验：{err}") from err
        industry_cache.save(layer)
        say(f"行业层完成，耗时 {since()}")

    company_cache = CompanyCache(root=job.cache_root / "company")
    company = None if job.stale("company") else company_cache.load(job.company)
    if company is not None:
        cached.append("company")
        say(f"公司层命中缓存（{company_cache.age_days(job.company)} 天前），未产生费用")
    else:
        try:
            company = CompanyResearcher(searcher=searcher, llm=llm).research(
                job.company, industry
            )
        except UnverifiableLayerError as err:
            raise PipelineError("company", f"公司层未通过校验：{err}") from err
        company_cache.save(company)
        say(f"公司层完成，累计耗时 {since()}")

    # 两层各自都有据，不代表它们讲的是同一门生意：行业名填错时，
    # 行业层会引着「医药 O2O」的原文一路通过校验，公司层则老老实实写二手回收。
    # 这一步把它们摆在一起判一次，对不上就停 —— 交付一份自相矛盾的报告更贵。
    fit_cache = FitCache(root=job.cache_root / "fit")
    verdict = (
        None
        if job.stale("industry")
        else fit_cache.load(job.company, industry)
    )
    if verdict is None:
        verdict = judge(company, layer, llm)
        if verdict.same:
            fit_cache.save(job.company, industry, verdict)
    if not verdict.same:
        suggestion = f"，行业改成「{verdict.better}」" if verdict.better else ""
        raise PipelineError(
            "industry",
            f"行业名与公司业务对不上（{verdict.reason or '两份材料不是同一门生意'}）{suggestion}",
        )

    finance_cache = FinanceCache(root=job.cache_root / "finance")
    finance = None if job.stale("finance") else finance_cache.load(job.company)
    if finance is not None:
        cached.append("finance")
        say(f"财务层命中缓存（{finance_cache.age_days(job.company)} 天前）")
    else:
        finance = _fetch_finance(job.company, finance_cache, say)
        say(f"财务层完成，累计耗时 {since()}")

    # 判断层要跟着 JD 走：同一家公司换一个岗位，能给出的建议本来就该不一样。
    # 键用岗位名，不用职责原文 —— 职责是模型抽出来的，同一份 JD 抽两次会差几个字，
    # 键跟着变就等于缓存永远命不中，同一份 JD 跑两次给出两套建议。
    # 职责原文仍然传给模型（focus），只是不参与做键。
    synthesis_cache = SynthesisCache(root=job.cache_root / "synthesis")
    synthesis = (
        None
        if job.stale("synthesis")
        else synthesis_cache.load(job.company, industry, job.role)
    )
    if synthesis is not None:
        cached.append("synthesis")
        say("判断层命中缓存")
    else:
        synthesis = synthesize(layer, company, llm, focus=job.focus, finance=finance)
        synthesis_cache.save(job.company, industry, synthesis, job.role)
        say(f"判断层完成，累计耗时 {since()}")

    # 生命周期与价值链是从行业层推出来的：行业层重跑，这两个必须跟着重算。
    analysis_cache = AnalysisCache(root=job.cache_root / "analysis")
    analysis = (
        None
        if (job.stale("analysis") or job.stale("industry"))
        else analysis_cache.load(industry)
    )
    if analysis is not None:
        cached.append("analysis")
        say("生命周期与价值链命中缓存")
    else:
        analysis = analyze(layer, llm, focus=job.focus, searcher=searcher)
        analysis_cache.save(industry, analysis)
        say(f"生命周期与价值链完成，累计耗时 {since()}")

    # 集中度那几条补充材料不在行业层里，合并进 hits 才能让来源显示标题而不是裸链接。
    evidence = analysis.stage.evidence if analysis.stage else ()
    if evidence:
        known = {h.url for h in layer.hits}
        layer = replace(
            layer, hits=layer.hits + tuple(h for h in evidence if h.url not in known)
        )

    product = load_answers(job.answers)
    report = build(
        company=job.company,
        role=job.role,
        industry=layer.industry,
        version="定制版",
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        layer=layer,
        company_layer=company,
        synthesis=synthesis,
        analysis=analysis,
        finance=finance,
        product=product,
        responsibilities=job.responsibilities,
    )

    html = render_report(report)
    job.out.parent.mkdir(parents=True, exist_ok=True)
    job.out.write_text(html, encoding="utf-8")
    return Outcome(
        out=job.out,
        kb=len(html.encode("utf-8")) // 1024,
        facts=len(report.facts()),
        seconds=int(time.time() - started),
        cached=tuple(cached),
    )
