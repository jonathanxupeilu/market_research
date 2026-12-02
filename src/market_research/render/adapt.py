"""把行业层转成报告小节。

格子名就是小节名：五力、画布本来就是报告的一节，不需要再发明一套章节名，
否则「16 格」和「七段」两套结构迟早对不上。
"""

from __future__ import annotations

from ..research.models import REQUIRED_CELLS, IndustryLayer
from .models import FactView, Section

SUBTITLE_OF: dict[str, str] = {
    "行业趋势": "这个行业正在往哪走",
    "上下游": "谁受制于谁",
    "供应商议价能力": "上游能不能涨价",
    "购买者议价能力": "下游能不能压价",
    "新进入者威胁": "门外还有谁进来",
    "替代品威胁": "被什么替代",
    "同业竞争强度": "里面有多挤",
    "客户细分": "钱从谁身上来",
    "价值主张": "他们为什么买",
    "渠道通路": "怎么送到客户手上",
    "客户关系": "一次交易还是长期关系",
    "收入来源": "靠什么收钱",
    "核心资源": "什么最难复制",
    "关键业务": "必须自己做好的事",
    "关键合作方": "离不开谁",
    "成本结构": "钱花在哪",
}


def sections_from_industry(layer: IndustryLayer) -> tuple[Section, ...]:
    titles = {h.url: h.title for h in layer.hits}
    order = {name: i for i, name in enumerate(REQUIRED_CELLS)}

    sections: list[Section] = []
    for i, cell in enumerate(layer.cells, start=1):
        facts = tuple(
            FactView(
                claim=f.claim,
                url=f.url,
                quote=f.quote,
                source_title=titles.get(f.url, f.url),
                year=f.year,
                metric=f.metric,
                is_summary=f.is_summary,
            )
            for f in cell.facts
        )
        sections.append(
            Section(
                key=f"cell-{i}",
                title=cell.name,
                status=cell.status,
                body=cell.text,
                facts=facts,
                note=cell.note,
                subtitle=SUBTITLE_OF.get(cell.name, ""),
            )
        )

    sections.sort(key=lambda s: order.get(s.title, len(order)))
    return tuple(sections)
