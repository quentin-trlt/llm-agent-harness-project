"""Explicit workflow graph: named nodes, mutually exclusive conditional edges, a visit limit."""

from dataclasses import dataclass
from typing import Awaitable, Callable

from .state import TaskState
from .tracing import Tracer

NodeFn = Callable[[TaskState, object], Awaitable[TaskState]]
Predicate = Callable[[TaskState], bool]


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    label: str
    when: Predicate


class GraphRoutingError(RuntimeError):
    pass


class WorkflowGraph:
    def __init__(self, nodes: dict[str, NodeFn], edges: list[Edge], terminal_nodes: set[str], max_steps: int):
        self.nodes = nodes
        self.edges = edges
        self.terminal_nodes = terminal_nodes
        self.max_steps = max_steps

    async def run(self, start: str, state: TaskState, runtime: object, tracer: Tracer) -> TaskState:
        current = start
        for _ in range(self.max_steps):
            if current not in self.nodes:
                raise GraphRoutingError(f"unknown workflow node: {current}")
            state.node = current
            state.visited_nodes.append(current)
            tracer.record("node_started", node=current)
            state = await self.nodes[current](state, runtime)
            tracer.record("node_finished", node=current, status=state.status)
            if current in self.terminal_nodes:
                return state
            selected = [edge for edge in self.edges if edge.source == current and edge.when(state)]
            if len(selected) != 1:
                raise GraphRoutingError(f"node {current} selected {len(selected)} outgoing edges")
            edge = selected[0]
            transition = {"from": edge.source, "to": edge.target, "condition": edge.label}
            state.transitions.append(transition)
            tracer.record("transition", **transition)
            current = edge.target
        raise GraphRoutingError(f"workflow exceeded its {self.max_steps}-node visit limit")
