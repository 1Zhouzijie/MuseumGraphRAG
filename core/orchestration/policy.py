"""Decide batch width and witness order without reading questions, evidence or test labels."""

from dataclasses import dataclass
from typing import Callable, Optional, Tuple


class InvalidPolicy(ValueError):
    """Stop before using a choice outside the ready set."""


def together(tools: Tuple[str, ...]) -> int:
    return len(tools)


def sequential(tools: Tuple[str, ...]) -> int:
    return 1


def direct_first(degrees: Tuple[int, int]) -> str:
    return "via"


def ask_planner(degrees: Tuple[int, int]) -> None:
    return None


@dataclass(frozen=True)
class Policy:
    # Only a prefix of ready tasks can be selected. Scheduling cannot reorder
    # references, invent goals, or prefetch a still-conditional tool.
    batch: Callable[[Tuple[str, ...]], int] = together
    path: Callable[[Tuple[int, int]], Optional[str]] = direct_first

    def width(self, tools: Tuple[str, ...]) -> int:
        width = self.batch(tools)
        if type(width) is not int or not 1 <= width <= len(tools):
            raise InvalidPolicy("调度批次超出当前就绪范围")
        return width

    def first(self, degrees: Tuple[int, int]) -> Optional[str]:
        method = self.path(degrees)
        if method is not None and (type(method) is not str or method not in ("via", "meet")):
            raise InvalidPolicy("查法必须来自已登记的路径工具")
        return method
