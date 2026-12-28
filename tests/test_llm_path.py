import io
import json
from datetime import date

import pytest

from rfq_agent import providers
from rfq_agent.config import Settings
from rfq_agent.evaluation import run_scenario, summarize
from rfq_agent.harness.agent import Agent
from rfq_agent.harness.context import draft_prompt, extraction_prompt
from rfq_agent.providers import MockProvider, OllamaProvider, extract_json
from rfq_agent.schemas import RfqSpec
from rfq_agent.skills.prepare_rfq import _draft_problem, _grounded
from rfq_agent.skills.qualify_request import certification_in_request

SPEC = RfqSpec(product_id="P-FARINE-T55", quantity_t=30, delivery_site_id="SITE-LYON", deadline=date(2027, 1, 20))


@pytest.mark.parametrize("body", [
    "Nous recherchons 30 t de farine, livraison au plus tard le 2027-01-20.",
    "Nous recherchons 30 tonnes de farine, livraison au plus tard le 20 janvier 2027.",
    "Quantité : 30 t. Date limite : 20/01/2027.",
    "Nous recherchons 30 t, livrées avant le 20 Janvier 2027.",
])
def test_grounded_accepts_iso_and_french_dates(body):
    assert _grounded(body, SPEC)


def test_grounded_accepts_first_of_month():
    spec = SPEC.model_copy(update={"deadline": date(2027, 2, 1)})
    assert _grounded("30 t pour le 1er février 2027", spec)


@pytest.mark.parametrize("body", [
    "Nous recherchons 30 t de farine, livraison rapide.",
    "Nous recherchons de la farine pour le 20 janvier 2027.",
    "Nous recherchons 30 t pour le 21 janvier 2027.",
    "Nous recherchons 300 t de farine pour le 20 janvier 2027.",
    "Nous recherchons 3 t de farine pour le 2027-01-20, soit 30 palettes.",
])
def test_grounded_rejects_missing_or_wrong_facts(body):
    assert not _grounded(body, SPEC)


@pytest.mark.parametrize("body, expected", [
    ("Farine de blé T55 à livrer le 2027-01-20.", False),
    ("Farine de blé T55 à livrer le 20 janvier 2027.", False),
    ("Quantité : 20,0 tonnes. Date limite : 20 janvier 2027.", True),
    ("20.5 t ne sont pas 20 t : livraison le 2027-01-20.", True),
])
def test_quantity_inside_the_date_does_not_count(body, expected):
    assert _grounded(body, SPEC.model_copy(update={"quantity_t": 20})) is expected


def test_extract_json_reads_fenced_and_thinking_answers():
    raw = '<think>the buyer wants flour</think>\n```json\n{"product_id": "P-FARINE-T55", "quantity_t": 30}\n```'
    assert extract_json(raw) == {"product_id": "P-FARINE-T55", "quantity_t": 30}


def test_extraction_prompt_states_the_reference_date():
    _, user = extraction_prompt("10 t sous 3 semaines", {"sites": []}, [], date(2026, 12, 26), ["AB (bio)"])
    assert "<today>2026-12-26</today>" in user
    assert '<certifications>["AB (bio)"]</certifications>' in user


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.mark.parametrize("json_mode", [True, False])
def test_ollama_asks_for_json_only_when_told(monkeypatch, json_mode):
    sent: list[dict] = []

    def fake_urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return _FakeResponse(json.dumps({"message": {"content": "<think>x</think>{}"}, "prompt_eval_count": 120,
                                         "eval_count": 30, "total_duration": 2_500_000_000}).encode())

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    provider = OllamaProvider("qwen3:4b-instruct", "http://localhost:11434")
    answer = provider._generate_sync("sys", "user", json_mode)
    assert answer == "{}"
    assert provider.last_usage == {"tokens_in": 120, "tokens_out": 30, "model_s": 2.5}
    assert ("format" in sent[0]) is json_mode
    assert sent[0]["think"] is False
    assert sent[0]["options"]["num_ctx"] == 16384


class _BrokenOnceProvider(MockProvider):
    """Answers the first extraction with prose, then behaves like the mock."""

    def __init__(self):
        self.extractions = 0
        self.json_modes: list[bool] = []

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        if "TASK: EXTRACT_RFQ_SPEC" in system_prompt:
            self.extractions += 1
            self.json_modes.append(json_mode)
            if self.extractions == 1:
                return "Voici la spécification demandée."
        return await super().generate(system_prompt, user_prompt, json_mode)


async def test_extraction_is_retried_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    provider, events = _BrokenOnceProvider(), []
    agent = Agent(Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26)), provider=provider,
                  listener=events.append)
    state = await agent.start("40 t de sucre blanc pour Nantes avant le 2027-02-10.")
    assert state.status == "awaiting_approval"
    assert provider.json_modes == [True, True]
    assert [e["event"] for e in events].count("extraction_retry") == 1


async def test_scenario_rows_count_model_calls_and_split_simulated_faults(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    agent = Agent(Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26)))
    scenario = {"id": "s", "split": "dev", "category": "transient_tool_failure",
                "request": "40 t de sucre blanc pour Nantes avant le 2027-02-10.", "replies": ["oui"],
                "faults": {"search_suppliers": 1}, "expected": {"status": "sent"}}
    row = await run_scenario(agent, scenario)
    assert row["task_success"]
    assert (row["model_calls"], row["simulated_faults"], row["unexpected_tool_errors"]) == (2, 1, 0)
    assert summarize([row])["harness"]["model_calls"] == 2


@pytest.mark.parametrize("name, request_text, expected", [
    ("AB (bio)", "10 t de farine bio pour Lyon", True),
    ("AB (bio)", "farine issue de l'agriculture biologique", True),
    ("BRCGS", "certifié BRC svp", True),
    ("IFS Food", "fournisseur IFS uniquement", True),
    ("AB (bio)", "30 t de farine T55 pour Lyon", False),
    ("Rainforest Alliance", "chocolat pour Lyon", False),
    ("IFS Food", "any food supplier", False),
])
def test_certification_must_be_named_in_the_request(name, request_text, expected):
    assert certification_in_request(name, request_text) is expected


class _CopiesEveryCertification(MockProvider):
    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        answer = await super().generate(system_prompt, user_prompt, json_mode)
        if "TASK: EXTRACT_RFQ_SPEC" in system_prompt:
            payload = json.loads(answer)
            payload["certifications"] = ["AB (bio)", "AOP Charentes-Poitou", "BRCGS", "IFS Food", "Rainforest Alliance"]
            return json.dumps(payload)
        return answer


async def test_certifications_the_buyer_did_not_ask_for_are_dropped(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    events: list[dict] = []
    agent = Agent(Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26)), provider=_CopiesEveryCertification(),
                  listener=events.append)
    state = await agent.start("Nous avons besoin de 30 t de farine T55 livrées à Lyon avant le 2027-01-20.")
    assert state.spec["certifications"] == ["IFS Food"]
    assert state.status == "awaiting_approval"
    assert sum(e["event"] == "validation_dropped" and e["field"] == "certifications" for e in events) == 4


def test_draft_prompt_hides_ids_budget_and_notes():
    spec = SPEC.model_copy(update={"max_price_eur_per_t": 250.0, "notes": "budget serré"})
    _, user = draft_prompt(spec, "Farine de blé T55", "Lyon Gerland")
    assert "Farine de blé T55" in user and "Lyon Gerland" in user and "2027-01-20" in user
    for hidden in ("P-FARINE-T55", "SITE-LYON", "250", "budget serré"):
        assert hidden not in user


@pytest.mark.parametrize("body, problem", [
    ("Farine de blé T55 (produit ID : P-FARINE-T55), 30 t avant le 20 janvier 2027.", "internal identifier in the draft"),
    ("30 t de farine à livrer au site SITE-LYON avant le 2027-01-20.", "internal identifier in the draft"),
    ("30 t de farine à livrer à Lyon Gerland avant le 20 janvier 2027.", ""),
])
def test_draft_with_internal_id_is_refused(body, problem):
    assert _draft_problem(body, SPEC) == problem


class _QuotesIdsOnce(MockProvider):
    def __init__(self):
        self.drafts = 0

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        answer = await super().generate(system_prompt, user_prompt, json_mode)
        if "TASK: DRAFT_RFQ" in system_prompt:
            self.drafts += 1
            if self.drafts == 1:
                return answer + " Réf. produit : P-SUCRE."
        return answer


async def test_draft_quoting_an_id_is_rewritten_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    events: list[dict] = []
    provider = _QuotesIdsOnce()
    agent = Agent(Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26)), provider=provider,
                  listener=events.append)
    state = await agent.start("40 t de sucre blanc pour Nantes avant le 2027-02-10.")
    assert state.status == "awaiting_approval"
    assert provider.drafts == 2 and "P-SUCRE" not in state.draft_text
    assert [e["reason"] for e in events if e["event"] == "draft_rejected"] == ["internal identifier in the draft"]
