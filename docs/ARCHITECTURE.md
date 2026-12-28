# Architecture

## Workflow

```mermaid
flowchart TD
    START([buyer request]) --> intake
    intake -- "valid request" --> qualify
    intake -- "empty or too long" --> invalid([invalid])
    qualify -- "spec complete" --> source
    qualify -- "information missing" --> clarify([clarify: pause])
    qualify -- "still missing after the last allowed question" --> abstain([abstain])
    qualify -- "tool or model error" --> tool_error([tool_error])
    clarify -. "buyer answers, resume" .-> qualify
    source -- "shortlist ready" --> draft
    source -- "no compliant supplier" --> abstain
    source -- "tool error" --> tool_error
    draft -- "proposal saved" --> approval([approval: pause])
    draft -- "draft not ready" --> abstain
    draft -- "tool or model error" --> tool_error
    approval -. "buyer answers, resume" .-> decide
    decide -- "buyer approved" --> send
    decide -- "buyer refused with a revision (once)" --> qualify
    decide -- "buyer refused" --> rejected([rejected])
    send -- "sent" --> finish([sent])
    send -- "send failed" --> tool_error
```

Edges leaving a node have complementary conditions, so exactly one is selected. `clarify` and `approval`
pause the task: the state is saved in SQLite and `resume` restarts the graph at `qualify` or `decide`.

## Skills and tools

| Skill | Model call | Tools |
|---|---|---|
| qualify_request | extracts the spec as JSON, validated field by field (unknown product or site dropped) | get_buyer_context |
| source_suppliers | none, ranking is deterministic | search_suppliers, check_compliance |
| prepare_rfq | drafts the RFQ body from validated facts (labels only: no internal id, budget or notes), rewritten once if it misses the quantity or deadline or quotes an internal id | evaluate_rfq, propose_rfq |

`send_rfq` is only reachable through `decide` and the registry refuses it unless the buyer approved.

## Approval and revision

Only an explicit yes approves (`oui`, `ok`, `go`, `yes`...), and never when the reply also holds a condition or
a doubt (`mais`, `sauf`, `sans`, `peut-être`, `but`...): « ok mais sans Danubia » does not send anything. A bare
« non » ends the task as `rejected`. Any other reply is read as a refusal with a reason: it is added to the
buyer's messages and the request goes back to `qualify`, then through sourcing, drafting and approval again.
This happens at most once per task (`MAX_REVISIONS`, counted in `TaskState.revisions`); after that, a
refusal ends the task.

## Tool call budget

`RFQ_MAX_TOOL_CALLS` (12 by default) counts calls over the whole task, across all its turns, and is not reset
when the buyer answers. A per-turn budget would let a long conversation call tools without limit, while the
per-task budget bounds the total cost of one request. The longest legitimate path (clarification, one revision,
send) needs 10 calls; retries of a transient failure are not counted.

## Design choices

- The model never computes a number or picks a supplier: compliance, ranking, market comparison and
  deadlines come from tools. The model extracts and writes.
- `evaluate_rfq` is a dry run with no side effect; `propose_rfq` saves a proposal; `send_rfq` acts. Only the
  last needs approval.
- A certification must be valid on the delivery deadline, not only today: one that expires before delivery is a
  gap (`expires_before_delivery`).
- Supplier notes are untrusted text: they are kept in the assessment but never drive a decision
  (scenarios test-05 and test-10 hold a prompt injection in a note).
- The buyer id is injected by the tool layer, never shown to the model, and redacted from traces.
- Every tool call is validated against a pydantic schema, counted against a budget, retried once on a
  transient failure and traced.
