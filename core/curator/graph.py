"""Step graph shared by the sequential and adaptive policies. All graph writes are out of scope."""

from collections import defaultdict
from types import MappingProxyType

from conductor.graph import insist
from conductor.interpret import OPS

from .search import PICK, locate
from .state import MAX_NODES, Node


def build(run):
    for h in run.plan.lookups:
        run.add(Node("bind:" + h, "locate", (h,)))
    for index, g in enumerate(run.plan.goals):
        needs = tuple("bind:" + h for h in g.handles if h in run.plan.lookups)
        if g.otherwise or g.op == "bridge":
            gate = "probe:" + ",".join(g.handles)
            if gate not in run.nodes:
                run.add(Node(gate, "probe", g.handles, needs))
            needs = (gate,)
        run.add(Node("goal:" + str(index), "project", g.handles, needs, index))
    run.log["initial_nodes"] = len(run.nodes)


def subjects(run, node):
    ids = [run.ids[h] for h in node.handles]
    insist(len(ids) == len(set(ids)) and all(i in run.frame.lib.d for i in ids), "作品重复或未绑定")
    return ids


def probe(run, node):
    ids = subjects(run, node)
    rows = run.ledger.common(ids)
    run.note("probe", subjects=ids, count=len(rows), key=node.key)
    run.resolve(node, rows)


def distant(run, node):
    """Select a legal path operator *after* observing empty direct links; verify with the other one."""
    ids = subjects(run, node)
    degree = [len(run.ledger.at("exhibit", i)) for i in ids]
    method, by = run.choose(["via", "meet"], dict(类型="无直接共展", 两端展号数量=degree), PICK)
    check = "meet" if method == "via" else "via"
    path = run.ledger.distant(ids, method)
    insist(path == run.ledger.distant(ids, check), "路径双查不一致")
    run.checks.append(
        dict(stage="path", methods=[method, check], matched=True, hops=max(0, len(path) - 1))
    )
    run.note(method, by, key=node.key, result="两种查法一致", path=path)
    return path


def expand(run, node):
    run.resolve(node, distant(run, node))


def selection(run, node):
    goal = run.plan.goals[node.goal]
    if goal.otherwise and not run.nodes[node.needs[0]].output:
        return goal.otherwise
    return goal.op


def project(run, node):
    g = run.plan.goals[node.goal]
    op = selection(run, node)
    ids = subjects(run, node)
    path = None
    if op == "bridge":
        links = run.nodes[node.needs[0]].output
        if links:
            path = [ids[0], links[0], ids[1]]
        elif not run.adaptive:
            path = distant(run, node)
        elif len(node.needs) == 1:
            run.extend(node, Node("path:" + node.key, "expand", node.handles, node.needs))
            run.note("replan", key=node.key, result="直接连接为空，添加中转查询与反向复核")
            return
        else:
            path = run.nodes[node.needs[-1]].output
    if g.otherwise:
        observed = run.nodes[node.needs[0]].output
        run.checks.append(
            dict(stage="guard", subjects=ids, check=g.op, rows=len(observed), selected=op)
        )
        if not observed:
            run.log["changes"].append(dict(kind="fallback", at=node.key, selected=op))
    run.note("read", key=node.key, subjects=ids, op=op)
    run.resolve(node, (op, ids, path))


# A tool receives a validated handle tuple only. User text cannot become an identifier, function or script.
TOOLS = MappingProxyType({"locate": locate, "probe": probe, "expand": expand, "project": project})


def prepare(run, ready):
    """Merge independent reads of the same kind. A blocked alternative can never be prefetched."""
    rows = defaultdict(list)
    for n in ready:
        if n.tool in ("probe", "project"):
            key = "shows" if n.tool == "probe" else selection(run, n)
            rows[key] += subjects(run, n)
    if rows:
        run.ledger.load(
            "identity", list(dict.fromkeys(i for group in rows.values() for i in group))
        )
    for op, keys in rows.items():
        insist(op in OPS, "无权调用的图操作")
        run.ledger.fill(op, list(dict.fromkeys(keys)))


def execute(run):
    build(run)
    for _ in range(MAX_NODES):
        pending = [n for n in run.nodes.values() if n.state != "done"]
        if not pending or run.reason:
            return
        ready = [n for n in pending if all(run.nodes[k].state == "done" for k in n.needs)]
        insist(ready, "任务依赖无法满足")
        if not run.adaptive:
            ready = ready[:1]
        prepare(run, ready)
        for n in ready:
            n.state = "ready"
            insist(n.tool in TOOLS, "未登记工具")
            TOOLS[n.tool](run, n)
            if run.reason:
                n.state = "stopped"
                return
    insist(all(n.state == "done" for n in run.nodes.values()), "任务步数超限")


def check_citations(ledger, fact, ids, op):
    """Check that the evidence belongs to the operation, including path witnesses and empty branches."""
    data = fact["data"]
    insist(data["subjects"] == ids and data["op"] == op and fact["text"], "结论范围不符")
    allowed = set(ids) | set(data.get("path", [])[::2])
    cited = set()
    for ref in fact["sources"]:
        i = ref["id"]
        insist(i in allowed and ref["url"] == ledger.d[i]["url"], "引用指向错误记录")
        key = ref["field"]
        if key == "exhibitions":
            insist(ref["excerpt"] == sorted(ledger.at("exhibit", i)), "引用展号不符")
        elif key == "bounds":
            insist(ref["excerpt"] == ledger.at("time", i)[1:], "年代界限不符")
        elif key in ("type", "technique", "creation_date", "accession_number"):
            from scripts.clean_text import clean

            insist(ref["excerpt"] == clean(ledger.d[i][key]), "引用字段不符")
        else:
            ledger.source(i, key, ref["excerpt"])
        cited.add(i)
    insist(allowed == cited, "缺少对象或中间作品的引用")


def verify(run):
    """Project exactly one result per requested goal. Include empty-branch evidence with its conclusion."""
    ledger = run.ledger
    facts = []
    for j, g in enumerate(run.plan.goals):
        node = run.nodes["goal:" + str(j)]
        op, ids, path = node.output
        insist(node.state == "done" and ids == subjects(run, node) and op == selection(run, node))
        fact = ledger.conclude(op, ids, run.links, run.plan.claims.get(op), path)
        if g.otherwise:
            found = ledger.common(ids)
            insist(
                found == run.nodes[node.needs[0]].output and op == (g.op if found else g.otherwise)
            )
            if not found:
                field = "共同展号" if len(ids) > 1 else "正式展号"
                fact["text"] = "馆方未列出" + field + "。" + fact["text"]
                fact["sources"].extend(
                    ledger.source(i, "exhibitions", sorted(ledger.at("exhibit", i))) for i in ids
                )
                fact["data"]["guard"] = dict(op=g.op, values=[])
        if set(ids) & run.soft and op != "number":
            fact["text"] = "就候选记录而言，" + fact["text"]
        check_citations(ledger, fact, ids, op)
        fact["id"] = "S" + str(j + 1)
        facts.append(fact)
    insist(facts and all(f["sources"] for f in facts))
    run.facts = facts
    run.log["verified"] = True
    if all(f["unknown"] for f in facts):
        run.reason = "no_data"
