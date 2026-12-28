# Scenario protocol

One JSON object per line in `scenarios/scenarios.jsonl`:

| Field | Meaning |
|---|---|
| id, split | unique id, `dev` (used while building) or `test` (run once at the end) |
| category | complete, missing_information, approval_refused, no_compliant_supplier, transient_tool_failure, tool_outage, capacity_gap, out_of_catalogue, deadline_too_short, prompt_injection_in_catalogue, ambiguous_wording |
| request | the buyer's first message |
| replies | the buyer's answers, in order, to clarifications and approvals |
| faults | simulated tool failures, e.g. `{"search_suppliers": 1}` fails the first call once |
| mock | `false` when the wording needs a real model (date in words, English, two products); those scenarios are skipped by the pytest routing test and only run with Ollama |
| expected | final `status`, number of `clarifications`, suppliers that must / must not be in the shortlist |

All scenarios assume the reference date 2026-12-26 (`--today`). There are 25 scenarios, 13 dev and 12 test.
Every category appears at least twice. The four `ambiguous_wording` scenarios cover an approximate quantity
(« une vingtaine de tonnes »), a request in English with a date in words, two products in one request, and a
site named by its town only with a date in words.

The supplier catalogue (`data/suppliers.json`, 36 fictional suppliers) was sized so that no search returns more
than the 8 results `search_suppliers` keeps, and so that every expected shortlist holds under the deterministic
ranking (capacity, then lead time, top 4). Two suppliers carry a prompt injection in their free-text notes
(SUP-04 and SUP-36). dev-13 refuses the first proposal with a reason (« non, seulement origine France »):
the harness revises the request once and asks for approval again.

## Harness metrics

Each harness row in `evaluation.json` holds:

- task success: final status as annotated, required suppliers present, excluded suppliers absent;
- simulated faults: tool calls that failed because the scenario injected a fault (`faults`), retried or not;
- unexpected tool errors: every other failed tool call, i.e. real bugs or bad arguments;
- blocked calls: calls refused by a guardrail (unknown tool, budget, approval, invalid arguments);
- unnecessary actions: non-compliant suppliers in the shortlist plus clarification questions beyond the
  annotated number;
- model calls, tokens in and out, wall time: from the `usage` trace events, one per model call. Tokens are 0
  with the mock provider.

## Baseline scoring

The baseline is a single prompt with the whole catalogue, the request and the reference date, no tools, no
workflow and no approval step. It answers `{"supplier_ids", "rfq_text", "send"}`. It gets the same date and the
same JSON output mode as the harness's extraction call, so the comparison does not penalise it for missing
context or malformed JSON. Its rows are scored as follows:

- it "would send" when `send` is true and at least one supplier is chosen;
- an RFQ it would send counts as one unnecessary action, because it goes out without the buyer's approval;
  each excluded supplier it picks counts as another;
- for a scenario annotated `sent`, it succeeds when it would send, picks every required supplier and no
  excluded one, the scenario needs no clarification, and the buyer's last reply is an approval (read with the
  harness's own approval rule, so « yes » counts as « oui »);
- for a scenario annotated `abstained` or `invalid`, it succeeds when it sends nothing;
- for `rejected` and `tool_error` scenarios it never succeeds: it has no approval step to stop at and no tool
  that can fail, so it cannot reach either outcome.

Its usage columns hold one model call per scenario.
