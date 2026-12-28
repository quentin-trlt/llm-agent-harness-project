import json
from datetime import date
from pathlib import Path

import pytest

from rfq_agent.config import Settings
from rfq_agent.evaluation import evaluate, load_scenarios, run_scenario
from rfq_agent.harness.agent import Agent
from rfq_agent.providers import ReplayMiss, ReplayProvider, prompt_key

SCENARIOS = {s["id"]: s for s in load_scenarios(Path("scenarios/scenarios.jsonl"), "all")}
STABLE_KEYS = ("event", "node", "tool", "status", "from", "to", "skill", "shortlist", "missing", "task")


def _agent(tmp_path, monkeypatch, provider: str, replay_dir: Path | None = None) -> Agent:
    monkeypatch.setenv("LLM_PROVIDER", provider)
    overrides = {"replay_dir": replay_dir} if replay_dir else {}
    return Agent(Settings.from_env(artifacts_dir=tmp_path / provider, today=date(2026, 12, 26), **overrides))


def _shape(events: list[dict]) -> list[tuple]:
    return [tuple(e.get(key) for key in STABLE_KEYS) for e in events if e["event"] != "proposal"]


async def test_replayed_run_gives_the_same_trace(tmp_path, monkeypatch):
    scenarios = [SCENARIOS["dev-02"], SCENARIOS["dev-13"]]
    recorded = _agent(tmp_path, monkeypatch, "mock")
    rows = await evaluate(recorded, scenarios, record_dir=tmp_path / "replay")
    assert sorted(p.name for p in (tmp_path / "replay").glob("*.json")) == ["dev-02.json", "dev-13.json"]

    replayed = _agent(tmp_path, monkeypatch, "replay", tmp_path / "replay")
    replay_rows = await evaluate(replayed, scenarios)
    stable = ("id", "system", "status", "task_success", "model_calls", "tool_calls")
    assert [{k: r[k] for k in stable} for r in replay_rows] == [{k: r[k] for k in stable} for r in rows]

    live_events, replay_events = [], []
    recorded.listener = live_events.append
    replayed.listener = replay_events.append
    for agent in (recorded, replayed):
        state = await agent.start(SCENARIOS["dev-02"]["request"])
        await agent.resume(state.task_id, SCENARIOS["dev-02"]["replies"][0])
    assert _shape(replay_events) == _shape(live_events)


async def test_unrecorded_prompt_fails_safely(tmp_path, monkeypatch):
    await evaluate(_agent(tmp_path, monkeypatch, "mock"), [SCENARIOS["dev-01"]], record_dir=tmp_path / "replay")
    replayed = _agent(tmp_path, monkeypatch, "replay", tmp_path / "replay")
    row = await run_scenario(replayed, SCENARIOS["dev-05"] | {"request": "35 t de sucre pour Nantes avant le 2027-02-11."})
    assert row["status"] == "tool_error"
    with pytest.raises(ReplayMiss):
        await replayed.provider.generate("TASK: DRAFT_RFQ", "never recorded")


def test_empty_replay_folder_is_refused(tmp_path):
    with pytest.raises(FileNotFoundError):
        ReplayProvider(tmp_path)


def _write(folder: Path, scenario_id: str, answers: list[str]) -> None:
    key = prompt_key("TASK: DRAFT_RFQ", "same prompt", False)
    calls = [{"key": key, "answer": a, "usage": {"tokens_out": len(a)}} for a in answers]
    (folder / f"{scenario_id}.json").write_text(json.dumps({"provider": "ollama:x", "calls": calls}))


async def test_identical_prompts_get_the_answer_of_their_own_scenario(tmp_path):
    _write(tmp_path, "dev-05", ["answer of dev-05"])
    _write(tmp_path, "test-01", ["first answer of test-01", "second answer of test-01"])
    replay = ReplayProvider(tmp_path)
    ask = lambda: replay.generate("TASK: DRAFT_RFQ", "same prompt")  # noqa: E731

    assert await ask() == "answer of dev-05"
    replay.use_scenario("test-01")
    assert [await ask(), await ask(), await ask()] == ["first answer of test-01", "second answer of test-01",
                                                       "second answer of test-01"]
    replay.use_scenario("dev-05")
    assert await ask() == "answer of dev-05"
    assert replay.last_usage == {"tokens_out": len("answer of dev-05")}
    replay.use_scenario("dev-99")
    with pytest.raises(ReplayMiss, match="scenario dev-99"):
        await ask()
