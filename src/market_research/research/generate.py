"""行业层生成。

流程固定：按格子出检索词 → 检索 → 分批调用模型填格 → 机器校验。
校验不过就把违规原因回灌重试该批；仍不过就中断，不交付。

**分批不是为了省钱，是为了不撞 token 上限。** 实测一次性产出 16 格会达到
9000 多字符，重试时 prompt 变长直接截断；拆成结构和画布两批后各占一半。

「5 分钟出报告」靠的正是这一层可缓存：同一行业的检索与判断只做一次。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

from ..jsonio import ModelOutputError, load_json_object
from .models import (
    CANVAS_CELLS,
    PORTER_CELLS,
    STRUCTURE_CELLS,
    Cell,
    Fact,
    Hit,
    IndustryLayer,
    Status,
    Violation,
)
from .search import Searcher
from .validate import prune_cells, validate

log = logging.getLogger(__name__)


class LlmClient(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class UnverifiableLayerError(RuntimeError):
    """材料撑不起这份报告，或模型反复编造。"""


def build_queries(industry: str, year: int) -> list[str]:
    """六条检索词，一条对应报告里必须回答的一类问题。

    数量卡在 6 条是有代价考量的：每多一条就多一份材料和一笔钱，
    而边际收益在第五条之后明显下降。
    """
    return [
        f"{industry} 市场规模 增速 {year}",
        f"{industry} 竞争格局 主要玩家 市场份额",
        f"{industry} 行业趋势 {year} 变化",
        f"{industry} 上游 供应商 成本结构",
        f"{industry} 下游 客户 渠道 议价能力",
        f"{industry} 商业模式 收入来源 盈利模式",
    ]


TRUST_RULES = """硬规则，违反任何一条这份报告就不能用：
1. 每条事实的 quote 必须逐字抄自材料原文，不许改写、不许概括、不许拼接两处。
2. claim 里的每个数字都必须在 quote 里逐字出现。写不出带数字的引文，就不要写数字。
3. url 必须原样取自材料，不许自己拼或凭印象写。
4. 材料没覆盖的格子，status 填「无公开信息」，note 写清缺什么、
   建议从哪补（如券商研报、招股书、公司公告）。
5. 该格子在这里无意义时，status 填「不适用」，note 说明理由。
6. 禁止「据估计」「约」「业内普遍认为」这类无来源表述。
7. status 为「无公开信息」或「不适用」时，text 必须为空，不许既免责又写内容。
8. text 只写结论，不要重复 quote 原文。
9. **text 里出现的每个数字，都必须原样出现在某条 fact 的 claim 里。**
   多写一个数字，整节就会被机器校验弃用 —— 宁可少一个数字，也不要让整节作废。
   不许自己推算，不许写「按节奏测算」「预计」这类补出来的数。
10. claim 不要自己补年份。引文说「第二季度」，claim 就写「第二季度」，
    不要写成「2026 年第二季度」—— 补上的年份在引文里找不到，这条事实就会被丢掉。
11. 正文尽量用上材料里的关键数字，每个数字会自动标注来源。但宁可少写，
    不要为了凑数字而拼凑。"""

CELL_FORMAT = """只输出 JSON，不要任何解释文字。格式：
{"cells":[{"name":"格子名","status":"有结论","text":"结论","facts":[{"claim":"一句话","url":"材料里的链接","quote":"原文片段","year":2025,"metric":"统计口径"}],"note":""}]}

name 只能取用户点名的那几个格子，拼写必须完全一致。"""

SYSTEM_PROMPT = (
    "你是产业分析师。只依据给定材料，填写用户指定的格子。\n\n" + TRUST_RULES + "\n\n" + CELL_FORMAT
)


def render_material(hits: tuple[Hit, ...]) -> str:
    return "\n\n".join(
        f"[{i}] {h.title}\nurl: {h.url}\n摘要: {h.content}" for i, h in enumerate(hits, start=1)
    )


@dataclass(frozen=True)
class Batch:
    """一批格子。分批的边界按「问题性质」切，不按数量切。"""

    label: str
    cells: tuple[str, ...]


BATCHES: tuple[Batch, ...] = (
    Batch(label="行业结构与竞争", cells=STRUCTURE_CELLS + PORTER_CELLS),
    Batch(label="商业模式", cells=CANVAS_CELLS),
)


def _render_user(
    industry: str,
    hits: tuple[Hit, ...],
    required: tuple[str, ...],
    violations: tuple[Violation, ...],
) -> str:
    parts = [
        f"行业：{industry}",
        "材料：",
        render_material(hits),
        "需要填的格子（只需填这些，不要填别的）：" + "、".join(required),
    ]
    if violations:
        parts.append(
            "上一轮产出有以下问题，逐条修掉，其余保持不变：\n"
            + "\n".join(f"- [{v.cell}] {v.detail}" for v in violations)
        )
    return "\n\n".join(parts)


def _as_status(value: Any) -> Status:
    if value == "有结论":
        return "有结论"
    if value == "不适用":
        return "不适用"
    return "无公开信息"


def _as_facts(raw: Any) -> tuple[Fact, ...]:
    if not isinstance(raw, list):
        return ()
    out: list[Fact] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim") or "").strip()
        url = str(item.get("url") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if not claim or not url:
            continue
        year_raw = item.get("year")
        out.append(
            Fact(
                claim=claim,
                url=url,
                quote=quote,
                year=int(year_raw)
                if isinstance(year_raw, int | str) and str(year_raw).isdigit()
                else None,
                metric=str(item.get("metric") or "").strip() or None,
                # 材料只可能是检索摘要。模型判断不了这一点 —— 它拿到的就是摘要，
                # 让它填等于让它猜，而这里猜错的代价是报告谎称自己有全文。
                is_summary=True,
            )
        )
    return tuple(out)


def parse_cells(raw: str) -> tuple[Cell, ...]:
    data = load_json_object(raw)
    cells_raw = data.get("cells")
    if not isinstance(cells_raw, list):
        raise ModelOutputError("模型没有返回 cells 数组")

    cells: list[Cell] = []
    for item in cells_raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        cells.append(
            Cell(
                name=name,
                status=_as_status(item.get("status")),
                text=str(item.get("text") or "").strip(),
                facts=_as_facts(item.get("facts")),
                note=str(item.get("note") or "").strip(),
            )
        )
    return tuple(cells)


def degrade(
    cells: tuple[Cell, ...], violations: tuple[Violation, ...], batch: Batch
) -> tuple[Cell, ...]:
    """把校验不过的格子降级成「无公开信息」，而不是让整份报告失败。

    使用者等了半分钟，因为一格里的一个数字对不上就什么都不给，是更差的体验。
    降级必须写出原因，否则就成了静默丢弃。
    """
    reason_of: dict[str, str] = {}
    for v in violations:
        reason_of.setdefault(v.cell, v.detail)

    out: list[Cell] = []
    for cell in cells:
        if cell.name in reason_of:
            # 违规原因写给日志，写给读者的话只说人话：这一节为什么空着。
            log.warning("[%s] 降级 %s：%s", batch.label, cell.name, reason_of[cell.name])
            out.append(
                Cell(
                    name=cell.name,
                    status="无公开信息",
                    note="本节未给结论：现有材料里的数字对不上原文，已整节弃用。",
                )
            )
        else:
            out.append(cell)

    present = {c.name for c in out}
    for name in batch.cells:
        if name not in present:
            out.append(Cell(name=name, status="无公开信息", note="模型没有返回这一格"))
    return tuple(out)


class IndustryResearcher:
    def __init__(self, searcher: Searcher, llm: LlmClient, max_results: int = 5) -> None:
        self._searcher = searcher
        self._llm = llm
        self._max_results = max_results

    def _collect(self, industry: str, year: int, focus: str) -> tuple[Hit, ...]:
        queries = build_queries(industry, year)
        if focus.strip():
            queries.append(f"{industry} {focus.strip()}")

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
            "检索 %d 条查询，去重后 %d 篇，耗时 %.1f 秒",
            len(queries),
            len(hits),
            time.time() - started,
        )
        return tuple(hits)

    def _run_batch(
        self,
        batch: Batch,
        industry: str,
        hits: tuple[Hit, ...],
        allowed_urls: set[str],
        system: str,
    ) -> tuple[Cell, ...]:
        violations: tuple[Violation, ...] = ()
        for attempt in range(2):
            started = time.time()
            raw = self._llm.complete(
                system=system,
                user=_render_user(industry, hits, batch.cells, violations),
            )
            log.info(
                "[%s] 第 %d 次调用，返回 %d 字符，耗时 %.1f 秒",
                batch.label,
                attempt + 1,
                len(raw),
                time.time() - started,
            )
            parsed = parse_cells(raw)
            cells, violations = prune_cells(parsed, allowed_urls, required=batch.cells)
            log.info("[%s] 第 %d 次校验，%d 处违规", batch.label, attempt + 1, len(violations))
            for item in violations:
                log.info("  - [%s] %s", item.cell, item.detail)
            if not violations:
                return cells

        log.warning("[%s] 两轮校验都没过，降级问题格子：%d 处", batch.label, len(violations))
        return degrade(cells, violations, batch)

    def research(self, industry: str, year: int = 2026, focus: str = "") -> IndustryLayer:
        hits = self._collect(industry, year, focus)
        if not hits:
            raise UnverifiableLayerError(f"「{industry}」没有检索到任何材料，无法出报告")

        allowed_urls = {h.url for h in hits}
        system = SYSTEM_PROMPT

        cells: list[Cell] = []
        for batch in BATCHES:
            cells.extend(self._run_batch(batch, industry, hits, allowed_urls, system))

        layer = IndustryLayer(industry=industry, cells=tuple(cells), hits=hits)
        leftovers = validate(layer)
        if leftovers:
            detail = "；".join(f"[{v.cell}] {v.detail}" for v in leftovers[:4])
            raise UnverifiableLayerError(f"合并后仍有问题：{detail}")
        if layer.fact_count == 0:
            raise UnverifiableLayerError(
                f"「{industry}」检索到了 {len(hits)} 篇材料，但没有一条能通过核对，"
                "这份报告没有任何可信来源"
            )
        return layer
