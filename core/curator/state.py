"""Per-turn state and bounded transitions. Nothing here persists across users."""

import time
from dataclasses import dataclass, field

from backend.model import Unavailable
from conductor.graph import Ledger, insist

MAX_NODES, MAX_CALLS = 32, 8
FLOW = {
    "初始": ("规划", "专门服务", "结束"),
    "规划": ("执行", "专门服务", "结束"),
    "执行": ("核验", "结束"),
    "核验": ("表述", "结束"),
    "表述": ("结束",),
    "专门服务": ("结束",),
}


@dataclass(frozen=True)
class Goal:
    op: str
    handles: tuple
    otherwise: str = ""

    def row(self):
        return [self.op + ("|" + self.otherwise if self.otherwise else ""), *self.handles]


@dataclass(frozen=True)
class Plan:
    goals: tuple
    claims: dict
    order: tuple
    lookups: tuple

    @classmethod
    def from_checked(cls, result):
        jobs, values, order, references = result
        goals = []
        for name, *objects in jobs:
            primary, _, fallback = name.partition("|")
            goals.append(Goal(primary, tuple(objects), fallback))
        return cls(tuple(goals), dict(values), tuple(order), tuple(references))

    def rows(self):
        return [g.row() for g in self.goals]


@dataclass
class Node:
    key: str
    tool: str
    handles: tuple
    needs: tuple = ()
    goal: int = -1
    state: str = "waiting"
    output: object = None
    finished: int = 0

    def trace(self):
        return dict(
            key=self.key,
            tool=self.tool,
            handles=list(self.handles),
            needs=list(self.needs),
            goal=self.goal,
            state=self.state,
            finished=self.finished,
        )


@dataclass
class Run:
    frame: object
    route: object
    database: object
    gateway: object
    version: str
    journal: object = None
    replay: bool = False
    started: float = field(default_factory=time.monotonic)
    plan: Plan = None
    phase: str = "初始"
    reason: str = ""
    attempts: int = 0
    steps: int = 0
    nodes: dict = field(default_factory=dict)
    strategies: dict = field(default_factory=dict)
    links: dict = field(default_factory=dict)
    candidates: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    brief: str = ""

    def __post_init__(self):
        self.adaptive = self.version == "Agent22"
        self.ledger = Ledger(self.database, self.frame.lib.d)
        self.ids = self.frame.bound.copy()
        incoming = {self.ids.get(h) for h in self.frame.fresh}
        self.soft = set(self.frame.ctx.get("tentative", [])) - incoming
        self.log = dict(
            arm=self.version,
            events=[],
            decisions=[],
            phases=[self.phase],
            faults=[],
            revised=False,
            blocked=False,
            degraded=False,
            semantic=False,
            reflected=False,
            changes=[],
            checks=self.checks,
            dag=[],
            verified=False,
        )

    def advance(self, phase):
        insist(phase in FLOW.get(self.phase, ()), "非法执行阶段")
        self.phase = phase
        self.log["phases"].append(phase)

    def note(self, name, by="rule", **kw):
        self.log["events"].append(dict(name=name, by=by, **kw))

    def ask(self, kind, prompt, data, limit):
        if not self.gateway.enabled:
            return None
        if self.attempts >= MAX_CALLS:
            self.log["faults"].append("调用已达上限")
            self.log["degraded"] = True
        if self.log["degraded"]:
            return None
        self.attempts += 1
        try:
            obj = self.gateway.call("conductor_" + kind, prompt, data, limit, self.calls)
        except Unavailable:
            if self.replay:
                raise
            self.log["degraded"] = True
            self.log["faults"].append("调用不可用 " + kind)
            return None
        return obj if isinstance(obj, dict) else {}

    def choose(self, options, observation, prompt):
        """The executor owns capabilities. A model may only choose an advertised next action."""
        insist(options and len(set(options)) == len(options), "可选动作缺失或重复")
        choice, by = options[0], "rule"
        if self.adaptive and len(options) > 1 and self.gateway.enabled:
            request = dict(问题=self.frame.q, 可用动作=options, 最新观察=observation)
            raw = self.ask("choose", prompt, request, 72) or {}
            if raw.get("action") in options:
                choice, by = raw["action"], "model"
            else:
                by = "recovery"
                self.log["blocked"] = True
        self.log["decisions"].append(
            dict(
                allowed=options,
                chosen=choice,
                by=by,
                default=options[0],
                after=self.steps,
                observation=observation.get("类型", ""),
                stage="choose",
            )
        )
        return choice, by

    def add(self, node):
        insist(len(self.nodes) < MAX_NODES and node.key not in self.nodes, "节点已存在或达到上限")
        insist(all(k in self.nodes for k in node.needs), "未知依赖")
        self.nodes[node.key] = node

    def resolve(self, node, value):
        insist(node.state == "ready", "只能完成就绪步骤")
        self.steps += 1
        node.state, node.output, node.finished = "done", value, self.steps

    def extend(self, node, child):
        """Insert a prerequisite after an observation without revisiting completed work."""
        insist(node.state == "ready" and child.needs == node.needs, "变更会导致依赖环")
        self.add(child)
        node.needs += (child.key,)
        node.state = "waiting"
        self.log["changes"].append(
            dict(kind="expand", at=node.key, insert=child.key, tool=child.tool)
        )
