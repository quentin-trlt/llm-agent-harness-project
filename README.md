# RFQ preparation agent (GenAI project 1: Domain Specific Agent Harness)

An agent harness that helps a food-industry buyer prepare a request for quotation (RFQ). It qualifies the
request, asks for missing information, sources compliant suppliers from a catalogue, drafts the RFQ, and
sends it only after the buyer approves. The model extracts and writes; every number, compliance check and
supplier choice comes from deterministic tools.

The buyer, suppliers and scenarios are fictional. Market prices come from the public EU Agri-food Data
Portal (agridata.ec.europa.eu), monthly averages in EUR/t; products without a public series keep
fictional prices. No private company or customer data is used.

## Requirements

- Python 3.11 or later (the lock pins 3.14 through `.python-version`); [uv](https://docs.astral.sh/uv/) recommended
- For real runs: [Ollama](https://ollama.com) with `qwen3:4b-instruct` (about 2.5 GB). The mock provider and the
  replay provider need nothing.

## Setup

```bash
cd Project_RFQ_Agent
uv sync --all-extras                      # .venv with the exact versions of uv.lock (core + streamlit + pytest)
source .venv/bin/activate
python -m pytest                          # mock provider, no model or network needed
python -m pytest -m ollama                # optional live checks, need Ollama and the model
```

Without uv, `requirements.lock` holds the same pinned versions:

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.lock && python -m pip install -e . --no-deps
```

Configuration is read from environment variables (the code does not load `.env` by itself):

```bash
cp .env.example .env                      # edit if needed
set -a && source .env && set +a
```

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `mock` | `mock` (deterministic rules, for tests), `ollama`, or `replay` (recorded Ollama answers, offline) |
| `OLLAMA_MODEL` | `qwen3:4b-instruct` | model used when `LLM_PROVIDER=ollama` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server |
| `OLLAMA_NUM_CTX` | 16384 | context window; Ollama's default of 4096 tokens rejects the baseline prompt |
| `RFQ_TODAY` | today | reference date for certificate expiry and lead times (`YYYY-MM-DD`) |
| `RFQ_DATA_DIR` | `data` | catalogue folder |
| `RFQ_ARTIFACTS_DIR` | `artifacts` | traces, SQLite state, evaluation results |
| `RFQ_REPLAY_DIR` | `artifacts/replay` | recorded model answers served by `LLM_PROVIDER=replay` |
| `RFQ_MAX_NODE_VISITS` | 12 | node visits per turn before the graph stops |
| `RFQ_MAX_TOOL_CALLS` | 12 | tool calls per task, across all its turns (a path with one revision uses 10) |
| `RFQ_MAX_SHORTLIST` | 4 | suppliers consulted per RFQ |
| `RFQ_MAX_CLARIFICATIONS` | 2 | questions asked before abstaining |

Real model:

```bash
ollama pull qwen3:4b-instruct             # the Ollama app (or `ollama serve`) must be running
export LLM_PROVIDER=ollama
```

Use an instruct model. Thinking-only models such as the current `qwen3:4b` tag (Qwen3-4B-Thinking-2507) cannot
turn their reasoning off: they spent 80 to 180 s per call and drafts hit the HTTP timeout
(`artifacts/results/model_selection/`).

Offline replay: `scripts/run_eval.sh` with Ollama records every model answer in `artifacts/replay/`, one file per
scenario. `LLM_PROVIDER=replay` serves them back, so the evaluation, the notebook and the demo scenarios run
without Ollama. During an evaluation each scenario gets the answers recorded for it, in order; elsewhere
the first recorded answer to the prompt is served. A prompt that was never recorded (another request or reply, another `--today`) stops the task
in `tool_error` instead of guessing.

## Usage

```bash
# start a task; prints the task id, its status and the agent's answer
rfq-agent run "Nous avons besoin de 30 t de farine T55 livrées à Lyon avant le 2027-01-20." --today 2026-12-26

# answer a paused task: a clarification, or "oui" / "non" to the approval
rfq-agent resume <task_id> "oui" --today 2026-12-26

# harness vs baseline on the annotated scenarios (dev, test or all)
rfq-agent evaluate --split dev
rfq-agent evaluate --split all --record artifacts/replay   # also save every model answer for replay
bash scripts/run_eval.sh                  # both splits, writes artifacts/<provider>/evaluation_<split>.json
LLM_PROVIDER=replay rfq-agent evaluate --split all          # rerun the recorded Ollama evaluation offline

# rebuild data/market_prices.csv from the EU Agri-food Data Portal (public API, cached in data/raw/agridata/)
rfq-agent fetch-prices --from-year 2025
rfq-agent fetch-prices --from-year 2025 --offline   # rebuild from the cache only

# demo UI: scenario picker, chat, Valider / Refuser buttons, supplier table, trace timeline
streamlit run app/streamlit_app.py
LLM_PROVIDER=replay streamlit run app/streamlit_app.py     # same, with the recorded answers
```

A task ends in one of these statuses: `awaiting_clarification` or `awaiting_approval` (paused, resume it),
`sent`, `rejected`, `abstained`, `tool_error`, `invalid`.

Outputs, all under `RFQ_ARTIFACTS_DIR`:

- `traces.jsonl`: one event per line (nodes, transitions, tool calls, skills, blocked calls, errors, and one
  `usage` event per model call with tokens and latency);
- `state.sqlite`: task states and RFQ proposals, which is how a paused task resumes;
- `evaluation_*.json`: per-scenario rows and a summary per system.

## How it works

```
request -> intake -> qualify --(missing info)--> clarify [pause] --(reply)--> qualify
                        |
                        +--> source --(no compliant supplier)--> abstain
                               |
                               +--> draft --> approval [pause] --(oui)--> send -> sent
                                                              +--(non)--> rejected
                                                              \--(non + reason, once)--> qualify
any tool or model error (after one retry) --> tool_error
```

Full diagram, skills, tools and design choices: `docs/ARCHITECTURE.md`.
Scenario format and metrics: `docs/SCENARIOS.md`.

## Data

| File | Content |
|---|---|
| `data/buyer.json` | fictional buyer, its two delivery sites and default certification (IFS Food) |
| `data/products.json` | 5 products with the aliases buyers use |
| `data/suppliers.json` | 36 suppliers: offers, capacity, lead time, regions served, certifications with expiry dates, free-text notes (untrusted, two hold a prompt injection) |
| `data/market_prices.csv` | monthly market price per product in EUR/t, with its `source` (`agridata` or `fictional`) |
| `data/agridata_series.json` | which public series stands for each product: endpoint, query parameters, row filters |
| `data/raw/agridata/` | cached raw answers of the portal, so prices rebuild offline |
| `data/market_prices_fictional.csv` | fallback prices for products with no public series (chocolate) |
| `scenarios/scenarios.jsonl` | 25 annotated scenarios (13 dev, 12 test), reference date 2026-12-26 |

## Structure

```
data/                 fictional catalogue
scenarios/            annotated scenarios (JSONL)
src/rfq_agent/
  config.py           settings and execution limits
  schemas.py          RfqSpec, ComplianceGap, SupplierAssessment, RfqEvaluation
  providers.py        mock and Ollama providers, JSON extraction
  harness/            state, SQLite store, workflow graph, context builder, tracing, start/resume
  tools/              registry (guardrails) + catalogue tools + RFQ tools
  skills/             qualify_request, source_suppliers, prepare_rfq + registry
  workflows/rfq.py    nodes and edges
  data_sources/       agridata.py: public market prices, monthly EUR/t
  baseline.py         single-prompt assistant used for comparison
  evaluation.py       scenario runner and metrics
  cli.py              rfq-agent command
app/streamlit_app.py  demo UI
tests/                tools, guardrails, scenario routing, approval and revision, replay, app, live Ollama (opt-in)
docs/                 architecture, scenario protocol
report/               report (rapport.tex, built with `tectonic -X compile report/rapport.tex`); figures and
                      tables rebuilt from artifacts/results/ollama by `python scripts/make_figures.py`
notebooks/            evaluation notebook (runs from artifacts/results/, no model needed)
artifacts/results/    committed evaluation results and traces used in the report
artifacts/replay/     recorded Ollama answers for LLM_PROVIDER=replay
TODO.md               remaining work
```

## Troubleshooting

- `URLError` / connection refused with `LLM_PROVIDER=ollama`: the Ollama app or `ollama serve` is not running.
- `HTTP Error 400 ... exceeds the available context size`: raise `OLLAMA_NUM_CTX`.
- `CERTIFICATE_VERIFY_FAILED` in `fetch-prices`: the code already uses the `certifi` bundle; reinstall the
  dependencies if `certifi` is missing.
- A task ends in `tool_error`: read the last `node_error` event in `traces.jsonl` for the cause.
- `fetch-prices` keeps 0 months for a product: open its raw answer in `data/raw/agridata/` and fix the
  filters in `data/agridata_series.json` (product names must match exactly).
- Scenario results change from one day to the next: pass `--today 2026-12-26` (or set `RFQ_TODAY`).

## Team and use of AI tools

Bahiya Taharraoui, Anthony Vang, Noé Spychala and Quentin Tarlet.

To fill in: who did what, and how AI tools were used (required in the report).
