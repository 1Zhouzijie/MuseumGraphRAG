"""Application ports and catalogue operations shared by batch runs and the web application."""

from dataclasses import dataclass
from functools import partial
from typing import Callable

from conductor.graph import Conflict
from curator.answer import annotate, explain, render
from curator.graph import build, prepare, probe, project, verify
from curator.plan import decide
from curator.search import locate, search
from curator.state import MAX_NODES, Run
from navigator.router import Frame, route
from orchestration.executor import _expand
from orchestration.policy import InvalidPolicy, Policy

from . import intent, memory
from .kernel import Halt, Observation, Ports, Review, Task, Tools, drive, trace_log


@dataclass(frozen=True)
class LibraryView:
    d: dict
    numbers: dict
    description: dict
    retrieve: Callable


@dataclass(frozen=True)
class Components:
    """The composition root alone knows how concrete stores, models and plugins are built."""

    catalog: LibraryView
    database: object
    gateway: object
    specialist: Callable
    visual: Callable
    vision: object
    journal: object = None
    replay: bool = False
    planner: Callable = decide
    verify: Callable = verify
    explain: Callable = explain
    bind: Callable = locate
    schedule: Policy = Policy()
    prepare: Callable = prepare
    classify: Callable = route
    infer: Callable = Frame


class Turn:
    def __init__(self, services, question, history, photo, caption, adaptive):
        self.s = services
        f = services.infer(question.strip(), history or {}, services.catalog)
        decision = services.classify(f)
        if adaptive and photo is None and not caption:
            decision = memory.resolve(f, decision)
        self.run = Run(
            f,
            decision,
            services.database,
            services.gateway,
            "Agent22",
            services.journal,
            services.replay,
        )
        self.photo, self.caption = photo, caption
        self.trace = trace_log()
        self.trace.update(memory=dict(order=f.old, focus=f.focus), route=decision.mode)
        self.adaptive = adaptive
        self.request = intent.Intent()

    def entry(self):
        r = self.run
        mode = r.route.mode
        f = r.frame
        if mode == "limit":
            r.reason = "limit"
            r.log["blocked"] = True
            return "stop"
        if self.photo is not None or self.caption:
            return "visual"
        # Don't lose a hard graph filter when the requested output is a set of pictures.
        visual = memory.picture(f.q)
        if visual and (mode == "specialist" or (self.adaptive and mode != "clarify")):
            return "visual"
        if mode == "specialist":
            return "specialist"
        if mode == "clarify":
            r.reason = "unknown" if f.unknown else "unclear"
            return "stop"
        return "plan"

    def delegate(self, tool):
        r = self.run
        r.advance("专门服务")
        r.note("delegate", result="使用原有范围许可和专门工具")
        out = tool(r.frame.q, r.frame.ctx, self.photo, self.caption)
        for fact in out.get("facts", []):
            data = fact.setdefault("data", {})
            for k, v in (("op", "legacy"), ("subjects", []), ("value", None)):
                data.setdefault(k, v)
        return annotate(r, out, True)

    def plan(self):
        r = self.run
        r.advance("规划")
        if self.adaptive:
            self.request = intent.Intent.read(r.frame)
            self.trace["required"] = [g.row() for g in self.request.goals]
            self.trace["claims"] = [k for k, _ in self.request.claims]
        self.s.planner(r)
        if self.adaptive and r.reason == "unclear" and r.log["blocked"]:
            self.trace["recovered_condition"] = intent.recover_condition(r)
        if r.reason:
            return "specialist" if r.reason == "specialist" else "stop"
        if self.adaptive:
            kept = self.request.filter_plan(r.plan)
            if kept != r.plan:
                self.trace["filtered"] = [g.row() for g in r.plan.goals if g not in kept.goals]
                r.plan = kept
        r.advance("执行")
        build(r)
        return "run"

    def snapshot(self):
        return tuple(
            Task(n.key, n.tool, n.needs, n.state == "done") for n in self.run.nodes.values()
        )

    def prepare(self, keys):
        self.s.prepare(self.run, [self.run.nodes[k] for k in keys])

    def invoke(self, fn, key):
        r = self.run
        node = r.nodes[key]
        node.state = "ready"
        fn(r, node)

    def observe(self, task):
        r = self.run
        node = r.nodes[task.key]
        if r.reason:
            node.state = "stopped"
            if self.adaptive and node.tool == "locate" and r.reason == "not_found":
                (h,) = node.handles
                if r.strategies.get(h) == "literal":
                    # Soft matches are suggestions only. A missing quotation is never asserted.
                    hits = search(r, h, r.frame.handles[h][1], mode="blend")
                    r.candidates = [c["i"] for c in hits["cards"][:5]]
                    if r.candidates:
                        r.reason = "ambiguous"
                    self.trace["alternative"] = "blend"
            return Observation(task.key, "stop")
        if node.state == "waiting" and len(node.needs) > len(task.needs):
            return Observation(task.key, "extend")
        if node.state != "done":
            raise Halt("工具没有返回明确结果")
        count = len(node.output) if isinstance(node.output, list) else 1
        return Observation(task.key, "done" if count else "empty", count)

    def check(self, events):
        if not self.adaptive:
            return Review()
        self.trace["reviewed"] = True
        return intent.inspect(self.run, self.request, events)

    def publish(self):
        r = self.run
        if not r.reason:
            r.advance("核验")
            self.s.verify(r)
            r.advance("表述")
            self.s.explain(r)
        return render(r)

    def fail(self, reason):
        r = self.run
        self.trace["held"] = True
        r.reason = "conflict"
        r.log["blocked"] = True
        r.log["faults"].append(reason)
        r.facts, r.brief = [], ""
        return render(r)

    def ports(self):
        own = self.s
        jobs = (
            ("locate", own.bind),
            ("probe", probe),
            ("project", project),
            ("expand", partial(_expand, policy=own.schedule)),
        )
        tools = Tools(
            tuple((k, partial(self.invoke, v)) for k, v in jobs),
            (
                ("specialist", partial(self.delegate, own.specialist)),
                ("visual", partial(self.delegate, own.visual)),
            ),
        )
        return Ports(
            plan=self.plan,
            snapshot=self.snapshot,
            width=own.schedule.width,
            prepare=self.prepare,
            tools=tools,
            observe=self.observe,
            verify=self.check,
            revise=lambda review: intent.amend(self.run, self.request, review),
            publish=self.publish,
            fail=self.fail,
            limit=MAX_NODES,
        )

    def answer(self):
        try:
            result = drive(self.ports(), self.entry(), self.trace)
        except (Conflict, InvalidPolicy) as exc:
            result = self.fail(str(exc))
        except OSError:
            result = self.fail("数据服务暂不可用，无法核对原始证据")
        arm = "Agent24" if self.adaptive else "Modular23"
        result["dispatch"]["arm"] = arm
        if not result["dispatch"]["delegated"]:
            result["research"]["version"] = arm
        result["cognition"] = dict(self.trace, version=arm)
        return result


@dataclass(frozen=True)
class Service:
    services: Components
    adaptive: bool = True

    @property
    def records(self):
        return self.services.catalog.d

    @property
    def vision(self):
        return self.services.vision

    @property
    def gateway(self):
        return self.services.gateway

    def answer(self, question, prev=None, photo=None, caption=None):
        return Turn(self.services, question, prev, photo, caption, self.adaptive).answer()
