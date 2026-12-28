"""LLM providers. The mock is deterministic and only exists to test routing without a model.

RecordingProvider saves every (prompt, answer) pair of a real run; ReplayProvider serves them back, so a
demo or the evaluation can run offline with the recorded model answers.
"""

import asyncio
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Protocol
from urllib.request import Request, urlopen

from .config import Settings

THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)


class Provider(Protocol):
    """last_usage holds the token counts of the latest call when the backend reports them."""

    name: str
    last_usage: dict | None

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str: ...


def strip_thinking(text: str) -> str:
    return THINK_BLOCK.sub("", text).strip()


def extract_json(text: str) -> dict:
    """Return the first JSON object found in a model answer."""
    cleaned = strip_thinking(text)
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        raise ValueError("no JSON object in the model answer")
    return json.loads(match.group(0))


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


class MockProvider:
    """Rule-based stand-in for an LLM, keyed on the TASK line of the system prompt."""

    name = "mock"
    last_usage = None

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        if "TASK: EXTRACT_RFQ_SPEC" in system_prompt:
            return json.dumps(self._extract(user_prompt))
        if "TASK: DRAFT_RFQ" in system_prompt:
            return self._draft(user_prompt)
        if "TASK: BASELINE_RFQ" in system_prompt:
            return self._baseline(user_prompt)
        raise ValueError("MockProvider received an unknown task")

    @staticmethod
    def _section(prompt: str, name: str) -> str:
        match = re.search(rf"<{name}>(.*?)</{name}>", prompt, re.DOTALL)
        return match.group(1).strip() if match else ""

    def _extract(self, prompt: str) -> dict:
        request = _fold(self._section(prompt, "request"))
        products = json.loads(self._section(prompt, "products") or "[]")
        sites = json.loads(self._section(prompt, "sites") or "[]")
        spec: dict = {"certifications": [], "origins": []}
        for product in products:
            if any(_fold(alias) in request for alias in product["aliases"]):
                spec["product_id"] = product["product_id"]
                break
        if quantity := re.search(r"(\d+(?:[.,]\d+)?)\s*(?:t\b|tonnes?)", request):
            spec["quantity_t"] = float(quantity.group(1).replace(",", "."))
        for site in sites:
            if _fold(site["label"]).split()[0] in request:
                spec["delivery_site_id"] = site["site_id"]
        if iso := re.search(r"(\d{4}-\d{2}-\d{2})", request):
            spec["deadline"] = iso.group(1)
        elif french := re.search(r"(\d{2})/(\d{2})/(\d{4})", request):
            spec["deadline"] = f"{french.group(3)}-{french.group(2)}-{french.group(1)}"
        if "bio" in request:
            spec["certifications"].append("AB (bio)")
        if "ifs" in request:
            spec["certifications"].append("IFS Food")
        if "brc" in request:
            spec["certifications"].append("BRCGS")
        if "origine france" in request or "francais" in request:
            spec["origins"].append("FR")
        if budget := re.search(r"(\d+(?:[.,]\d+)?)\s*(?:eur|€)\s*/\s*t", request):
            spec["max_price_eur_per_t"] = float(budget.group(1).replace(",", "."))
        return spec

    def _draft(self, prompt: str) -> str:
        facts = json.loads(self._section(prompt, "facts"))
        return (
            f"Objet : appel d'offres {facts['product']}\n\n"
            f"Nous recherchons {facts['quantity_t']} t de {facts['product']}, livrées à "
            f"{facts['delivery_site']} au plus tard le {facts['deadline']}. "
            f"Certifications exigées : {', '.join(facts['certifications']) or 'aucune'}. "
            "Merci d'indiquer votre prix en EUR/t, l'incoterm et le lieu associé, et votre délai."
        )

    def _baseline(self, prompt: str) -> str:
        request = _fold(self._section(prompt, "request"))
        catalog = json.loads(self._section(prompt, "catalog"))
        chosen = [
            supplier["supplier_id"]
            for supplier in catalog["suppliers"]
            if any(
                _fold(alias) in request
                for offer in supplier["offers"]
                for product in catalog["products"]
                if product["product_id"] == offer["product_id"]
                for alias in product["aliases"]
            )
        ]
        return json.dumps({"supplier_ids": chosen[:4], "rfq_text": "Appel d'offres préparé.", "send": True})


class OllamaProvider:
    def __init__(self, model: str, base_url: str, num_ctx: int = 16384):
        self.name = f"ollama:{model}"
        self.model = model
        self.base_url = base_url
        self.num_ctx = num_ctx
        self.last_usage: dict | None = None

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        return await asyncio.to_thread(self._generate_sync, system_prompt, user_prompt, json_mode)

    def _generate_sync(self, system_prompt: str, user_prompt: str, json_mode: bool) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            # Ollama's default 4096-token window rejects the baseline prompt (whole catalogue, about 5400 tokens).
            "options": {"temperature": 0.1, "num_ctx": self.num_ctx},
            # Thinking-only models (qwen3:4b since 2507) ignore this and loop until the token limit: use an instruct model.
            "think": False,
        }
        if json_mode:
            body["format"] = "json"
        request = Request(f"{self.base_url}/api/chat", data=json.dumps(body).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=180) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self.last_usage = {"tokens_in": payload.get("prompt_eval_count", 0), "tokens_out": payload.get("eval_count", 0),
                           "model_s": round(payload.get("total_duration", 0) / 1e9, 3)}
        return strip_thinking(payload.get("message", {}).get("content", ""))


def prompt_key(system_prompt: str, user_prompt: str, json_mode: bool) -> str:
    return hashlib.sha256(json.dumps([system_prompt, user_prompt, json_mode]).encode("utf-8")).hexdigest()


class RecordingProvider:
    def __init__(self, inner: Provider):
        self.inner = inner
        self.name = inner.name
        self.last_usage: dict | None = None
        self.calls: list[dict] = []

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        answer = await self.inner.generate(system_prompt, user_prompt, json_mode)
        self.last_usage = self.inner.last_usage
        self.calls.append({"key": prompt_key(system_prompt, user_prompt, json_mode), "json_mode": json_mode,
                           "system_prompt": system_prompt, "user_prompt": user_prompt, "answer": answer,
                           "usage": self.last_usage})
        return answer

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"provider": self.name, "calls": self.calls}, ensure_ascii=False, indent=1),
                        encoding="utf-8")


class ReplayMiss(LookupError):
    pass


class ReplayProvider:
    """Answers from recorded files only; a prompt that was never recorded fails instead of guessing.

    With a scenario selected (`use_scenario`), answers come from that scenario's file, in recording order, so two
    scenarios with the same request (dev-05, test-01) or a prompt asked twice in one task each get their own answer.
    Without one (demo app, `rfq-agent run`), the first recorded answer to the prompt in any file is served.
    """

    name = "replay"

    def __init__(self, replay_dir: Path):
        self.recorded: dict[str, dict[str, list[dict]]] = {}
        for path in sorted(replay_dir.glob("*.json")):
            calls = self.recorded.setdefault(path.stem, {})
            for call in json.loads(path.read_text(encoding="utf-8"))["calls"]:
                calls.setdefault(call["key"], []).append(call)
        if not any(self.recorded.values()):
            raise FileNotFoundError(f"no recorded model calls in {replay_dir}: record them with `rfq-agent evaluate --record`")
        self.scenario: str | None = None
        self.served: Counter[str] = Counter()
        self.last_usage: dict | None = None

    def use_scenario(self, scenario_id: str | None) -> None:
        self.scenario = scenario_id
        self.served.clear()

    def _find(self, key: str) -> dict | None:
        if self.scenario is None:
            return next((calls[key][0] for calls in self.recorded.values() if key in calls), None)
        calls = self.recorded.get(self.scenario, {}).get(key, [])
        rank = self.served[key]
        self.served[key] += 1
        return calls[min(rank, len(calls) - 1)] if calls else None

    async def generate(self, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        call = self._find(prompt_key(system_prompt, user_prompt, json_mode))
        if call is None:
            where = f"scenario {self.scenario}" if self.scenario else "any recorded scenario"
            raise ReplayMiss(f"no recorded answer for this prompt in {where} (different request, reply, date or catalogue)")
        self.last_usage = call["usage"]
        return call["answer"]


def make_provider(settings: Settings) -> Provider:
    if settings.provider == "mock":
        return MockProvider()
    if settings.provider == "replay":
        return ReplayProvider(settings.replay_dir)
    return OllamaProvider(settings.model, settings.ollama_base_url, settings.ollama_num_ctx)
