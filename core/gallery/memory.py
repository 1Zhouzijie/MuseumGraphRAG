"""Resolve references against stable order. Never store an earlier catalogue value as new evidence."""

import re

from conductor.interpret import FAM, GLOBAL, NUMBER, RELATED, UNSUPPORTED, VISUAL
from inquiry.plan import numerals
from navigator.router import BOTH_STRICT, Route
from studio.vision import INSPECT, SIMILAR

POSITION = re.compile(r"第\s*([零一二两三四五六七八九十\d]{1,3})\s*[项件个行条张幅位]")
OTHER = re.compile(r"(?:另一|剩下|其余|余下)(?:[一1]?[项件个行条张幅位])")


def picture(q):
    return bool(SIMILAR.search(q) or INSPECT.search(q) or "视觉标签" in q or "按画面标签" in q)


def resolve(frame, decision):
    if decision.mode in ("limit", "clarify"):
        return decision
    t = frame.text
    if decision.mode == "specialist":
        # A description is a lookup hint only when the requested deliverable is an identifier.
        if (
            frame.description
            and not frame.old
            and NUMBER.search(t)
            and not picture(t)
            and not any(p.search(t) for p in (GLOBAL, FAM, UNSUPPORTED, RELATED, VISUAL))
            and not re.search("署名|鉴定|真迹|亲笔|是谁|是否|真伪|证明|核实|估值", t)
        ):
            return Route("retrieval", decision.confidence, ["先用描述定位候选编号"], [])
        return decision
    if (
        frame.fresh
        or len(frame.old) < 2
        or len(frame.fields) != 1
        or frame.description
        or frame.conditional
        or frame.compare
        or frame.early
        or frame.shared
        or frame.path
        or frame.count is not None
        or BOTH_STRICT.search(t)
        or frame.ctx.get("tentative")
        or re.search("不必|不要|不需|取消|排除|之外|除外", t)
    ):
        return decision
    field = frame.fields[0]
    if field not in ("year", "medium", "type"):
        return decision
    positions = POSITION.findall(t)
    h = None
    if len(positions) == 1 and not OTHER.search(t):
        try:
            pos = numerals(positions[0])
        except ValueError:
            pos = None
        if not pos or pos > len(frame.old):
            return Route("clarify", 0, ["序号不在当前清单"], [])
        h = frame.old[pos - 1]
    elif not positions and OTHER.search(t) and len(frame.focus) == 1 and len(frame.old) == 2:
        h = next(v for v in frame.old if v not in frame.focus)
    if not h:
        return decision
    return Route("direct", 1, ["会话顺序与单字段明确"], [[field, h]])
