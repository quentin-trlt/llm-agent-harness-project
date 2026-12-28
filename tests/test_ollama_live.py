"""Live checks against a local Ollama server. Skipped by default; run with: python -m pytest -m ollama"""

import json
from datetime import date
from pathlib import Path
from urllib.request import urlopen

import pytest

from rfq_agent.config import Settings
from rfq_agent.evaluation import load_scenarios, run_scenario
from rfq_agent.harness.agent import Agent

pytestmark = pytest.mark.ollama
SCENARIOS = {s["id"]: s for s in load_scenarios(Path("scenarios/scenarios.jsonl"), "all")}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    settings = Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26))
    try:
        with urlopen(f"{settings.ollama_base_url}/api/tags", timeout=5) as response:
            models = {m["name"] for m in json.loads(response.read())["models"]}
    except OSError:
        pytest.skip("Ollama is not running")
    if settings.model not in models:
        pytest.skip(f"model {settings.model} is not pulled")
    return Agent(settings)


@pytest.mark.parametrize("scenario_id", ["dev-01", "dev-02", "dev-12"])
async def test_live_scenario(agent, scenario_id):
    row = await run_scenario(agent, SCENARIOS[scenario_id])
    assert row["task_success"], row
