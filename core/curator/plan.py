"""Produce a single typed plan. Only hard scope violations can block an otherwise executable plan."""

import re

from conductor.autonomous import READER, Invalid, validate

from .state import Plan

PLANNER = (
    READER
    + """
计划的每个动作要能指向原问中的请求。先区分三类信息：查找对象的线索、控制是否执行的条件、要实际交付的内容。前两类不能再成为输出。
核实原始字面值需保持声称的数字或引文。先读完整句再决定是否另列实际字段。同一对象下的必答目标与条件目标并存时，请拆开表达。以原文的相对先后方向为准。
若有清晰的替代条件，使用 fallback，绝不把两个分支当并列请求。用来找对象的摘录只有在问题确实要求核对出处时才回答栏目。
仅当需要按描述寻找候选记录时使用 d，明确的馆藏号优先。上文顺序与本轮使用的对象可以不同。不要因为证据可能为空而擅自修改目标。"""
)


def local_plan(frame):
    # Frozen, offline-only extraction. It never vetoes or replaces an executable semantic plan.
    from navigator.repair import contract

    candidate = contract(frame)
    if candidate:
        return Plan.from_checked(candidate)


def parse(frame, raw):
    try:
        p = Plan.from_checked(validate(frame, raw))
        if any(len({frame.bound.get(h, h) for h in g.handles}) < len(g.handles) for g in p.goals):
            raise Invalid("关系的两个端点必须不同")
        if any(g.op == "bridge" for g in p.goals) and not frame.path:
            raise Invalid("没有请求路径分析")
        if "d" in p.lookups and not frame.description:
            raise Invalid("无法把普通问题当作作品描述")
        if (
            any(g.op == "count" for g in p.goals)
            and frame.count is not None
            and p.claims.get("count") != frame.count
        ):
            raise Invalid("数量断言与原文不符")
        if any(g.op == "origin" for g in p.goals) and not frame.quotes:
            raise Invalid("栏目核实缺少原文")
        if (
            frame.old
            and not frame.fresh
            and not frame.explicit_focus
            and len(frame.scope) > 1
            and not frame.focus
        ):
            if len(p.goals) == 1 and len(p.goals[0].handles) == 1:
                raise Invalid("上下文无法唯一确定对象")
        return p, ""
    except Invalid as error:
        return None, str(error)
    except (AttributeError, IndexError, TypeError, KeyError, ValueError):
        return None, "请检查代号、操作和输出结构"


def concerns(frame, plan):
    """Cue conflicts request a second reading, never confer authority to add a goal."""
    t = frame.text
    ops = {g.op for g in plan.goals}
    problems = []
    if frame.quotes and not set(frame.quotes).issubset(plan.lookups) and "matches" not in ops:
        problems.append("检查未使用的原文是作品线索还是待核值")
    if frame.matches and "matches" not in ops:
        problems.append("是否需要核对字面值")
    if (
        frame.explicit_focus
        and len(frame.fields) <= 1
        and any(h not in frame.target() for g in plan.goals for h in g.handles)
    ):
        problems.append("查看是否只问了特定对象")
    if (
        not any(g.otherwise for g in plan.goals)
        and frame.conditional
        and len(ops) > 1
        and ops & {"shows", "joint"}
    ):
        problems.append("核对哪些是条件备用项，哪些始终必答")
    if (
        frame.origin
        and "origin" not in ops
        and frame.column
        and re.search(r"栏|字段|出处|是否来自|是否出自", t)
    ):
        problems.append("核对是否有明确的栏目断言")
    if (
        "matches" in ops
        and "medium" not in ops
        and re.search(r"照[录抄]|原[词文]|实际[用写]|给出.{0,3}原", t)
    ):
        problems.append("是否要求另列实际原词")
    return problems


SEARCH_HINT = """\n若需要按原文定位，在顶层附带 retrieval 映射，键为各定位引文代号。值只能填 literal（逐字比对）、blend（词法和语义联合，保留逐字核对）。清晰完整的摘录可选 literal，短语或多语言线索优先 blend。不把待核词当检索目标。"""


def authorize_search(run, raw):
    proposals = raw.get("retrieval", {})
    for h in run.plan.lookups:
        if h == "d":
            continue
        choice = proposals.get(h) if isinstance(proposals, dict) else None
        options = ["blend", "literal"]
        by = "model" if run.adaptive and choice in options else "rule"
        run.strategies[h] = choice if by == "model" else options[0]
        run.log["decisions"].append(
            dict(
                allowed=options,
                chosen=run.strategies[h],
                by=by,
                default=options[0],
                slot=h,
                after=0,
                observation="引文定位",
                stage="semantic_tool",
            )
        )


def protects_existing(frame, plan, revised):
    """Do not sacrifice a previously bound unrelated goal or change the search subjects."""
    if not plan:
        return True
    if plan.order != revised.order or any(
        revised.claims.get(k) != v for k, v in plan.claims.items()
    ):
        return False
    allowed = {(op, g.handles) for g in plan.goals for op in (g.op, g.otherwise) if op}
    # A clarification can restore an explicitly requested quotation or source. It cannot append arbitrary fields.
    for g in plan.goals:
        if g.op == "matches":
            allowed.add(("medium", g.handles))
        if g.op == "medium" and frame.matches:
            allowed.add(("matches", g.handles))
        if g.op == "number" and frame.origin:
            allowed.add(("origin", g.handles))
    roles = {(op, g.handles) for g in revised.goals for op in (g.op, g.otherwise) if op}
    if not roles <= allowed:
        return False
    for goal in plan.goals:
        if goal.otherwise and goal not in revised.goals:
            return False
        if (goal.op, goal.handles) not in roles:
            return False
    return True


def decide(run):
    f = run.frame
    if run.route.mode == "direct":
        run.plan = Plan.from_checked(validate(f, {"jobs": run.route.jobs}))
        run.note("direct", result="明示对象与单一字段")
        return
    data = f.info()
    prompt = PLANNER + (SEARCH_HINT if f.quotes and not f.matches else "")
    raw = run.ask("semantic_tool", prompt, data, 420)
    if raw is None:
        run.plan = local_plan(f)
        if not run.plan:
            run.reason = "specialist"
        return
    run.log["semantic"] = True
    if raw.get("route") in ("other", "clarify"):
        run.reason = "specialist" if raw["route"] == "other" else "unclear"
        return
    plan, error = parse(f, raw)
    issues = [error] if error else concerns(f, plan)
    run.note("interpret", "model", goals=plan.rows() if plan else [], issues=issues)
    if error:
        run.log["blocked"] = True
    if issues and run.adaptive:
        run.log["reflected"] = True
        data = dict(
            data,
            核对提示=issues,
            原计划=plan.rows() if plan else [],
            要求="只重新判断上述疑点。原计划有依据时可以原样保留。",
        )
        proposal = run.ask("reflect", prompt, data, 420)
        revised, problem = parse(f, proposal or {})
        accepted = bool(
            revised and not concerns(f, revised) and protects_existing(f, plan, revised)
        )
        before = plan.rows() if plan else []
        run.note(
            "reflect",
            "model",
            before=before,
            after=revised.rows() if revised else [],
            accepted=accepted,
            reason=problem or ("校验通过" if accepted else "未消除疑点"),
        )
        if accepted:
            run.log["revised"] = plan != revised
            plan = revised
            raw = proposal
        elif (
            plan
            and f.conditional
            and len(plan.goals) > 1
            and not any(g.otherwise for g in plan.goals)
        ):
            # Two conflicting scopes remain possible. Do not publish both branches as unconditional answers.
            run.reason = "unclear"
            return
    if plan is None:
        run.reason = "unclear"
    else:
        run.plan = plan
        authorize_search(run, raw)
