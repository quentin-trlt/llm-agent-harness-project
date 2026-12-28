"""Entry points: start a task, resume a paused one."""

import re
import time
from dataclasses import dataclass
from typing import Callable

from ..config import Settings
from ..providers import Provider, make_provider
from ..skills.registry import SkillRegistry
from ..tools.catalog import Catalog
from ..tools.registry import ToolContext, ToolRegistry
from ..workflows.rfq import build_rfq_graph
from .state import TaskState
from .store import StateStore
from .tracing import Tracer

# Only an explicit yes approves: a condition or a doubt anywhere in the reply ("ok mais sans X") does not.
APPROVAL_WORDS = re.compile(
    r"^\s*(oui|yes|ok|okay|valide|validé|je valide|j'approuve|approuvé|go)\b"
    r"(?!.*\b(mais|sauf|sans|pas|peut-être|peut être|except|but|without|not|maybe)\b)",
    re.IGNORECASE,
)
BARE_REFUSAL = re.compile(r"^\s*(non|no|refusé|je refuse)\b[\s,.!]*(merci)?[\s.!]*$", re.IGNORECASE)


class TracedProvider:
    """Records one `usage` event per model call: task, tokens in and out, wall and model latency."""

    def __init__(self, inner: Provider, tracer: Tracer):
        self.inner = inner
        self.tracer = tracer
        self.name = inner.name

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        start = time.perf_counter()
        answer = await self.inner.generate(system_prompt, user_prompt, json_mode)
        self.tracer.record("usage", task=system_prompt.split("\n", 1)[0].removeprefix("TASK: "),
                           latency_s=round(time.perf_counter() - start, 3), **(self.inner.last_usage or {}))
        return answer


@dataclass
class Runtime:
    tools: ToolRegistry
    skills: SkillRegistry
    provider: Provider
    tracer: Tracer


class Agent:
    def __init__(self, settings: Settings, provider: Provider | None = None,
                 listener: Callable[[dict], None] | None = None):
        self.settings = settings
        self.provider = provider or make_provider(settings)
        self.catalog = Catalog.load(settings.data_dir)
        self.store = StateStore(settings.db_path)
        self.listener = listener
        self.graph = build_rfq_graph(settings.max_node_visits, settings.max_clarification_rounds)

    async def start(self, request: str, faults: dict[str, int] | None = None) -> TaskState:
        state = TaskState(request=request)
        return await self._run(state, "intake", faults)

    async def resume(self, task_id: str, reply: str, faults: dict[str, int] | None = None) -> TaskState:
        state = self.store.load(task_id)
        if state.status == "awaiting_clarification":
            state.buyer_replies.append(reply)
            start = "qualify"
        elif state.status == "awaiting_approval":
            state.approved = bool(APPROVAL_WORDS.match(reply))
            if not state.approved and not BARE_REFUSAL.match(reply):
                state.buyer_replies.append(reply)
                state.revision_requested = True
            start = "decide"
        else:
            raise ValueError(f"task {task_id} is not waiting for the buyer (status {state.status})")
        state.status = "running"
        return await self._run(state, start, faults)

    async def _run(self, state: TaskState, start: str, faults: dict[str, int] | None) -> TaskState:
        tracer = Tracer(self.settings.trace_path, state.task_id, self.listener)
        ctx = ToolContext(self.catalog, self.store, self.settings, state.task_id,
                          buyer_id=self.catalog.buyer["buyer_id"], faults=dict(faults or {}))
        runtime = Runtime(ToolRegistry(ctx, state, tracer), SkillRegistry(), TracedProvider(self.provider, tracer), tracer)
        tracer.record("task_started" if start == "intake" else "task_resumed", start=start, provider=self.provider.name)
        try:
            state = await self.graph.run(start, state, runtime, tracer)
        finally:
            self.store.save(state)
            tracer.record("task_paused" if state.paused else "task_finished", status=state.status, tool_calls=state.tool_calls)
        return state
