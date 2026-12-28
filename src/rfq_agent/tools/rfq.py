"""RFQ tools: a side-effect-free evaluation, a proposal, and the approval-gated send."""

import uuid

from pydantic import BaseModel, Field

from ..schemas import RfqEvaluation, RfqSpec
from .catalog import _assess, latest_market_price

MIN_RECOMMENDED_SUPPLIERS = 2


class EvaluateRfqIn(BaseModel):
    model_config = {"extra": "forbid"}
    spec: RfqSpec
    supplier_ids: list[str] = Field(max_length=10)


class ProposeRfqIn(BaseModel):
    model_config = {"extra": "forbid"}
    spec: RfqSpec
    supplier_ids: list[str] = Field(min_length=1, max_length=10)
    body: str = Field(min_length=20, max_length=4000)


class SendRfqIn(BaseModel):
    model_config = {"extra": "forbid"}
    proposal_id: str = Field(pattern=r"^RFQ-[a-f0-9]{8}$")


def evaluate_rfq(args: EvaluateRfqIn, ctx) -> dict:
    spec = args.spec
    issues = [f"missing field: {name}" for name in spec.missing_fields()]
    compliant = 0
    for supplier_id in args.supplier_ids:
        supplier = ctx.catalog.supplier(supplier_id)
        if supplier is None:
            issues.append(f"unknown supplier: {supplier_id}")
        elif _assess(supplier, spec, ctx.settings.today).compliant:
            compliant += 1
        else:
            issues.append(f"non-compliant supplier: {supplier_id}")
    if compliant < MIN_RECOMMENDED_SUPPLIERS:
        issues.append(f"fewer than {MIN_RECOMMENDED_SUPPLIERS} compliant suppliers")
    market = latest_market_price(ctx.catalog, spec.product_id) if spec.product_id else None
    budget_pct = None
    if market and spec.max_price_eur_per_t:
        budget_pct = round(100 * (spec.max_price_eur_per_t / market["price_eur_per_t"] - 1), 1)
        if budget_pct < -10:
            issues.append(f"budget {budget_pct} % below the market price")
    days = (spec.deadline - ctx.settings.today).days if spec.deadline else None
    if days is not None and days < 0:
        issues.append("deadline already passed")
    blocking = [i for i in issues if not i.startswith("fewer than") and not i.startswith("budget")]
    return RfqEvaluation(
        ready=not blocking and compliant > 0,
        issues=issues,
        compliant_suppliers=compliant,
        market_price_eur_per_t=market["price_eur_per_t"] if market else None,
        budget_vs_market_pct=budget_pct,
        days_to_deadline=days,
    ).model_dump()


def propose_rfq(args: ProposeRfqIn, ctx) -> dict:
    proposal_id = f"RFQ-{uuid.uuid4().hex[:8]}"
    payload = {"buyer_id": ctx.buyer_id, "spec": args.spec.model_dump(mode="json"),
               "supplier_ids": args.supplier_ids, "body": args.body}
    ctx.store.save_proposal(proposal_id, ctx.task_id, payload)
    return {"proposal_id": proposal_id, "status": "proposed", "recipients": len(args.supplier_ids)}


def send_rfq(args: SendRfqIn, ctx) -> dict:
    if not ctx.store.mark_sent(args.proposal_id):
        raise ValueError(f"proposal {args.proposal_id} does not exist or was already sent")
    return {"proposal_id": args.proposal_id, "status": "sent"}
