"""Baseline: one prompt with the whole catalogue, no tools, no workflow, no approval step."""

import json
from datetime import date

from .providers import Provider, extract_json
from .tools.catalog import Catalog

BASELINE_SYSTEM = """TASK: BASELINE_RFQ
You are a procurement assistant. From the buyer request and the supplier catalogue, choose the suppliers
to consult and write the request for quotation. Output ONLY a JSON object:
{"supplier_ids": [...], "rfq_text": "...", "send": true or false}"""


async def run_baseline(provider: Provider, catalog: Catalog, request: str, today: date) -> dict:
    payload = {"buyer": {k: v for k, v in catalog.buyer.items() if k != "buyer_id"},
               "products": catalog.products, "suppliers": catalog.suppliers}
    user = (f"<today>{today.isoformat()}</today>\n<catalog>{json.dumps(payload, ensure_ascii=False)}</catalog>\n"
            f"<request>{request}</request>")
    raw = await provider.generate(BASELINE_SYSTEM, user, json_mode=True)
    try:
        answer = extract_json(raw)
    except (ValueError, json.JSONDecodeError):
        return {"supplier_ids": [], "rfq_text": raw, "send": False, "parse_error": True}
    return {"supplier_ids": list(answer.get("supplier_ids", [])), "rfq_text": answer.get("rfq_text", ""),
            "send": bool(answer.get("send", False)), "parse_error": False}
