"""Task state: everything the workflow knows, persisted between turns."""

import uuid
from typing import Any

from pydantic import BaseModel, Field

PAUSED = {"awaiting_clarification", "awaiting_approval"}
FINAL = {"sent", "rejected", "abstained", "tool_error", "invalid"}


class TaskState(BaseModel):
    task_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    request: str
    buyer_replies: list[str] = Field(default_factory=list)
    status: str = "running"
    node: str = "start"

    spec: dict[str, Any] | None = None
    missing_fields: list[str] = Field(default_factory=list)
    clarification_question: str = ""
    clarification_rounds: int = 0

    buyer_context: dict[str, Any] | None = None
    assessments: list[dict[str, Any]] = Field(default_factory=list)
    shortlist: list[str] = Field(default_factory=list)

    draft_text: str = ""
    evaluation: dict[str, Any] | None = None
    proposal_id: str = ""
    approved: bool | None = None
    revision_requested: bool = False
    revisions: int = 0

    response: str = ""
    error: str = ""
    tool_calls: int = 0
    visited_nodes: list[str] = Field(default_factory=list)
    transitions: list[dict[str, str]] = Field(default_factory=list)

    @property
    def paused(self) -> bool:
        return self.status in PAUSED

    def public_result(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "response": self.response,
            "spec": self.spec,
            "shortlist": self.shortlist,
            "proposal_id": self.proposal_id,
            "tool_calls": self.tool_calls,
            "visited_nodes": self.visited_nodes,
            "error": self.error,
        }
