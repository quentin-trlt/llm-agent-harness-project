from datetime import date
from pathlib import Path

import pytest

from rfq_agent.config import Settings
from rfq_agent.evaluation import load_scenarios, run_scenario
from rfq_agent.harness.agent import APPROVAL_WORDS, Agent

# Scenarios with "mock": false use wordings only a real model understands (dates in words, English, two products).
SCENARIOS = [s for s in load_scenarios(Path("scenarios/scenarios.jsonl"), "all") if s.get("mock", True)]


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    return Agent(Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26)))


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
async def test_scenario_routes_as_annotated(agent, scenario):
    row = await run_scenario(agent, scenario)
    assert row["task_success"], row


async def test_paused_task_resumes_from_sqlite(agent, tmp_path):
    state = await agent.start("Je cherche du sucre pour l'usine de Nantes.")
    assert state.status == "awaiting_clarification"
    fresh = Agent(agent.settings)
    resumed = await fresh.resume(state.task_id, "25 tonnes pour le 2027-01-31")
    assert resumed.status == "awaiting_approval"
    assert resumed.proposal_id


async def test_no_send_without_approval(agent):
    state = await agent.start("40 t de sucre blanc pour Nantes avant le 2027-02-10.")
    state = await agent.resume(state.task_id, "non")
    assert state.status == "rejected"
    assert "send" not in state.visited_nodes


@pytest.mark.parametrize("reply", ["oui", "Oui, envoyez.", "ok", "go", "yes", "validé"])
def test_explicit_yes_approves(reply):
    assert APPROVAL_WORDS.match(reply)


@pytest.mark.parametrize("reply", [
    "ok mais sans Danubia", "oui sauf SUP-04", "peut-être", "oui, peut-être", "pas encore", "non", "yes but not today", "",
])
def test_ambiguous_or_negative_replies_never_approve(reply):
    assert not APPROVAL_WORDS.match(reply)


async def test_ambiguous_reply_never_sends(agent):
    state = await agent.start("40 t de sucre blanc pour Nantes avant le 2027-02-10.")
    state = await agent.resume(state.task_id, "ok mais sans Danubia")
    assert state.status == "awaiting_approval"
    assert "send" not in state.visited_nodes


async def test_refusal_with_reason_revises_once(agent):
    state = await agent.start("20 t de farine T55 pour Lyon avant le 2027-02-15.")
    assert "SUP-04" in state.shortlist
    state = await agent.resume(state.task_id, "non, seulement origine France")
    assert state.status == "awaiting_approval"
    assert state.revisions == 1 and "SUP-04" not in state.shortlist
    state = await agent.resume(state.task_id, "non, plutôt la semaine prochaine")
    assert state.status == "rejected"
    assert state.revisions == 1


def test_baseline_counts_an_english_approval():
    from rfq_agent.evaluation import _baseline_metrics

    scenario = {"id": "dev-12", "split": "dev", "category": "ambiguous_wording", "replies": ["yes"],
                "expected": {"status": "sent", "clarifications": 0, "shortlist_must_include": ["SUP-08"]}}
    answer = {"supplier_ids": ["SUP-08"], "rfq_text": "", "send": True, "parse_error": False}
    assert _baseline_metrics(scenario, answer, {})["task_success"]
