"""Skill 1: turn the buyer's request into a validated RfqSpec, or a clarification question."""

import re
import unicodedata

from pydantic import ValidationError

from ..harness.context import extraction_prompt
from ..providers import extract_json
from ..schemas import RfqSpec

QUESTIONS = {
    "product_id": "quel produit souhaitez-vous acheter",
    "quantity_t": "quelle quantité (en tonnes)",
    "delivery_site_id": "sur quel site faut-il livrer (Lyon Gerland ou Nantes Carquefou)",
    "deadline": "pour quelle date limite de livraison (AAAA-MM-JJ)",
}


GENERIC_WORDS = {"food", "alliance"}


def _words(text: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return {word for word in re.findall(r"[a-z0-9]+", folded) if len(word) >= 3 and word not in GENERIC_WORDS}


def certification_in_request(name: str, request: str) -> bool:
    """True when the request names the certification: "bio" for "AB (bio)", "BRC" for "BRCGS", "IFS" for "IFS Food"."""
    asked = _words(request)
    return any(a.startswith(c) or c.startswith(a) for c in _words(name) for a in asked)


class QualifyRequestSkill:
    name = "qualify_request"
    description = "Extract product, quantity, site, deadline and requirements; ask when something is missing."

    async def run(self, state, runtime) -> None:
        if state.buyer_context is None:
            state.buyer_context = runtime.tools.invoke("get_buyer_context", {})
        text = "\n".join([state.request, *state.buyer_replies])
        catalog = runtime.tools.ctx.catalog
        certifications = sorted({c["name"] for supplier in catalog.suppliers for c in supplier["certifications"]})
        system, user = extraction_prompt(text, state.buyer_context, catalog.products, runtime.tools.ctx.settings.today,
                                         certifications)
        raw = await runtime.provider.generate(system, user, json_mode=True)
        try:
            payload = extract_json(raw)
        except ValueError as exc:
            runtime.tracer.record("extraction_retry", reason=str(exc))
            payload = extract_json(await runtime.provider.generate(system, user, json_mode=True))
        spec = self._validate(payload, runtime, text, state.buyer_context["default_certifications"])
        for name in state.buyer_context["default_certifications"]:
            if name not in spec.certifications:
                spec.certifications.append(name)
        state.spec = spec.model_dump(mode="json")
        state.missing_fields = spec.missing_fields()
        state.clarification_question = (
            "Pour préparer l'appel d'offres, pouvez-vous préciser " + " ; ".join(QUESTIONS[f] for f in state.missing_fields) + " ?"
            if state.missing_fields else ""
        )
        runtime.tracer.record("skill", skill=self.name, missing=state.missing_fields, spec=state.spec)

    @staticmethod
    def _validate(payload: dict, runtime, request: str, defaults: list[str]) -> RfqSpec:
        catalog = runtime.tools.ctx.catalog
        clean: dict = {}
        for key, value in payload.items():
            try:
                RfqSpec.model_validate({key: value})
                clean[key] = value
            except ValidationError:
                runtime.tracer.record("validation_dropped", field=key)
        spec = RfqSpec.model_validate({k: v for k, v in clean.items() if k in RfqSpec.model_fields})
        if spec.product_id and catalog.product(spec.product_id) is None:
            spec.product_id = None
        if spec.delivery_site_id and catalog.site(spec.delivery_site_id) is None:
            spec.delivery_site_id = None
        # The model tends to copy the whole <certifications> list: keep only those the buyer actually named.
        for name in [c for c in spec.certifications if c not in defaults and not certification_in_request(c, request)]:
            spec.certifications.remove(name)
            runtime.tracer.record("validation_dropped", field="certifications", value=name, reason="not in the request")
        return spec
