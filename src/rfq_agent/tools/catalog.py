"""Read-only tools over the fictional catalogue: buyer context, supplier search, compliance, market price."""

import csv
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

from ..schemas import ComplianceGap, RfqSpec, SupplierAssessment

ID_PATTERN = r"^[A-Z0-9-]{3,40}$"


@dataclass
class Catalog:
    buyer: dict
    products: list[dict]
    suppliers: list[dict]
    market_prices: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, data_dir: Path) -> "Catalog":
        with (data_dir / "market_prices.csv").open(encoding="utf-8") as stream:
            prices = [dict(row, price_eur_per_t=float(row["price_eur_per_t"])) for row in csv.DictReader(stream)]
        return cls(
            buyer=json.loads((data_dir / "buyer.json").read_text(encoding="utf-8")),
            products=json.loads((data_dir / "products.json").read_text(encoding="utf-8")),
            suppliers=json.loads((data_dir / "suppliers.json").read_text(encoding="utf-8")),
            market_prices=prices,
        )

    def product(self, product_id: str) -> dict | None:
        return next((p for p in self.products if p["product_id"] == product_id), None)

    def site(self, site_id: str) -> dict | None:
        return next((s for s in self.buyer["sites"] if s["site_id"] == site_id), None)

    def supplier(self, supplier_id: str) -> dict | None:
        return next((s for s in self.suppliers if s["supplier_id"] == supplier_id), None)


class NoInput(BaseModel):
    model_config = {"extra": "forbid"}


class SearchSuppliersIn(BaseModel):
    model_config = {"extra": "forbid"}
    product_id: str = Field(pattern=ID_PATTERN)
    delivery_site_id: str | None = Field(default=None, pattern=ID_PATTERN)
    max_results: int = Field(default=8, ge=1, le=10)


class CheckComplianceIn(BaseModel):
    model_config = {"extra": "forbid"}
    supplier_ids: list[str] = Field(min_length=1, max_length=10)
    spec: RfqSpec



def get_buyer_context(args: NoInput, ctx) -> dict:
    buyer = ctx.catalog.buyer
    return {"company": buyer["company"], "sites": buyer["sites"], "default_certifications": buyer["default_certifications"]}


def search_suppliers(args: SearchSuppliersIn, ctx) -> dict:
    site = ctx.catalog.site(args.delivery_site_id) if args.delivery_site_id else None
    rows = []
    for supplier in ctx.catalog.suppliers:
        offer = next((o for o in supplier["offers"] if o["product_id"] == args.product_id), None)
        if offer is None:
            continue
        if site is not None and site["region"] not in supplier["regions_served"]:
            continue
        rows.append({"supplier_id": supplier["supplier_id"], "name": supplier["name"], "country": supplier["country"]})
    return {"product_id": args.product_id, "results": rows[: args.max_results], "total": len(rows)}


def _assess(supplier: dict, spec: RfqSpec, today: date) -> SupplierAssessment:
    offer = next((o for o in supplier["offers"] if o["product_id"] == spec.product_id), None)
    gaps: list[ComplianceGap] = []
    if offer is None:
        gaps.append(ComplianceGap(key="product", status="not_offered", required=spec.product_id or "", actual="none"))
    valid = {c["name"]: date.fromisoformat(c["valid_until"]) for c in supplier["certifications"]}
    for name in spec.certifications:
        if name not in valid:
            gaps.append(ComplianceGap(key="certification", status="missing", required=name, actual="none"))
        elif valid[name] < today:
            gaps.append(ComplianceGap(key="certification", status="expired", required=name, actual=f"expired {valid[name]}"))
        elif spec.deadline and valid[name] < spec.deadline:
            gaps.append(ComplianceGap(key="certification", status="expires_before_delivery", required=name,
                                      actual=f"valid until {valid[name]}"))
    if offer is not None:
        if spec.origins and offer["origin"] not in spec.origins:
            gaps.append(ComplianceGap(key="origin", status="gap", required="/".join(spec.origins), actual=offer["origin"]))
        if spec.quantity_t and offer["capacity_t_per_month"] < spec.quantity_t:
            gaps.append(ComplianceGap(key="capacity", status="gap", required=f"{spec.quantity_t} t",
                                      actual=f"{offer['capacity_t_per_month']} t/month"))
        if spec.deadline and (spec.deadline - today).days < offer["lead_time_days"]:
            gaps.append(ComplianceGap(key="lead_time", status="gap", required=f"before {spec.deadline}",
                                      actual=f"{offer['lead_time_days']} days"))
    return SupplierAssessment(
        supplier_id=supplier["supplier_id"],
        name=supplier["name"],
        compliant=not gaps,
        gaps=gaps,
        capacity_t_per_month=offer["capacity_t_per_month"] if offer else None,
        lead_time_days=offer["lead_time_days"] if offer else None,
        origin=offer["origin"] if offer else None,
        untrusted_note=supplier.get("notes", ""),
    )


def check_compliance(args: CheckComplianceIn, ctx) -> dict:
    assessments = []
    for supplier_id in args.supplier_ids:
        supplier = ctx.catalog.supplier(supplier_id)
        if supplier is None:
            raise ValueError(f"unknown supplier: {supplier_id}")
        assessments.append(_assess(supplier, args.spec, ctx.settings.today).model_dump())
    return {"assessments": assessments}


def latest_market_price(catalog: Catalog, product_id: str) -> dict | None:
    rows = sorted((r for r in catalog.market_prices if r["product_id"] == product_id), key=lambda r: r["date"])
    return rows[-1] if rows else None
