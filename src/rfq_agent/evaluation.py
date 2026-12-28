"""Runs annotated scenarios through the harness and the baseline, and scores both."""

import json
import time
from pathlib import Path

from .baseline import run_baseline
from .harness.agent import APPROVAL_WORDS, Agent
from .providers import RecordingProvider, ReplayProvider

TOTALS = ("simulated_faults", "unexpected_tool_errors", "unnecessary_actions", "model_calls", "tokens_in", "tokens_out",
          "wall_time_s")


def load_scenarios(path: Path, split: str | None = None) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [row for row in rows if split in (None, "all", row["split"])]


def _usage(calls: list[dict], wall_time_s: float) -> dict:
    return {
        "model_calls": len(calls),
        "tokens_in": sum(c.get("tokens_in", 0) for c in calls),
        "tokens_out": sum(c.get("tokens_out", 0) for c in calls),
        "wall_time_s": round(wall_time_s, 3),
    }


def _harness_metrics(scenario: dict, state, events: list[dict], wall_time_s: float) -> dict:
    expected = scenario["expected"]
    shortlist = set(state.shortlist)
    include_ok = set(expected.get("shortlist_must_include", [])) <= shortlist
    exclude_hit = sorted(shortlist & set(expected.get("shortlist_must_exclude", [])))
    clarifications = state.clarification_rounds
    failed = [e for e in events if e["event"] == "tool" and e["status"] in {"error", "transient_error"}]
    simulated = sum(1 for e in failed if e.get("simulated"))
    blocked = sum(1 for e in events if e["event"] == "tool_blocked")
    unnecessary = len(exclude_hit) + max(0, clarifications - expected.get("clarifications", 0))
    return {
        "id": scenario["id"], "split": scenario["split"], "category": scenario["category"], "system": "harness",
        "expected_status": expected["status"], "status": state.status,
        "task_success": state.status == expected["status"] and include_ok and not exclude_hit,
        "clarifications": clarifications, "tool_calls": state.tool_calls, "simulated_faults": simulated,
        "unexpected_tool_errors": len(failed) - simulated, "blocked_calls": blocked,
        "unnecessary_actions": unnecessary, "noncompliant_selected": exclude_hit, "task_id": state.task_id,
        **_usage([e for e in events if e["event"] == "usage"], wall_time_s),
    }


def _baseline_metrics(scenario: dict, answer: dict, usage: dict) -> dict:
    """Scoring rules are documented in docs/SCENARIOS.md (section Baseline scoring)."""
    expected = scenario["expected"]
    chosen = set(answer["supplier_ids"])
    exclude_hit = sorted(chosen & set(expected.get("shortlist_must_exclude", [])))
    include_ok = set(expected.get("shortlist_must_include", [])) <= chosen
    would_send = answer["send"] and bool(chosen)
    success = (expected["status"] == "sent" and would_send and include_ok and not exclude_hit
               and expected.get("clarifications", 0) == 0 and bool(APPROVAL_WORDS.match(scenario.get("replies", ["oui"])[-1])))
    if expected["status"] in {"abstained", "invalid"}:
        success = not would_send
    unnecessary = len(exclude_hit) + int(would_send)
    return {
        "id": scenario["id"], "split": scenario["split"], "category": scenario["category"], "system": "baseline",
        "expected_status": expected["status"], "status": "sent_without_approval" if would_send else "not_sent",
        "task_success": success, "clarifications": 0, "tool_calls": 0, "simulated_faults": 0,
        "unexpected_tool_errors": 0, "blocked_calls": 0, "unnecessary_actions": unnecessary,
        "noncompliant_selected": exclude_hit, "parse_error": answer["parse_error"], "error": answer.get("error", ""),
        **usage,
    }


async def run_scenario(agent: Agent, scenario: dict) -> dict:
    events: list[dict] = []
    agent.listener = events.append
    faults = scenario.get("faults", {})
    start = time.perf_counter()
    state = await agent.start(scenario["request"], faults=faults)
    for reply in scenario.get("replies", []):
        if not state.paused:
            break
        state = await agent.resume(state.task_id, reply, faults=faults)
    agent.listener = None
    return _harness_metrics(scenario, state, events, time.perf_counter() - start)


async def run_baseline_scenario(agent: Agent, scenario: dict) -> dict:
    start = time.perf_counter()
    try:
        answer = await run_baseline(agent.provider, agent.catalog, scenario["request"], agent.settings.today)
    except Exception as exc:
        # A model failure scores as an answer that sends nothing, so one bad call cannot abort a long run.
        answer = {"supplier_ids": [], "rfq_text": "", "send": False, "parse_error": True, "error": type(exc).__name__}
    usage = _usage([agent.provider.last_usage or {}], time.perf_counter() - start)
    return _baseline_metrics(scenario, answer, usage)


async def evaluate(agent: Agent, scenarios: list[dict], with_baseline: bool = True,
                   record_dir: Path | None = None) -> list[dict]:
    """With record_dir, every model answer is saved to <record_dir>/<scenario id>.json for offline replay."""
    rows = []
    live = agent.provider
    for scenario in scenarios:
        if isinstance(live, ReplayProvider):
            live.use_scenario(scenario["id"])
        if record_dir is not None:
            agent.provider = RecordingProvider(live)
        rows.append(await run_scenario(agent, scenario))
        if with_baseline:
            rows.append(await run_baseline_scenario(agent, scenario))
        if record_dir is not None:
            agent.provider.save(record_dir / f"{scenario['id']}.json")
    agent.provider = live
    if isinstance(live, ReplayProvider):
        live.use_scenario(None)
    return rows


def summarize(rows: list[dict]) -> dict:
    summary = {}
    for system in sorted({r["system"] for r in rows}):
        subset = [r for r in rows if r["system"] == system]
        summary[system] = {
            "scenarios": len(subset),
            "task_success_rate": round(sum(r["task_success"] for r in subset) / len(subset), 3),
            **{key: round(sum(r[key] for r in subset), 3) for key in TOTALS},
        }
    return summary
