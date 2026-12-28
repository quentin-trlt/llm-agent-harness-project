"""Context builder: assembles each prompt from validated state only, with untrusted text fenced."""

import json
from datetime import date

from ..schemas import RfqSpec

EXTRACT_SYSTEM = """TASK: EXTRACT_RFQ_SPEC
You turn a buyer's purchase request into a JSON object. Output ONLY the JSON object, no prose.
Keys: product_id (one of the given product ids, or null), quantity_t (number of tonnes, or null),
delivery_site_id (one of the given site ids, or null), deadline (YYYY-MM-DD, or null),
certifications (list of strings, copied exactly from <certifications> when the request names one of them), origins (list of ISO country codes), max_price_eur_per_t (number or null), notes.
Resolve relative dates ("sous 3 semaines", "avant le 15 février") against the reference date in <today>.
If the request asks for several products, set product_id to null and list them in notes: one RFQ covers one product.
Never guess a value the request does not state: use null."""

DRAFT_SYSTEM = """TASK: DRAFT_RFQ
You write the body of a request for quotation sent to food-industry suppliers, in French.
Use ONLY the facts given between <facts> tags. Never add a quantity, date, price or certification
that is not in the facts. State the product, the quantity in tonnes, the delivery site, the deadline and the
required certifications. Ask each supplier for its price in EUR/t with its incoterm and named place,
and its lead time. Output only the message body."""


def extraction_prompt(request: str, buyer_context: dict, products: list[dict], today: date,
                      certifications: list[str]) -> tuple[str, str]:
    catalog = [{"product_id": p["product_id"], "label": p["label"], "aliases": p["aliases"]} for p in products]
    user = (
        f"<today>{today.isoformat()}</today>\n"
        f"<products>{json.dumps(catalog, ensure_ascii=False)}</products>\n"
        f"<sites>{json.dumps(buyer_context['sites'], ensure_ascii=False)}</sites>\n"
        f"<certifications>{json.dumps(certifications, ensure_ascii=False)}</certifications>\n"
        f"<request>{request}</request>"
    )
    return EXTRACT_SYSTEM, user


def draft_prompt(spec: RfqSpec, product_label: str, site_label: str) -> tuple[str, str]:
    """Only what suppliers may read: labels instead of internal ids, no budget, no free-text notes."""
    facts = {
        "product": product_label, "quantity_t": spec.quantity_t, "delivery_site": site_label,
        "deadline": spec.deadline.isoformat(), "certifications": spec.certifications, "origins": spec.origins,
    }
    return DRAFT_SYSTEM, f"<facts>{json.dumps(facts, ensure_ascii=False)}</facts>"
