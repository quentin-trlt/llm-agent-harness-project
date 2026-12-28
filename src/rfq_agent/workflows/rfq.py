"""The RFQ preparation workflow: nodes and mutually exclusive edges."""

from ..harness.graph import Edge, WorkflowGraph
from ..harness.state import TaskState

MAX_REQUEST_CHARS = 2000
MAX_REVISIONS = 1


async def intake(state: TaskState, runtime) -> TaskState:
    valid = 0 < len(state.request.strip()) <= MAX_REQUEST_CHARS
    if not valid:
        state.status = "invalid"
        state.response = "La demande est vide ou trop longue."
    runtime.tracer.record("request_checked", valid=valid, chars=len(state.request))
    return state


async def _run_skill(name: str, state: TaskState, runtime) -> TaskState:
    try:
        await runtime.skills.get(name).run(state, runtime)
    except Exception as exc:
        state.error = type(exc).__name__
        runtime.tracer.record("node_error", skill=name, error_type=state.error, message=str(exc))
    return state


async def qualify(state: TaskState, runtime) -> TaskState:
    state.error = ""
    state.revision_requested = False
    return await _run_skill("qualify_request", state, runtime)


async def clarify(state: TaskState, runtime) -> TaskState:
    state.clarification_rounds += 1
    state.status = "awaiting_clarification"
    state.response = state.clarification_question
    return state


async def source(state: TaskState, runtime) -> TaskState:
    return await _run_skill("source_suppliers", state, runtime)


async def draft(state: TaskState, runtime) -> TaskState:
    return await _run_skill("prepare_rfq", state, runtime)


async def approval(state: TaskState, runtime) -> TaskState:
    state.status = "awaiting_approval"
    names = {a["supplier_id"]: a["name"] for a in state.assessments}
    recipients = ", ".join(names.get(s, s) for s in state.shortlist)
    excluded = [f"{a['name']} ({', '.join(g['key'] + ' ' + g['status'] for g in a['gaps'])})"
                for a in state.assessments if not a["compliant"]]
    state.response = (
        f"Appel d'offres {state.proposal_id} prêt pour : {recipients}.\n"
        + (f"Fournisseurs écartés : {'; '.join(excluded)}.\n" if excluded else "")
        + (f"Points d'attention : {'; '.join(state.evaluation['issues'])}.\n" if state.evaluation["issues"] else "")
        + "\n" + state.draft_text + "\n\nValidez-vous l'envoi ? (oui / non)"
    )
    return state


async def decide(state: TaskState, runtime) -> TaskState:
    """A refusal that gives a reason ("non, seulement origine France") reopens the request once."""
    state.revision_requested = state.revision_requested and not state.approved and state.revisions < MAX_REVISIONS
    if state.revision_requested:
        state.revisions += 1
    runtime.tracer.record("approval_decision", approved=state.approved, revision=state.revision_requested,
                          revisions=state.revisions)
    return state


async def send(state: TaskState, runtime) -> TaskState:
    try:
        runtime.tools.invoke("send_rfq", {"proposal_id": state.proposal_id})
        state.status = "sent"
        state.response = f"Appel d'offres {state.proposal_id} envoyé à {len(state.shortlist)} fournisseur(s)."
    except Exception as exc:
        state.error = type(exc).__name__
        runtime.tracer.record("node_error", node="send", error_type=state.error, message=str(exc))
    return state


async def rejected(state: TaskState, runtime) -> TaskState:
    state.status = "rejected"
    state.response = "Envoi annulé : l'appel d'offres reste enregistré comme proposition, rien n'a été envoyé."
    return state


async def abstain(state: TaskState, runtime) -> TaskState:
    state.status = "abstained"
    if state.missing_fields:
        reason = f"informations toujours manquantes après {state.clarification_rounds} question(s) : {', '.join(state.missing_fields)}"
    elif not state.shortlist:
        reason = "aucun fournisseur conforme" + (
            " : " + "; ".join(f"{a['name']} ({', '.join(g['key'] + ' ' + g['status'] for g in a['gaps'])})" for a in state.assessments)
            if state.assessments else " ne livre ce produit sur ce site"
        )
    else:
        reason = "brouillon non conforme : " + "; ".join((state.evaluation or {}).get("issues", []))
    state.response = f"Je ne peux pas préparer cet appel d'offres : {reason}. Un acheteur doit reprendre la main."
    return state


async def tool_error(state: TaskState, runtime) -> TaskState:
    state.status = "tool_error"
    state.response = f"Arrêt sûr après une erreur ({state.error}). Aucun envoi n'a été fait."
    return state


async def invalid(state: TaskState, runtime) -> TaskState:
    return state


def build_rfq_graph(max_steps: int, max_clarifications: int) -> WorkflowGraph:
    nodes = {
        "intake": intake, "qualify": qualify, "clarify": clarify, "source": source, "draft": draft,
        "approval": approval, "decide": decide, "send": send, "rejected": rejected,
        "abstain": abstain, "tool_error": tool_error, "invalid": invalid,
    }

    def has_error(s: TaskState) -> bool:
        return bool(s.error)

    def max_rounds(s: TaskState) -> bool:
        return s.clarification_rounds >= max_clarifications

    edges = [
        Edge("intake", "qualify", "valid request", lambda s: s.status != "invalid"),
        Edge("intake", "invalid", "empty or too long", lambda s: s.status == "invalid"),
        Edge("qualify", "tool_error", "tool or model error", has_error),
        Edge("qualify", "clarify", "information missing", lambda s: not s.error and bool(s.missing_fields) and not max_rounds(s)),
        Edge("qualify", "abstain", "still missing after the last allowed question", lambda s: not s.error and bool(s.missing_fields) and max_rounds(s)),
        Edge("qualify", "source", "spec complete", lambda s: not s.error and not s.missing_fields),
        Edge("source", "tool_error", "tool error", has_error),
        Edge("source", "abstain", "no compliant supplier", lambda s: not s.error and not s.shortlist),
        Edge("source", "draft", "shortlist ready", lambda s: not s.error and bool(s.shortlist)),
        Edge("draft", "tool_error", "tool or model error", has_error),
        Edge("draft", "abstain", "draft not ready", lambda s: not s.error and not s.proposal_id),
        Edge("draft", "approval", "proposal saved", lambda s: not s.error and bool(s.proposal_id)),
        Edge("decide", "send", "buyer approved", lambda s: s.approved is True),
        Edge("decide", "qualify", "buyer refused with a revision", lambda s: s.approved is not True and s.revision_requested),
        Edge("decide", "rejected", "buyer refused", lambda s: s.approved is not True and not s.revision_requested),
        Edge("send", "tool_error", "send failed", has_error),
        Edge("send", "finish", "sent", lambda s: not s.error),
    ]
    nodes["finish"] = invalid
    terminal = {"clarify", "approval", "rejected", "abstain", "tool_error", "invalid", "finish"}
    return WorkflowGraph(nodes, edges, terminal, max_steps)
