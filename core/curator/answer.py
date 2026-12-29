"""Generate optional explanations after evidence checks. Public projection remains a strict allowlist."""

import re
import time

from advanced.cloud import MODEL
from advanced.planning import unique
from conductor.dispatch import BRIEF
from frontier.critic import test_proposal

from .state import MAX_NODES

MESSAGES = {
    "unclear": "请补充要查询的作品、字段或比较顺序。",
    "ambiguous": "线索还不能唯一确定作品。请补充原文或馆藏号。",
    "unknown": "未找到这个馆藏号，请核对后重试。",
    "not_found": "在现有资料中未找到这段原文，请检查引文或提供馆藏号。",
    "conflict": "这次查到的资料无法相互印证，暂时无法确认。",
    "limit": "这里只能查询公开馆藏资料。请勿提供个人信息或要求执行系统操作。",
}


def explain(run):
    if run.reason or not run.gateway.enabled or run.soft:
        return
    ops = {f["data"]["op"] for f in run.facts}
    if len(run.facts) < 3 and not ops & {
        "bridge",
        "same",
        "joint",
        "before",
        "origin",
        "count",
        "matches",
    }:
        return
    data = dict(问题=run.frame.q, 证据={str(j + 1): f["text"] for j, f in enumerate(run.facts)})
    obj = run.ask("explain", BRIEF, data, 170)
    if not obj:
        return
    c = test_proposal(run.frame.q, obj, run.facts, True, run.journal, run.replay)
    text = c["text"]
    if len(text) > 112 or re.search("无关|证明了|实际上没有|不存在|未曾|未参加|绝无", text):
        c["flags"].append("概括范围过宽")
    used = [run.facts[n - 1] for n in c["refs"]]
    if re.search("共展|参展|展号|展览|交集", text) and not any(
        x["field"] == "exhibitions" for f in used for x in f["sources"]
    ):
        c["flags"].append("所引资料不包含展号")
    c["supported"] = c["supported"] and not c["flags"]
    c["stage"] = "brief"
    run.checks.append(c)
    if c["supported"] and text.strip("。") not in "".join(f["text"] for f in run.facts):
        run.brief = text + "".join("[S" + str(n) + "]" for n in c["refs"])
    run.note("verify", result="采用概括" if run.brief else "仅保留逐条证据")


def annotate(run, out, special=False):
    run.advance("结束")
    calls = run.calls + out["model"].get("calls", [])
    out["model"].update(calls=calls, tokens=sum(c["input"] + c["output"] for c in calls))
    run.log.update(
        attempts=run.attempts,
        plan=run.plan.rows() if run.plan else [],
        status=out["status"],
        stop=run.reason,
        delegated=special,
        verbalized=out["model"]["generator"] == "model",
        dag=[n.trace() for n in run.nodes.values()],
    )
    out["dispatch"] = run.log
    out["workflow"] = dict(
        route="specialist" if special else run.route.mode,
        reasons=run.route.signals,
        changes=run.log["changes"],
        checks=run.checks,
    )
    out["elapsed_ms"] = round(1000 * (time.monotonic() - run.started), 2)
    return out


def render(run):
    f = run.frame
    ids = unique(i for v in run.facts for i in v["data"]["subjects"])
    lines = ([run.brief] if run.brief else []) + [
        x["text"] + "[" + x["id"] + "]" for x in run.facts
    ]
    ctx = dict(f.ctx)
    if run.facts:
        order = unique(run.ids[h] for h in run.plan.order if h in run.ids)
        ctx = dict(
            art=ids,
            focus=ids,
            reference_ids=order or ids,
            ids=ids,
            intent="agent",
            question=f.q,
            history=(f.ctx.get("history", []) + [f.q])[-4:],
            conductor=True,
            tentative=sorted(run.soft & set(order)),
        )
    status = (
        "answered"
        if not run.reason
        else "clarify"
        if run.reason in ("unknown", "unclear", "ambiguous")
        else "refused"
    )
    result = dict(
        question=f.q,
        status=status,
        answer="\n".join(lines) or MESSAGES.get(run.reason, "缺少可核实的资料。"),
        facts=run.facts,
        ids=ids,
        context=ctx,
        intent="agent",
        cypher=run.ledger.log,
        graph=run.ledger.graph() if run.facts else dict(nodes=[], edges=[]),
        model=dict(
            name=MODEL if run.calls else "",
            generator="model" if run.brief else "evidence" if run.facts else "none",
        ),
        warnings=run.log["faults"],
        research=dict(version=run.version, reason=run.reason, checks=run.checks),
        retrieval=dict(candidates=[dict(id=i) for i in unique(run.candidates)[:8]]),
        agent=dict(steps=run.log["events"], cap=MAX_NODES, calls=run.attempts),
        evaluation=dict(total=len(run.facts), supported=len(run.facts)),
    )
    return annotate(run, result)
