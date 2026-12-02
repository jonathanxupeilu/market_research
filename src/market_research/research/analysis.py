"""两个再分析视图：行业生命周期定位、价值链三段。

它们和「判断层」的区别：判断层是观点（一条数字都不许有），这里不是。
生命周期要下结论「现在处在成长期」，这个结论必须站得住 —— 所以每条判据
都得挂回行业层已经核过的原句，价值链的每个节点名都得能在材料原文里找到。
换句话说，这里只做**重新组织**，不做**新增断言**。

为什么值得多跑两次模型：报告里最有信息量的两句话是「现在处在哪一段」和
「所以研发该往哪挪」。这两句没法从 16 个格子里直接读出来，但也不该凭空写。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from ..jsonio import ModelOutputError, load_json_object
from .generate import LlmClient
from .models import (
    STAGES,
    ChainAnalysis,
    ChainTier,
    Concentration,
    Fact,
    Hit,
    IndustryAnalysis,
    IndustryLayer,
    RdAction,
    StageAnalysis,
    StageSignal,
)
from .search import Searcher, SearchError
from .validate import check_fact, data_numbers_in

log = logging.getLogger(__name__)

LAYERS = ("范围层", "结构层", "框架层", "表现层")

STAGE_ALIAS: dict[str, str] = {
    "初创期": "导入期",
    "起步期": "导入期",
    "萌芽期": "导入期",
    "高速成长期": "成长期",
    "快速成长期": "成长期",
    "成长阶段": "成长期",
    "成长": "成长期",
    "成熟阶段": "成熟期",
    "饱和期": "成熟期",
    "成熟": "成熟期",
    "衰退阶段": "衰退期",
    "衰退": "衰退期",
    "无法判定": "无法判定",
}

MAX_SIGNALS = 3
MAX_ACTIONS = 3
MAX_EVIDENCE = 3

CONCENTRATION_QUERIES: tuple[str, ...] = (
    "{industry} 行业集中度 CR4 CR8 市场份额",
    "中国 {industry} CR3 CR5 CR10 份额",
)
"""集中度单独查。

行业层的通用检索几乎不出 CR4 —— 这个词只在研报和招股书里出现，
而且用的是「新能源乘用车」这种行业口径，不是我们自己起的名字。
查两次是为了覆盖两种叫法，命中后按「CRn 后面跟着百分数」筛，
只留真正给出数值的材料。
"""

CR_DATA = re.compile(r"CR\s?(?:3|4|5|8|10)\s*[（(：:]?\s*\d+(?:\.\d+)?\s*%")


SYSTEM_STAGE = """你是产业分析师。材料是一个行业的已核实结论，每条结论后面挂着来源链接与原句。

任务：用产业生命周期理论判断这个行业现在处在哪一段，并说明产品研发该怎么应对。

四段只有这四个，不许自创，不许写「成长期后期」这种混合说法：
- 导入期：技术路线未定，用户少，玩家少，都在烧钱验证需求。
- 成长期：需求快速放量，渗透率快速抬升，玩家涌入，价格开始下探，标准尚未固化。
- 成熟期：增速放缓，渗透率接近上限，份额向头部集中，竞争转向成本与效率。
- 衰退期：需求总量下降，被替代品挤出。

输出三样东西：

一、stage：上面四个之一。reason：一句话说为什么是这一段。

二、signals：3 条判据，每条写「看到了什么」。
   name 取一个短词：渗透率 / 增速 / 玩家数量 / 价格 / 集中度 / 技术迭代 / 替代品。
   name 写「集中度」时，text 里要说 CR4 或 CR8 的具体数值（前四/前八家合计份额），
   只说「向头部集中」不算判据。
   text 一句话，不重复 name。
   url 和 quote 必须逐字取自材料：url 原样照抄，quote 原句照抄，不许改写、不许拼接。
   text 里如果写了数字，那个数字必须在 quote 里逐字出现；写不出就删掉数字。
   三条判据要来自不同角度，不要三条都在说同一件事。

三、actions：3 条产品研发应对，回答「现在这个阶段，研发资源该往哪挪」。
   layer 只能取：范围层 / 结构层 / 框架层 / 表现层。不写战略层 —— 阶段判断本身就是战略。
   action 一句话说做什么，要具体到改哪个东西；
   why 一句话说为什么是现在，必须扣住这个阶段的特征。
   **action 和 why 里不许出现任何数字**（包括年份、百分比、金额、数量）。
   反例：× 优先做高速领航辅助，覆盖 210 个城市
   正例：√ 范围层｜把研发范围从「堆功能」收到「把一条高频路线做到可靠」

四、concentration：市场集中度，**必须用 CR 口径**，不许用「向头部集中」这种定性话。
   metric 只能取：CR3 / CR4 / CR5 / CR8 / CR10（CRn = 前 n 家企业合计市场份额）。
   value 带百分号，如 "62.3%"；scope 写清哪个市场、哪一年、按什么排。
   url 与 quote 照抄材料原句，quote 里必须出现 value 这个数。
   材料只说了「份额向头部集中」「寡头格局」而没给前 n 家合计份额时，这一项输出 null。
   **不要自己把几家的份额加起来算 CR4** —— 口径不同，加起来是错的。

只输出 JSON，不要解释文字：
{"stage":"成长期","reason":"...",
 "signals":[{"name":"渗透率","text":"...","url":"...","quote":"..."}],
 "actions":[{"layer":"范围层","action":"...","why":"..."}],
 "concentration":{"metric":"CR4","value":"62.3%",
                  "scope":"中国智能电动车市场 2025 年按销量","url":"...","quote":"..."}}"""


SYSTEM_CHAIN = """你是产业分析师。材料是一个行业的已核实结论，每条挂着来源与原句。

任务：把这个行业的价值链拆成三段，画得出来。

1. tiers 固定三段，name 只能依次是：上游 / 中游 / 下游。
2. 每段 2-4 个 nodes。node 是这一环的具体东西（如 动力电池、车规芯片、整车、补能网络），
   每个 node 不超过 8 个字。
   **nodes 必须能在材料原文里找到这个词或它的连续片段，不许自己发明行业名词。**
   材料里没有的说法一律不要，宁可少给一个。
3. 每段 role 一句话：这一段在赚什么钱、承担什么风险。
4. 一律不许出现数字。

只输出 JSON：
{"tiers":[{"name":"上游","role":"...","nodes":["...","..."]},{"name":"中游","role":"...","nodes":["..."]},{"name":"下游","role":"...","nodes":["..."]}]}"""

CHAIN_ORDER = {"上游": 0, "中游": 1, "下游": 2}


def _material(layer: IndustryLayer, names: tuple[str, ...]) -> str:
    """只喂相关格子的结论与引文。塞进全部 16 格会让模型抓不住重点。"""
    parts: list[str] = []
    for cell in layer.cells:
        if names and cell.name not in names:
            continue
        if cell.status != "有结论":
            continue
        lines = [f"【{cell.name}】{cell.text}"]
        for fact in cell.facts:
            lines.append(f"  · {fact.claim}\n    url: {fact.url}\n    原文：{fact.quote}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _search_concentration(layer: IndustryLayer, searcher: Searcher | None) -> tuple[Hit, ...]:
    """补一次集中度检索。失败就当没有，不影响阶段判断。"""
    if searcher is None:
        return ()
    seen: dict[str, Hit] = {}
    for template in CONCENTRATION_QUERIES:
        if len(seen) >= MAX_EVIDENCE:
            break
        try:
            hits = searcher.search(template.format(industry=layer.industry))
        except SearchError as err:
            log.info("[集中度] 补充检索失败：%s", err)
            continue
        for hit in hits:
            if not CR_DATA.search(hit.content):
                continue
            seen.setdefault(hit.url, hit)
            if len(seen) >= MAX_EVIDENCE:
                break
    return tuple(seen.values())


def _evidence_material(hits: tuple[Hit, ...]) -> str:
    if not hits:
        return ""
    lines = ["【集中度补充材料】"]
    for hit in hits:
        lines.append(f"· {hit.title}\n  url: {hit.url}\n  摘要：{hit.content[:600]}")
    return "\n".join(lines)


def _blob(layer: IndustryLayer) -> str:
    """做节点名比对用的原文全集。"""
    chunks = [h.content for h in layer.hits]
    for cell in layer.cells:
        chunks.append(cell.text)
        chunks.extend(f.quote for f in cell.facts)
    return "".join(chunks).replace(" ", "").replace("\n", "")


def _normalize_stage(raw: str) -> str:
    text = raw.strip()
    if text in STAGES:
        return text
    return STAGE_ALIAS.get(text, "")


def _as_int(raw: object) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


def _signals(data: dict[str, Any], allowed: set[str]) -> tuple[StageSignal, ...]:
    out: list[StageSignal] = []
    for item in data.get("signals") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        url = str(item.get("url") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if not text or not url or not quote:
            continue
        fact = Fact(
            claim=text,
            url=url,
            quote=quote,
            year=_as_int(item.get("year")),
            is_summary=True,
        )
        problems = check_fact(fact, "生命周期", allowed)
        if problems:
            log.info("[生命周期] 判据作废：%s（%s）", text[:28], problems[0].detail)
            continue
        label = str(item.get("name") or "").strip() or "判据"
        out.append(StageSignal(name=label, text=text, fact=fact))
    return tuple(out[:MAX_SIGNALS])


CR_METRICS: tuple[str, ...] = ("CR3", "CR4", "CR5", "CR8", "CR10")
CONCENTRATION_RE = re.compile(r"CR\s?(3|4|5|8|10)", re.IGNORECASE)
PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def _concentration(data: dict[str, Any], allowed: set[str]) -> Concentration | None:
    """把「集中度」落成 CR4 / CR8 这类可对比的口径。

    三条都过不了就不写这一项：metric 必须是 CRn，value 必须是百分数，
    而且那个数字得在引文里找得到。给不出就留空 —— 编一个 CR4 比不写更糟，
    因为读者会拿它跟别的行业比。
    """
    item = data.get("concentration")
    if not isinstance(item, dict):
        return None
    metric = str(item.get("metric") or "").strip().upper().replace(" ", "")
    if metric not in CR_METRICS:
        # 模型有时写成「前四家」而漏了 CRn，从不许通过：口径必须显式。
        log.info("[生命周期] 集中度口径不规范，已丢弃：%s", metric or "空")
        return None
    value = str(item.get("value") or "").strip()
    match = PERCENT_RE.search(value)
    if match is None:
        log.info("[生命周期] 集中度缺百分数，已丢弃：%s", value or "空")
        return None
    number = match.group(1)
    url = str(item.get("url") or "").strip()
    quote = str(item.get("quote") or "").strip()
    if not url or not quote or number not in quote.replace(",", ""):
        log.info("[生命周期] 集中度数字在引文里找不到，已丢弃：%s", number)
        return None
    # 不套 check_fact：它会去 claim 里抽数字，而「CR4」的 4 会被当成数据，
    # 引文写「前四家企业合计 62.3%」时就误判。这里只认 url 与那个百分数。
    if url not in allowed:
        log.info("[生命周期] 集中度来源不在材料内，已丢弃")
        return None
    scope = str(item.get("scope") or "").strip()
    # 年份从引文里取，取不到再用口径里的。集中度是慢变量，但两年就该标「仅作参考」。
    year_match = re.search(r"(20\d{2})\s*年", quote) or re.search(r"(20\d{2})", scope)
    fact = Fact(
        claim=f"{metric} {number}%" + (f"（{scope}）" if scope else ""),
        url=url,
        quote=quote,
        year=int(year_match.group(1)) if year_match else None,
        is_summary=True,
    )
    return Concentration(metric=metric, value=f"{number}%", scope=scope, fact=fact)


def _actions(data: dict[str, Any]) -> tuple[RdAction, ...]:
    out: list[RdAction] = []
    for item in data.get("actions") or []:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action") or "").strip()
        why = str(item.get("why") or "").strip()
        if not action or not why:
            continue
        bad = data_numbers_in(action) or data_numbers_in(why)
        if bad:
            # 应对策略是观点，带数字就会被当成事实核对，而这里没有出处。
            log.warning("[生命周期] 研发应对含数字，已丢弃：%s", action[:30])
            continue
        layer_name = str(item.get("layer") or "").strip()
        out.append(
            RdAction(
                layer=layer_name if layer_name in LAYERS else "",
                action=action,
                why=why,
            )
        )
    return tuple(out[:MAX_ACTIONS])


def analyze_stage(
    layer: IndustryLayer,
    llm: LlmClient,
    focus: str = "",
    searcher: Searcher | None = None,
) -> StageAnalysis:
    evidence = _search_concentration(layer, searcher)
    allowed = {h.url for h in layer.hits} | {h.url for h in evidence}
    material = _material(
        layer, ("行业趋势", "上下游", "同业竞争强度", "替代品威胁", "新进入者威胁")
    )
    if not material:
        return StageAnalysis(stage="无法判定", note="行业层没有可用结论，无法判断阶段。")
    material += "\n\n" + _evidence_material(evidence)
    material = material.strip()

    user = f"行业：{layer.industry}\n\n材料：\n{material}"
    if focus.strip():
        user += f"\n\n额外关注点（判断阶段时一并考虑）：{focus.strip()}"

    last: StageAnalysis | None = None
    for attempt in range(3):
        raw = llm.complete(system=SYSTEM_STAGE, user=user)
        try:
            data = load_json_object(raw)
        except ModelOutputError as err:
            log.info("[生命周期] 第 %d 次解析失败：%s", attempt + 1, err)
            user += "\n\n上一轮没有返回合法 JSON。只输出一个 JSON 对象。"
            continue

        stage = _normalize_stage(str(data.get("stage") or ""))
        reason = str(data.get("reason") or "").strip()
        if data_numbers_in(reason, skip_years=True):
            # reason 是观点，正文数字没法逐条核对，宁可不写。
            reason = ""
        got = StageAnalysis(
            stage=stage or "无法判定",
            reason=reason,
            signals=_signals(data, allowed),
            actions=_actions(data),
            concentration=_concentration(data, allowed),
            evidence=evidence,
        )
        if got.judged and len(got.signals) >= 2:
            return got

        log.info(
            "[生命周期] 第 %d 次不合格：stage=%s，有效判据 %d 条",
            attempt + 1,
            stage or "空",
            len(got.signals),
        )
        last = got
        problems: list[str] = []
        if not stage:
            problems.append("stage 必须是 导入期/成长期/成熟期/衰退期 之一")
        if len(got.signals) < 2:
            problems.append(
                "至少 2 条判据的 url 与 quote 要原样取自材料，且 text 里的数字要在 quote 里"
            )
        user += "\n\n上一轮产出有以下问题，改正后重出：\n- " + "\n- ".join(problems)

    # 三次都没给出「有阶段、有判据」的组合，就承认判不了。
    # 只给一个阶段名、拿不出两条判据，那不叫结论，那叫猜。
    if last is not None and last.judged and len(last.signals) >= 2:
        return last
    return StageAnalysis(
        stage="无法判定",
        reason="",
        signals=last.signals if last else (),
        actions=last.actions if last else (),
        concentration=last.concentration if last else None,
        note="材料不足以判定阶段：缺渗透率、增速或玩家数量的连续数据。",
    )


def _chain_tiers(data: dict[str, Any], blob: str) -> tuple[ChainTier, ...]:
    tiers: list[ChainTier] = []
    for item in data.get("tiers") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if name not in CHAIN_ORDER:
            continue
        nodes: list[str] = []
        for raw in item.get("nodes") or []:
            node = str(raw).strip()
            if not node or len(node) > 10:
                continue
            if node.replace(" ", "") not in blob:
                # 材料里找不到这个词，说明是模型自己补的行业名词。
                log.info("[价值链] 节点无出处，已丢弃：%s", node)
                continue
            if node not in nodes:
                nodes.append(node)
        if not nodes:
            continue
        role = str(item.get("role") or "").strip()
        if data_numbers_in(role):
            role = ""
        tiers.append(ChainTier(name=name, role=role, nodes=tuple(nodes[:4])))
    tiers.sort(key=lambda t: CHAIN_ORDER[t.name])
    return tuple(tiers)


def analyze_chain(layer: IndustryLayer, llm: LlmClient) -> ChainAnalysis:
    material = _material(
        layer, ("上下游", "供应商议价能力", "购买者议价能力", "成本结构", "渠道通路")
    )
    if not material:
        return ChainAnalysis()

    user = f"行业：{layer.industry}\n\n材料：\n{material}"
    blob = _blob(layer)

    best = ChainAnalysis()
    for attempt in range(3):
        raw = llm.complete(system=SYSTEM_CHAIN, user=user)
        try:
            data = load_json_object(raw)
        except ModelOutputError as err:
            log.info("[价值链] 第 %d 次解析失败：%s", attempt + 1, err)
            user += "\n\n上一轮没有返回合法 JSON。只输出一个 JSON 对象。"
            continue
        got = ChainAnalysis(tiers=_chain_tiers(data, blob))
        if got.complete:
            return got
        log.info("[价值链] 第 %d 次不合格：拿到 %d 段", attempt + 1, len(got.tiers))
        if len(got.tiers) > len(best.tiers):
            best = got
        missing = [n for n in ("上游", "中游", "下游") if n not in {t.name for t in got.tiers}]
        user += (
            "\n\n上一轮产出有以下问题，改正后重出：\n- 缺这几段或这几段没有任何有出处的节点："
            + "、".join(missing)
            + "\n- 节点名必须是材料原文里出现过的词，不许自己造"
        )

    # 只有两段的价值链画出来是断的，不如不画：渲染层会退回纯文字。
    return best if best.complete else ChainAnalysis()


def analyze(
    layer: IndustryLayer,
    llm: LlmClient,
    focus: str = "",
    searcher: Searcher | None = None,
) -> IndustryAnalysis:
    return IndustryAnalysis(
        stage=analyze_stage(layer, llm, focus=focus, searcher=searcher),
        chain=analyze_chain(layer, llm),
    )
