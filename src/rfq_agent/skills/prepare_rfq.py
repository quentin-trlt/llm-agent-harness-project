"""Skill 3: draft the RFQ body from validated facts, check it, and save it as a proposal."""

import re
import unicodedata
from datetime import date

from ..harness.context import draft_prompt
from ..schemas import RfqSpec

INTERNAL_ID = re.compile(r"\b(?:P|SITE|SUP|BUY|RFQ)-[A-Z0-9]", re.IGNORECASE)
# A number followed by a tonnage unit, so the 20 of "2027-01-20" or the 300 of "300 t" never stands for 20 or 30 t.
TONNAGE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:t|tonnes?|tons?)\b")
RETRY_HINT = "\nRepeat the exact quantity and the exact deadline. Never write internal identifiers such as P-... or SITE-...."
MONTHS_FR = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre",
             "novembre", "decembre")


class DraftNotGrounded(ValueError):
    pass


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def _date_forms(day: date) -> set[str]:
    """ISO, dd/mm/yyyy and French long forms ("20 janvier 2027", "1er fevrier 2027"), accents folded."""
    month = MONTHS_FR[day.month - 1]
    forms = {day.isoformat(), day.strftime("%d/%m/%Y"), f"{day.day} {month} {day.year}", f"{day.day:02d} {month} {day.year}"}
    if day.day == 1:
        forms.add(f"1er {month} {day.year}")
    return forms


def _draft_problem(body: str, spec: RfqSpec) -> str:
    """Why a draft cannot go to suppliers, or an empty string when it can."""
    if INTERNAL_ID.search(body):
        return "internal identifier in the draft"
    if not _grounded(body, spec):
        return "quantity or deadline missing from the draft"
    return ""


def _grounded(body: str, spec: RfqSpec) -> bool:
    text = " ".join(_fold(body).split())
    stated = {float(match) for match in TONNAGE.findall(re.sub(r"(\d),(\d)", r"\1.\2", text))}
    return spec.quantity_t in stated and any(form in text for form in _date_forms(spec.deadline))


class PrepareRfqSkill:
    name = "prepare_rfq"
    description = "Write the RFQ from the spec and shortlist, evaluate it, save it as a proposal."

    async def run(self, state, runtime) -> None:
        spec = RfqSpec.model_validate(state.spec)
        catalog = runtime.tools.ctx.catalog
        system, user = draft_prompt(spec, catalog.product(spec.product_id)["label"], catalog.site(spec.delivery_site_id)["label"])
        body = await runtime.provider.generate(system, user)
        if problem := _draft_problem(body, spec):
            runtime.tracer.record("draft_rejected", reason=problem)
            body = await runtime.provider.generate(system + RETRY_HINT, user)
            if problem := _draft_problem(body, spec):
                raise DraftNotGrounded(f"the draft cannot be sent: {problem}")
        state.draft_text = body
        state.evaluation = runtime.tools.invoke(
            "evaluate_rfq", {"spec": spec.model_dump(mode="json"), "supplier_ids": state.shortlist}
        )
        if state.evaluation["ready"]:
            proposal = runtime.tools.invoke(
                "propose_rfq", {"spec": spec.model_dump(mode="json"), "supplier_ids": state.shortlist, "body": body}
            )
            state.proposal_id = proposal["proposal_id"]
        runtime.tracer.record("skill", skill=self.name, ready=state.evaluation["ready"],
                              issues=state.evaluation["issues"], proposal_id=state.proposal_id)
