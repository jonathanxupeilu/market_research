"""模型返回的 JSON 解析。

模型爱包代码块、爱加前言、爱在结尾补一句解释。这里做最宽进的处理，
只取第一个完整对象，避免每个调用点各写一遍。
"""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class ModelOutputError(ValueError):
    """模型没有按约定返回 JSON。"""


def load_json_object(raw: str) -> dict[str, Any]:
    cleaned = _FENCE.sub("", raw).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ModelOutputError(f"模型没有返回 JSON：{raw[:200]}")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as err:
        raise ModelOutputError(f"模型返回的 JSON 无法解析：{err}") from err
    if not isinstance(data, dict):
        raise ModelOutputError("模型返回的 JSON 不是对象")
    return data
