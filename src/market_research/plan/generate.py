"""从 JD 草案生成必答问题清单。

一次调用只干一件事：把「这份 JD 在问什么」变成 5~8 个必须回答的问题。
问题清单同时就是报告的目录 —— 不为报告另设一套结构。

职责引用用编号而不是原文：实测模型会自己概括职责，逐字匹配必然失败，
编号是唯一稳定的引用方式。
"""

from __future__ import annotations

from typing import Any

from ..jd.models import Draft, LlmClient
from ..jsonio import ModelOutputError, load_json_object
from .models import MAX_QUESTIONS, Mode, Plan, Question
from .templates import COVERAGE

SYSTEM_PROMPT = """你是投研报告的问题设计者。给定一份 JD 与它的结构化草案，
产出 5~8 条必答问题。

这些问题是报告的唯一目录：回答完，报告就成立；答不了的会标为「无公开信息」。

输出格式：
{
  "questions": [
    {"text": "问题本身，一句话，不超过 30 字", "driver_index": 1}
  ]
}

driver_index 填该问题所依据的职责编号，必须是输入里给出的编号；没有依据就填 0。
不要自己概括职责原文。

硬性规则：
1. 问题必须能被公开信息回答，问不到的内部数据不要出。
2. 至少 3 条问题要由 JD 的具体职责驱动，不能全是行业通识。
3. 每条问题指向一个可写完的段落，不要把两件事塞进一条。
4. 问题之间不许重复，不许把同一件事换个说法问两遍。
5. 不要输出 JSON 以外的任何文字。"""

RETRY_HINT = (
    "\n\n注意：上一次输出不是合法 JSON。"
    "请严格只输出 JSON 对象，字符串内不要出现未转义的引号或换行。"
)


def _render_input(draft: Draft) -> str:
    if draft.responsibilities:
        responsibilities = "\n".join(
            f"[{i}] {item}" for i, item in enumerate(draft.responsibilities, 1)
        )
    else:
        responsibilities = "（未读到）"
    requirements = "\n".join(f"- {item}" for item in draft.requirements) or "（未读到）"
    return (
        f"公司：{draft.company or '（未识别）'}\n"
        f"行业：{draft.industry or '（未识别）'}\n"
        f"岗位：{draft.position or '（未识别）'}\n\n"
        f"职责条目（编号是 driver_index 的取值依据）：\n{responsibilities}\n\n"
        f"任职要求：\n{requirements}"
    )


def _resolve_driver(raw: Any, responsibilities: tuple[str, ...]) -> str:
    """按编号还原职责原文。编号越界或不给编号，一律退成「通用」，不假装有依据。"""
    if isinstance(raw, bool) or not isinstance(raw, int):
        return "通用"
    if 1 <= raw <= len(responsibilities):
        return responsibilities[raw - 1]
    return "通用"


def _build_plan(draft: Draft, data: dict[str, Any]) -> Plan:
    items = data.get("questions")
    if not isinstance(items, list) or not items:
        raise ValueError("模型没有给出任何必答问题")

    questions: list[Question] = []
    for item in items[:MAX_QUESTIONS]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        questions.append(
            Question(
                text=text,
                driver=_resolve_driver(item.get("driver_index"), draft.responsibilities),
            )
        )

    if not questions:
        raise ValueError("模型给出的必答问题全部为空")

    mode: Mode = "定制版" if draft.position.strip() else "通用版"
    plan = Plan(
        company=draft.company,
        industry=draft.industry,
        questions=tuple(questions),
        modules=COVERAGE,
        mode=mode,
    )
    plan.validate()
    return plan


def generate_plan(draft: Draft, llm: LlmClient, retries: int = 1) -> Plan:
    """生成清单。模型偶尔吐非法 JSON，重试一次；仍失败就报错，不静默降级。"""
    base_user = _render_input(draft)
    last_error: ModelOutputError | None = None

    for attempt in range(retries + 1):
        user = base_user if attempt == 0 else base_user + RETRY_HINT
        raw = llm.complete(system=SYSTEM_PROMPT, user=user)
        try:
            data = load_json_object(raw)
        except ModelOutputError as err:
            last_error = err
            continue
        return _build_plan(draft, data)

    raise last_error if last_error is not None else ModelOutputError("模型未返回可用结果")
