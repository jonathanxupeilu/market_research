"""把两层结论收成两条叙事：一页精华的三条判断，和优化建议。

区别很重要：格子里的文字是「事实的结论」，必须带来源；这里的两段是
**观点**——所以规则反过来，一条数字都不许出现。

理由：判断一旦带上数字，读者就会把它当事实去核对，而这些数字没有独立来源，
只是从别处搬来的。删掉数字，观点反而更难反驳。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from hashlib import sha1
from pathlib import Path

from ..jsonio import load_json_object
from .cache import _parse_date, _safe_name
from .generate import LlmClient
from .models import Cell, CompanyLayer, FinanceLayer, IndustryLayer, Synthesis
from .validate import data_numbers_in

log = logging.getLogger(__name__)
LAYERS = ("战略层", "范围层", "结构层", "框架层", "表现层")


def _short_hash(text: str) -> str:
    """focus 可能是整段职责原文，压成 8 位十六进制才适合做文件名。"""
    return sha1(text.strip().encode("utf-8")).hexdigest()[:8]

SYSTEM = """你是给招聘官写判断的产品分析师。材料是已经核对过来源的结论，你只做两件事。

一、三条判断。读完全部材料，回答「所以呢」—— 这个行业/这家公司最值得说清的三件事。
   不是复述材料，是给出取舍：什么在变、谁受影响、这家公司该担心什么。
   每条不超过 45 字，要能独立看懂。

二、三条优化建议。以这家公司自己的产品为对象，指出它该改什么、为什么。
   每条以括号标注它属于哪一层，层名只能取：战略层、范围层、结构层、框架层、表现层。
   每条不超过 60 字，必须具体到"改哪个东西"，不许写「加强」「提升」「打造闭环」
   「优化体验」这类谁都能说的话。
   **建议要扣住财务现实**：材料里给了财务数字，说明公司现在是「还在亏」「毛利在修」
   还是「杠杆偏高」。建议要说清这么做对财务的影响方向（降本、提毛利、还是先换规模），
   但不许把数字写进建议里。

两条硬规则：
1. **一条数字都不许出现。** 不许写百分比、金额、年份、数量。
   材料里那些数字是给你看懂用的，不是给你搬进观点的 —— 搬进来读者就会去核对，
   而这里没有可核对的出处。看到「210 个地级市」，写「大量下沉城市」；
   看到「46.9%」，写「高速增长」。
2. 材料里没有依据的判断，不要写。宁可只给两条，也不要凑第三条。

反例（会被机器丢弃）：
× （战略层）把换电站新增计划与 210 个地级市渠道下沉绑定排序
正例（留下）：
√ （战略层）把建站节奏与渠道下沉顺序绑定，先铺已开城的城市，避免重资产先于需求

只输出 JSON，不要任何解释文字：
{"highlights":["判断一","判断二","判断三"],"suggestions":["（结构层）建议一","（范围层）建议二"]}"""

MAX_ITEMS = 3


def _render(
    layer: IndustryLayer, company: CompanyLayer, finance: FinanceLayer | None = None
) -> str:
    def block(name: str, cells: tuple[Cell, ...]) -> str:
        lines = [f"【{name}】"]
        for cell in cells:
            if cell.status != "有结论":
                continue
            lines.append(f"- {cell.name}：{cell.text}")
            for fact in cell.facts:
                lines.append(f"    · {fact.claim}")
        return "\n".join(lines) if len(lines) > 1 else ""

    parts = [
        block(f"行业层 · {layer.industry}", layer.cells),
        block(f"公司层 · {company.company}", company.cells),
        _finance_block(finance),
    ]
    return "\n\n".join(p for p in parts if p)


def _finance_block(finance: FinanceLayer | None) -> str:
    """财务单独成块：建议要落在钱上，只给行业和公司结论是不够的。"""
    if finance is None or not finance.ok:
        return ""
    lines = [f"【财务 · {finance.security.name}（{finance.security.market}）】"]
    lines.extend(f"- {r}" for r in finance.readings)
    return "\n".join(lines)


def _clean(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        nums = data_numbers_in(text)
        if nums:
            # 观点里出现数字，直接丢这一条。不值得为它重跑一次模型：
            # 重跑大概率还是在别处塞一个数字进来。
            log.warning("判断/建议含数字，已丢弃：%s（%s）", text[:30], ", ".join(nums))
            continue
        out.append(text)
    return tuple(out[:MAX_ITEMS])


def synthesize(
    layer: IndustryLayer,
    company: CompanyLayer,
    llm: LlmClient,
    focus: str = "",
    finance: FinanceLayer | None = None,
) -> Synthesis:
    material = _render(layer, company, finance)
    if not material:
        return Synthesis()

    user = material
    if focus.strip():
        user += f"\n\n额外关注点（写建议时优先回应）：{focus.strip()}"

    raw = llm.complete(system=SYSTEM, user=user)
    data = load_json_object(raw)
    return Synthesis(
        highlights=_clean(data.get("highlights")),
        suggestions=_clean(data.get("suggestions")),
    )


@dataclass
class SynthesisCache:
    """判断层的缓存。

    这层最贵也最没性价比的部分是等待：行业层和公司层命中缓存后，
    剩下唯一要等的就是这一次调用。缓存住它，改个标题、调个版式就能零成本重渲染。
    """

    root: Path
    ttl_days: int = 14

    def path_for(self, company: str, industry: str, focus: str = "") -> Path:
        """缓存键里带上 focus（即这份 JD 的职责方向）。

        只按公司 + 行业存，换一份 JD 还会拿回上一条建议 —— 而这三条建议正是
        「定制版」唯一值钱的地方。focus 为空时不加后缀，老的缓存继续能用。
        """
        tail = f"-{_short_hash(focus)}" if focus.strip() else ""
        return self.root / f"{_safe_name(company)}-{_safe_name(industry)}{tail}.json"

    def load(
        self, company: str, industry: str, focus: str = "", today: date | None = None
    ) -> Synthesis | None:
        path = self.path_for(company, industry, focus)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        saved_at = _parse_date(data.get("saved_at"))
        if saved_at is None or ((today or date.today()) - saved_at).days > self.ttl_days:
            return None
        try:
            return Synthesis(
                highlights=tuple(str(x) for x in data.get("highlights") or []),
                suggestions=tuple(str(x) for x in data.get("suggestions") or []),
            )
        except (TypeError, ValueError):
            return None

    def save(
        self,
        company: str,
        industry: str,
        result: Synthesis,
        focus: str = "",
        today: date | None = None,
    ) -> None:
        path = self.path_for(company, industry, focus)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": (today or date.today()).isoformat(),
            "highlights": list(result.highlights),
            "suggestions": list(result.suggestions),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
