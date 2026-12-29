"""A bounded event loop. This module has no knowledge of the catalogue or a tool's implementation."""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Callable, Mapping, NamedTuple, Tuple


class Halt(Exception):
    """Stop the turn before any unverified result can be published."""


class Task(NamedTuple):
    key: str
    tool: str
    needs: tuple
    done: bool


class Observation(NamedTuple):
    key: str
    outcome: str
    count: int = 0


class Review(NamedTuple):
    action: str = "accept"
    reasons: tuple = ()


@dataclass(frozen=True, init=False)
class Tools:
    """Only registered effects can run. Delegation cannot be added to a graph of jobs."""

    functions: Mapping[str, Callable]
    handoffs: Mapping[str, Callable]

    def __init__(self, functions, handoffs=()):
        functions, handoffs = tuple(functions), tuple(handoffs)
        pairs = functions + handoffs
        if len(pairs) != len(dict(pairs)) or any(not k or not callable(fn) for k, fn in pairs):
            raise Halt("工具重名或未实现")
        object.__setattr__(self, "functions", MappingProxyType(dict(functions)))
        object.__setattr__(self, "handoffs", MappingProxyType(dict(handoffs)))


@dataclass(frozen=True)
class Ports:
    """Bind all effects to one request. The controller receives handles and outcomes, never raw evidence."""

    plan: Callable[[], str]
    snapshot: Callable[[], Tuple[Task, ...]]
    width: Callable[[tuple], int]
    prepare: Callable[[tuple], None]
    tools: Tools
    observe: Callable[[Task], Observation]
    verify: Callable[[tuple], Review]
    revise: Callable[[Review], int]
    publish: Callable[[], dict]
    fail: Callable[[str], dict]
    limit: int = 32


@dataclass
class Memory:
    """Short-lived execution memory. A new instance is allocated for every call."""

    observations: list = field(default_factory=list)
    completed: set = field(default_factory=set)
    revisions: int = 0
    established: dict = field(default_factory=dict)

    def ready(self, tasks, tools, limit):
        keys = {t.key for t in tasks}
        if (
            not tasks
            or len(keys) != len(tasks)
            or len(keys) > limit
            or not self.established.keys() <= keys
        ):
            raise Halt("工作集为空、被删除、重复或超限")
        pending = []
        for t in tasks:
            if (
                t.tool not in tools
                or t.done != (t.key in self.completed)
                or not set(t.needs) <= keys
            ):
                raise Halt("任务状态、权限或前置条件无效")
            previous = self.established.setdefault(t.key, t)
            if (
                previous.tool != t.tool
                or not set(previous.needs) <= set(t.needs)
                or (t.done and previous.needs != t.needs)
            ):
                raise Halt("已登记任务的能力或依赖被替换")
            self.established[t.key] = t
            if not t.done and set(t.needs) <= self.completed:
                pending.append(t)
        if not pending and len(self.completed) != len(tasks):
            raise Halt("任务依赖无法满足")
        return pending


def drive(ports, entry, trace):
    """Plan once. Alternate actions and observations. A single verified delta may extend the plan."""
    memory = Memory()
    try:
        if entry == "plan":
            entry = ports.plan()
        if entry in ports.tools.handoffs:
            trace["handoff"] = entry
            return ports.tools.handoffs[entry]()
        if entry == "stop":
            return ports.publish()
        if entry != "run":
            raise Halt("未知的入口")
        for _ in range(2 * ports.limit + 2):
            ready = memory.ready(ports.snapshot(), ports.tools.functions, ports.limit)
            if not ready:
                review = ports.verify(tuple(memory.observations))
                if review.action == "accept":
                    return ports.publish()
                if review.action != "amend" or memory.revisions or not review.reasons:
                    raise Halt("未能在修订上限内满足需求")
                memory.revisions += 1
                trace["extra_nodes"] = ports.revise(review)
                trace["reused"] = len(memory.completed)
                trace["repairs"].append(list(review.reasons))
                continue
            n = ports.width(tuple(t.tool for t in ready))
            if type(n) is not int or not 1 <= n <= len(ready):
                raise Halt("调度范围无效")
            batch = ready[:n]
            ports.prepare(tuple(t.key for t in batch))
            for task in batch:
                if len(memory.observations) >= 2 * ports.limit:
                    raise Halt("执行次数超限")
                ports.tools.functions[task.tool](task.key)
                event = ports.observe(task)
                if event.key != task.key or event.outcome not in (
                    "done",
                    "empty",
                    "extend",
                    "stop",
                ):
                    raise Halt("执行结果无法关联到任务")
                memory.observations.append(event)
                if event.outcome == "stop":
                    return ports.publish()
                if event.outcome != "extend":
                    memory.completed.add(task.key)
        raise Halt("任务未终止")
    except Halt as exc:
        trace["held"] = True
        return ports.fail(str(exc))
    finally:
        trace["observations"] = [e._asdict() for e in memory.observations]


def trace_log():
    return dict(observations=[], repairs=[], reviewed=False, held=False, extra_nodes=0, reused=0)
