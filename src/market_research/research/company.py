"""公司层生成。

行业层回答「这个行业怎么样」，公司层回答「这家公司在里面站哪」。
两层的信任规则完全一样（引文逐字、数字可核、缺口不装），所以校验、
缓存、渲染都复用同一套 —— 差别只在检索词和格子名。

**只填三格，是刻意的。** 给招聘官看的报告里，公司部分一长就成了企业宣传稿；
三格分别对应「体量与位置」「钱从哪来」「最近在动什么」，够支撑后面的判断。
"""

from __future__ import annotations

import logging
import time

from .generate import (
    CELL_FORMAT,
    TRUST_RULES,
    Batch,
    LlmClient,
    UnverifiableLayerError,
    degrade,
    parse_cells,
    render_material,
)
from .models import COMPANY_CELLS, Cell, CompanyLayer, Hit, Violation
from .search import Searcher
from .validate import prune_cells

log = logging.getLogger(__name__)

COMPANY_SYSTEM = (
    "你是产品与投资分析师。下面是关于一家公司的检索材料，只依据材料填写用户指定的格子。\n"
    "你不掌握材料的任何背景知识：材料没写的，就是不知道。\n\n" + TRUST_RULES + "\n\n" + CELL_FORMAT
)

BATCH = Batch(label="公司", cells=COMPANY_CELLS)


def build_queries(company: str, industry: str, year: int) -> list[str]:
    """四条查询，一条对应一格要回答的问题。

    比行业层少两条：公司层只填三格，多检索是白花钱 —— 材料越多，
    模型越容易把别家公司的数字抄进来。
    """
    return [
        f"{company} 市场份额 排名 {industry}",
        f"{company} 营收 收入构成 业务板块 {year}",
        f"{company} {year} 战略 布局 新动作",
        f"{company} 竞争对手 对比 差异化 {industry}",
    ]


def _render_user(
    company: str,
    industry: str,
    hits: tuple[Hit, ...],
    violations: tuple[Violation, ...],
) -> str:
    parts = [
        f"公司：{company}",
        f"所属行业：{industry}",
        "材料：",
        render_material(hits),
        "需要填的格子（只需填这些，不要填别的）：" + "、".join(COMPANY_CELLS),
        "每格要说清的事：公司位置＝体量、份额、排名；业务构成＝收入来自哪几块；"
        "近期动作＝最近一年在做什么、指向什么。",
    ]
    if violations:
        parts.append(
            "上一轮产出有以下问题，逐条修掉，其余保持不变：\n"
            + "\n".join(f"- [{v.cell}] {v.detail}" for v in violations)
        )
    return "\n\n".join(parts)


class CompanyResearcher:
    def __init__(self, searcher: Searcher, llm: LlmClient, max_results: int = 5) -> None:
        self._searcher = searcher
        self._llm = llm
        self._max_results = max_results

    def _collect(self, company: str, industry: str, year: int, focus: str) -> tuple[Hit, ...]:
        queries = build_queries(company, industry, year)
        if focus.strip():
            queries.append(f"{company} {focus.strip()}")

        seen: set[str] = set()
        hits: list[Hit] = []
        started = time.time()
        for query in queries:
            for hit in self._searcher.search(query)[: self._max_results]:
                if hit.url in seen:
                    continue
                seen.add(hit.url)
                hits.append(hit)
        log.info(
            "公司检索 %d 条查询，去重后 %d 篇，耗时 %.1f 秒",
            len(queries),
            len(hits),
            time.time() - started,
        )
        return tuple(hits)

    def research(
        self, company: str, industry: str, year: int = 2026, focus: str = ""
    ) -> CompanyLayer:
        hits = self._collect(company, industry, year, focus)
        if not hits:
            raise UnverifiableLayerError(f"「{company}」没有检索到任何材料，无法写公司部分")

        allowed_urls = {h.url for h in hits}
        violations: tuple[Violation, ...] = ()
        cells: tuple[Cell, ...] = ()

        # 三轮而不是两轮：公司层只有三格，一次调用几秒、几分钱，
        # 而「正文多写一个数」这种小错最容易在第二轮修好——顺手把上一轮
        # 对的地方改坏也是常有的事，多给一次机会比重跑整层便宜。
        for attempt in range(3):
            started = time.time()
            raw = self._llm.complete(
                system=COMPANY_SYSTEM,
                user=_render_user(company, industry, hits, violations),
            )
            log.info(
                "[公司] 第 %d 次调用，返回 %d 字符，耗时 %.1f 秒",
                attempt + 1,
                len(raw),
                time.time() - started,
            )
            cells, violations = prune_cells(parse_cells(raw), allowed_urls, required=COMPANY_CELLS)
            log.info("[公司] 第 %d 次校验，%d 处违规", attempt + 1, len(violations))
            for item in violations:
                log.info("  - [%s] %s", item.cell, item.detail)
            if not violations:
                break
        else:
            log.warning("[公司] 两轮校验都没过，降级问题格子：%d 处", len(violations))
            cells = degrade(cells, violations, BATCH)

        layer = CompanyLayer(company=company, industry=industry, cells=cells, hits=hits)
        if layer.fact_count == 0:
            raise UnverifiableLayerError(
                f"「{company}」的 {len(hits)} 篇材料没有一条能通过核对，"
                "公司部分无来源可依，不出结论"
            )
        return layer
