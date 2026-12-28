"""Tool registry: allow-list, input schemas, call budget, approval gate, one retry, traces.

Hidden context (the buyer id) lives in ToolContext and is injected here; it never appears
in a tool schema, a model prompt or a trace.
"""

from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..harness.state import TaskState
from ..harness.store import StateStore
from ..harness.tracing import Tracer
from . import catalog as cat
from . import rfq


class GuardrailViolation(RuntimeError):
    pass


class ToolTransientError(RuntimeError):
    pass


class SimulatedFault(ToolTransientError):
    pass


@dataclass
class ToolContext:
    catalog: cat.Catalog
    store: StateStore
    settings: Settings
    task_id: str
    buyer_id: str
    faults: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Tool:
    name: str
    fn: Callable[[Any, ToolContext], dict]
    input_model: type[BaseModel]
    description: str
    side_effect: bool = False
    requires_approval: bool = False


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in [
        Tool("get_buyer_context", cat.get_buyer_context, cat.NoInput, "Buyer sites and default requirements."),
        Tool("search_suppliers", cat.search_suppliers, cat.SearchSuppliersIn, "Suppliers offering a product near a site."),
        Tool("check_compliance", cat.check_compliance, cat.CheckComplianceIn, "Gaps between suppliers and the spec."),
        Tool("evaluate_rfq", rfq.evaluate_rfq, rfq.EvaluateRfqIn, "Dry-run check of an RFQ draft."),
        Tool("propose_rfq", rfq.propose_rfq, rfq.ProposeRfqIn, "Save the draft as a proposal.", side_effect=True),
        Tool("send_rfq", rfq.send_rfq, rfq.SendRfqIn, "Send an approved proposal.", side_effect=True, requires_approval=True),
    ]
}


class ToolRegistry:
    def __init__(self, ctx: ToolContext, state: TaskState, tracer: Tracer):
        self.ctx = ctx
        self.state = state
        self.tracer = tracer

    def schemas(self) -> list[dict]:
        return [{"name": t.name, "description": t.description, "input": t.input_model.model_json_schema()}
                for t in TOOLS.values()]

    def invoke(self, name: str, arguments: dict[str, Any]) -> dict:
        try:
            tool = TOOLS.get(name)
            if tool is None:
                raise GuardrailViolation(f"tool not allowed: {name!r}")
            if self.state.tool_calls >= self.ctx.settings.max_tool_calls:
                raise GuardrailViolation(f"tool call budget exhausted ({self.ctx.settings.max_tool_calls})")
            if tool.requires_approval and self.state.approved is not True:
                raise GuardrailViolation(f"{name} requires the buyer's approval")
            try:
                parsed = tool.input_model.model_validate(arguments)
            except ValidationError as exc:
                raise GuardrailViolation(f"invalid arguments for {name}: {exc.error_count()} error(s)") from exc
        except GuardrailViolation as exc:
            self.tracer.record("tool_blocked", tool=name, reason=str(exc))
            raise
        self.state.tool_calls += 1
        self.tracer.record("tool", tool=name, status="start", call_number=self.state.tool_calls)
        for attempt in (1, 2):
            try:
                self._maybe_fail(name)
                result = tool.fn(parsed, self.ctx)
                self.tracer.record("tool", tool=name, status="end", attempt=attempt)
                return result
            except ToolTransientError as exc:
                self.tracer.record("tool", tool=name, status="transient_error", attempt=attempt,
                                   simulated=isinstance(exc, SimulatedFault))
                if attempt == 2:
                    raise
            except Exception as exc:
                self.tracer.record("tool", tool=name, status="error", error_type=type(exc).__name__, message=str(exc))
                raise
        raise AssertionError("unreachable")

    def _maybe_fail(self, name: str) -> None:
        remaining = self.ctx.faults.get(name, 0)
        if remaining > 0:
            self.ctx.faults[name] = remaining - 1
            raise SimulatedFault(f"simulated outage of {name}")
