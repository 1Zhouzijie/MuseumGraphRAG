"""Independent request checks. Use only explicit input slots, never an answer or example bank."""

import re
from dataclasses import dataclass, replace

from curator.plan import local_plan, parse
from curator.state import Goal, Node
from navigator.router import BOTH_STRICT, FIELDS, VERIFY

from .kernel import Halt, Review


@dataclass(frozen=True)
class Intent:
    goals: tuple = ()
    claims: tuple = ()
    excluded: tuple = ()
    list_ids: bool = False

    @classmethod
    def read(cls, frame):
        """Freeze unambiguous requirements before consulting a planner. Leave other language to it."""
        t = frame.text
        target = tuple(frame.target())
        denied = set()
        explicit = set(frame.fields)
        for part in re.split("[，。？！；,;!?]", t):
            for name, pattern in FIELDS.items():
                hit = re.search(pattern, part)
                if not hit:
                    continue
                forbid = re.search(
                    r"(?:不必|不要|不用|不需(?:要)?|无需|请勿|禁止|别再).{0,6}$",
                    part[: hit.start()],
                )
                if forbid or re.match(r".{0,3}(?:不必|不要|不用|无需|不需)", part[hit.end() :]):
                    denied.add(name)

        goals = []
        claims = {}
        ask_list = bool(
            re.search(
                r"(?:列|给|附|写|报|查出|哪些|什么).{0,6}(?:展号|展览编号)|(?:展号|展览编号).{0,4}(?:列|哪些|多少|什么)",
                t,
            )
        )
        if (
            not frame.conditional
            and len(frame.scope) == 1
            and len(target) == 1
            and not frame.description
        ):
            (h,) = target
            claim = None
            if frame.matches:
                claim = "matches"
                claims[claim] = frame.quotes[0]
            elif frame.origin and frame.column and h in frame.quotes and VERIFY.search(t):
                claim = "origin"
                claims[claim] = frame.column
            elif frame.count is not None and not frame.shared:
                claim = "count"
                claims[claim] = frame.count
            if claim:
                goals.append(Goal(claim, target))
            if not frame.origin and not frame.path and not frame.early and not frame.compare:
                for name in ("type", "year", "medium"):
                    if name not in explicit or name in denied:
                        continue
                    if (
                        name == "medium"
                        and frame.matches
                        and not re.search(
                            r"(?:照[录抄]|另[列附给]|抄出|附上|也[列附]|列出|给出|并列).{0,9}(?:原词|原[文始]|实际|写法|用料|材料|技法)",
                            t,
                        )
                    ):
                        continue
                    goals.append(Goal(name, target))
        elif len(target) == 2 and not frame.conditional:
            if frame.compare:
                goals.append(Goal("same", target))
            if (
                not (frame.shared or frame.path or frame.compare or frame.early)
                and BOTH_STRICT.search(t)
                and len(explicit) == 1
            ):
                name = next(iter(explicit))
                if name in ("year", "medium", "type") and name not in denied:
                    goals.extend(Goal(name, (h,)) for h in target)
        return cls(
            tuple(goals),
            tuple(claims.items()),
            tuple(sorted(denied)) if len(frame.scope) == 1 and not frame.conditional else (),
            ask_list,
        )

    def filter_plan(self, plan):
        """Do not publish an explicitly waived field or an internal count input as an extra goal."""
        counted = {g.handles for g in plan.goals if g.op == "count"}

        def keep(g):
            if g.otherwise:
                return True
            if g.op in self.excluded:
                return False
            return not (g.op == "shows" and g.handles in counted and not self.list_ids)

        kept = tuple(g for g in plan.goals if keep(g))
        if kept == plan.goals:
            return plan
        if not kept or {h for g in plan.goals for h in g.handles} != {
            h for g in kept for h in g.handles
        }:
            raise Halt("用户限制与计划范围冲突")
        return replace(plan, goals=kept)


def recover_condition(run):
    """Malformed model proposal. Only an independently validated, complete guard can replace it."""
    f = run.frame
    if (
        not f.conditional
        or f.quotes
        or f.count is not None
        or not all(h in run.ids for h in f.scope)
    ):
        return False
    checked = local_plan(f)
    if not checked or not all(g.otherwise for g in checked.goals):
        return False
    if {h for g in checked.goals for h in g.handles} != set(f.scope):
        return False
    run.reason = ""
    run.plan = checked
    run.note("condition", result="恢复经独立验证的前置条件与备用分支")
    return True


def gaps(run, intent):
    """Only reopen obligations supported by the question and grounded by this turn's observations."""
    if any(g.otherwise for g in run.plan.goals):
        return (), {}
    add = []
    for goal in intent.goals:
        if goal in run.plan.goals or any(
            h not in run.ids or h not in run.plan.order for h in goal.handles
        ):
            continue
        if goal.op == "same" and any(g.op == "same" for g in run.plan.goals):
            continue
        if (
            goal.op == "origin"
            and not run.links.get(run.ids[goal.handles[0]], (None, None, False))[2]
        ):
            continue
        add.append(goal)
    claims = {}
    for k, v in intent.claims:
        if not any(g.op == k for g in (*run.plan.goals, *add)):
            continue
        before = run.plan.claims.get(k)
        actual = run.frame.handles[v][1] if k == "matches" else v
        if before in (None, ""):
            claims[k] = v
        elif actual != before:
            raise Halt("计划中的待核值与原问出现冲突")
    return tuple(add), claims


def inspect(run, intent, events):
    completed = {e.key for e in events if e.outcome in ("done", "empty")}
    if completed != set(run.nodes):
        raise Halt("缺少执行观察")
    add, claims = gaps(run, intent)
    reasons = tuple(
        ["补查 " + g.op + " " + " ".join(g.handles) for g in add]
        + ["恢复待核值 " + k for k in claims]
    )
    return Review("amend", reasons) if reasons else Review()


def amend(run, intent, review):
    """Validate a minimal append-only change. Never rerun a completed read or edit its result."""
    add, claims = gaps(run, intent)
    before = run.plan
    raw = dict(before.claims)
    if "matches" in raw:
        raw["matches"] = next(
            (h for h in run.frame.quotes if run.frame.handles[h][1] == raw["matches"]), ""
        )
    raw.update(claims)
    proposed = replace(before, goals=before.goals + add)
    revised, err = parse(run.frame, dict(jobs=proposed.rows(), claims=raw))
    if (
        err
        or not revised
        or revised.order != before.order
        or revised.lookups != before.lookups
        or revised.goals != proposed.goals
        or any(revised.claims.get(k) != v for k, v in before.claims.items() if v not in (None, ""))
    ):
        raise Halt("修订改变了受保护的任务或断言")
    run.plan = revised
    for j, g in enumerate(add, len(before.goals)):
        needs = tuple("bind:" + h for h in g.handles if h in before.lookups)
        run.add(Node("goal:" + str(j), "project", g.handles, needs, j))
    run.log["changes"].append(
        dict(
            kind="repair", reasons=list(review.reasons), before=before.rows(), after=revised.rows()
        )
    )
    return len(add)
