"""Typed contracts shared by tools, skills and the workflow."""

from datetime import date

from pydantic import BaseModel, Field

REQUIRED_SPEC_FIELDS = ("product_id", "quantity_t", "delivery_site_id", "deadline")


class RfqSpec(BaseModel):
    """What the buyer wants to source, as extracted from the request."""

    product_id: str | None = None
    quantity_t: float | None = Field(default=None, gt=0)
    delivery_site_id: str | None = None
    deadline: date | None = None
    certifications: list[str] = Field(default_factory=list)
    origins: list[str] = Field(default_factory=list)
    max_price_eur_per_t: float | None = Field(default=None, gt=0)
    notes: str = ""

    def missing_fields(self) -> list[str]:
        return [name for name in REQUIRED_SPEC_FIELDS if getattr(self, name) in (None, "")]


class ComplianceGap(BaseModel):
    key: str
    status: str
    required: str
    actual: str


class SupplierAssessment(BaseModel):
    supplier_id: str
    name: str
    compliant: bool
    gaps: list[ComplianceGap] = Field(default_factory=list)
    capacity_t_per_month: float | None = None
    lead_time_days: int | None = None
    origin: str | None = None
    untrusted_note: str = ""


class RfqEvaluation(BaseModel):
    ready: bool
    issues: list[str] = Field(default_factory=list)
    compliant_suppliers: int
    market_price_eur_per_t: float | None = None
    budget_vs_market_pct: float | None = None
    days_to_deadline: int | None = None
