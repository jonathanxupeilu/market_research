"""信任不变量。

报告里只要有一个数字找不回来，整份的可信度就归零，而使用者无法逐条复核。
所以规则必须机器可判，且宁可误报也不放过。
"""

from __future__ import annotations

import re

from .models import REQUIRED_CELLS, Cell, Fact, IndustryLayer, Violation

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
YEAR = re.compile(r"^(?:19|20)\d{2}$")
STALE_AFTER_YEARS = 2


def numbers_in(text: str) -> list[str]:
    """抽出文本里的数字，逗号千分位归一。`1,200 亿元` 与 `1200 亿元` 视为同一个数。"""
    return [m.group(0).replace(",", "") for m in NUMBER.finditer(text)]


def data_numbers_in(text: str, *, skip_years: bool = False) -> list[str]:
    """只抽真正的数据，跳过型号。

    `NOMI 4.0`、`iPhone 15` 里的数字是产品名的一部分，不是待核对的数据。
    不排除它们，报告里每提一次产品型号都会被判成编造。

    skip_years 用于正文：年份是时间坐标，不是测量值。正文写「2025 年之前」
    不需要一条含 2025 的事实来背书；但 claim 是来源的转述，那里的年份必须
    来自引文，否则等于替来源补话。
    """
    out: list[str] = []
    for match in NUMBER.finditer(text):
        head = text[: match.start()].rstrip()
        if head and head[-1].isascii() and head[-1].isalpha():
            continue
        value = match.group(0).replace(",", "")
        if skip_years and YEAR.match(value):
            continue
        out.append(value)
    return out


def downgrade_stale(fact: Fact, current_year: int) -> bool:
    """规模、份额这类数字会随时间失效。

    满两年即降级：2024 年的份额，2026 年引用时已经跨了两个统计年度，
    再当作现状就是在误导读者。
    """
    if fact.year is None:
        return False
    return current_year - fact.year >= STALE_AFTER_YEARS


def _check_fact(fact: Fact, cell_name: str, allowed_urls: set[str]) -> list[Violation]:
    out: list[Violation] = []

    if fact.url not in allowed_urls:
        out.append(
            Violation(
                cell=cell_name,
                detail=f"来源链接不在本次检索结果里：{fact.url}（引文：{fact.quote[:40]}）",
            )
        )

    missing = [n for n in data_numbers_in(fact.claim) if n not in data_numbers_in(fact.quote)]
    if missing:
        out.append(
            Violation(
                cell=cell_name,
                detail=f"数字 {', '.join(missing)} 在引文里找不到（claim：{fact.claim[:40]}）",
            )
        )

    if not fact.quote.strip():
        out.append(Violation(cell=cell_name, detail="事实没有引文"))

    return out


def check_fact(fact: Fact, name: str, allowed_urls: set[str]) -> tuple[Violation, ...]:
    """单条事实的校验。给生命周期判据这类「不在格子里的事实」复用。"""
    return tuple(_check_fact(fact, name, allowed_urls))


def _check_cell(cell: Cell, allowed_urls: set[str]) -> list[Violation]:
    out: list[Violation] = []

    if cell.status == "有结论":
        if not cell.text.strip():
            out.append(Violation(cell=cell.name, detail="标为有结论，但正文为空"))
            return out

        if not cell.facts:
            if data_numbers_in(cell.text, skip_years=True):
                out.append(
                    Violation(
                        cell=cell.name,
                        detail=f"正文含数字但没有可用事实支撑：{cell.text[:40]}",
                    )
                )
            return out

        covered: set[str] = set()
        for fact in cell.facts:
            covered.update(data_numbers_in(fact.claim))

        uncovered = [n for n in data_numbers_in(cell.text, skip_years=True) if n not in covered]
        if uncovered:
            out.append(
                Violation(
                    cell=cell.name,
                    detail=(
                        f"正文里的数字 {', '.join(uncovered)} 没有对应事实（需补事实或删掉该数字）"
                    ),
                )
            )

        for fact in cell.facts:
            out.extend(_check_fact(fact, cell.name, allowed_urls))
        return out

    # 无公开信息 / 不适用：不许写结论，必须说清缺口。
    if cell.text.strip():
        out.append(
            Violation(
                cell=cell.name,
                detail=f"标注为{cell.status}，却写了正文内容：{cell.text[:40]}",
            )
        )
    elif not cell.note.strip():
        out.append(Violation(cell=cell.name, detail=f"标注为{cell.status}，但没说明缺什么"))
    if cell.facts:
        out.append(Violation(cell=cell.name, detail=f"标注为{cell.status}，却挂了事实"))
    return out


def validate_cells(
    cells: tuple[Cell, ...],
    allowed_urls: set[str],
    required: tuple[str, ...] = (),
) -> tuple[Violation, ...]:
    """校验给定的一组格子。required 里的格子必须都在，其余不检查。"""
    present = {c.name for c in cells}
    out: list[Violation] = [
        Violation(cell=name, detail=f"缺格：{name}") for name in required if name not in present
    ]
    for cell in cells:
        out.extend(_check_cell(cell, allowed_urls))
    return tuple(out)


def prune_cells(
    cells: tuple[Cell, ...],
    allowed_urls: set[str],
    required: tuple[str, ...] = (),
) -> tuple[tuple[Cell, ...], tuple[Violation, ...]]:
    """先丢坏事实，再判断整格是否还不成立。

    这一步是给降级分档次：一条事实的年份写错，不该让整节作废 ——
    实测里模型最常犯的就是「引文说第二季度，claim 写成 2026 年第二季度」，
    一刀切降级会让公司层只剩一格，报告看起来像没查。

    丢事实不会掩盖编造：正文里的数字如果失去支撑，这一格照样判违规、照样降级。
    """
    out: list[Cell] = []
    violations: list[Violation] = []

    present = {c.name for c in cells}
    violations.extend(
        Violation(cell=name, detail=f"缺格：{name}") for name in required if name not in present
    )

    for cell in cells:
        if cell.status != "有结论" or not cell.facts:
            violations.extend(_check_cell(cell, allowed_urls))
            out.append(cell)
            continue

        good: list[Fact] = []
        dropped: list[str] = []
        for fact in cell.facts:
            if _check_fact(fact, cell.name, allowed_urls):
                dropped.append(fact.claim[:40])
            else:
                good.append(fact)

        trimmed = Cell(
            name=cell.name, status=cell.status, text=cell.text, facts=tuple(good), note=cell.note
        )
        if len(good) == len(cell.facts):
            violations.extend(_check_cell(cell, allowed_urls))
            out.append(cell)
            continue

        covered: set[str] = set()
        for fact in good:
            covered.update(data_numbers_in(fact.claim))
        uncovered = [n for n in data_numbers_in(cell.text, skip_years=True) if n not in covered]
        if uncovered:
            violations.append(
                Violation(
                    cell=cell.name,
                    detail=(
                        f"删掉 {len(dropped)} 条无法核对的来源后，正文数字 "
                        f"{', '.join(uncovered)} 失去支撑"
                    ),
                )
            )
        out.append(trimmed)

    return tuple(out), tuple(violations)


def validate(layer: IndustryLayer, current_year: int = 2026) -> tuple[Violation, ...]:
    """全量校验。空元组表示可以出报告。

    数据过旧不算违规 —— 那是渲染层要打的「参考」标签，不是信任问题。
    """
    allowed_urls = {h.url for h in layer.hits}
    return validate_cells(layer.cells, allowed_urls, required=REQUIRED_CELLS)
