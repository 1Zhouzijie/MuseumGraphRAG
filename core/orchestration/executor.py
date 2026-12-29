"""Execute frozen tools with two independent, per-service scheduling decisions."""

from types import SimpleNamespace

from conductor.graph import insist
from curator.graph import TOOLS, build, distant, prepare
from curator.state import MAX_NODES

from .policy import Policy


def _expand(run, node, policy):
    """Reuse the original two-way path check. Only the order of its reads can change."""

    def choose(options, observation, prompt):
        degrees = tuple(observation["两端展号数量"])
        method = policy.first(degrees)
        if method is None:
            return run.choose(options, observation, prompt)
        insist(method in options, "未授权的查图方式")
        run.log["decisions"].append(
            dict(
                stage="choose",
                observation=observation["类型"],
                allowed=options,
                chosen=method,
                default=options[0],
                after=run.steps,
                by="policy",
            )
        )
        return method, "policy"

    # A local capability view avoids changing the gateway or the global tool table.
    view = SimpleNamespace(
        ids=run.ids,
        frame=run.frame,
        ledger=run.ledger,
        checks=run.checks,
        note=run.note,
        choose=choose,
    )
    run.resolve(node, distant(view, node))


def execute(run, policy: Policy):
    build(run)
    for _ in range(MAX_NODES):
        if run.reason or all(n.state == "done" for n in run.nodes.values()):
            return
        ready = [
            n
            for n in run.nodes.values()
            if n.state == "waiting" and all(run.nodes[key].state == "done" for key in n.needs)
        ]
        insist(ready, "未完成任务没有可用依赖")
        kinds = tuple(n.tool for n in ready)
        insist(all(k in TOOLS for k in kinds), "未登记工具")
        batch = ready[: policy.width(kinds)]
        prepare(run, batch)
        for node in batch:
            node.state = "ready"
            if node.tool == "expand":
                _expand(run, node, policy)
            else:
                TOOLS[node.tool](run, node)
            if run.reason:
                node.state = "stopped"
                return
    insist(all(n.state == "done" for n in run.nodes.values()), "任务步数超限")
