"""兜底模块的固定格子。

五力 5 格、画布 9 格，一个不多一个不少。用固定格子而不是自由发挥，
是为了让「不允许静默留白」这条规则**可以被检查** —— 有格子才数得清。
"""

from __future__ import annotations

from .models import Module

PORTER: tuple[Module, ...] = (
    Module("现有竞争者", "五力"),
    Module("潜在进入者", "五力"),
    Module("替代品威胁", "五力"),
    Module("供应商议价", "五力"),
    Module("买方议价", "五力"),
)

CANVAS: tuple[Module, ...] = (
    Module("客户细分", "画布"),
    Module("价值主张", "画布"),
    Module("渠道", "画布"),
    Module("客户关系", "画布"),
    Module("收入来源", "画布"),
    Module("核心资源", "画布"),
    Module("关键业务", "画布"),
    Module("重要合作", "画布"),
    Module("成本结构", "画布"),
)

COVERAGE: tuple[Module, ...] = PORTER + CANVAS
