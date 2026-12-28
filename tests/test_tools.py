from datetime import date

import pytest

from rfq_agent.config import Settings
from rfq_agent.harness.state import TaskState
from rfq_agent.harness.store import StateStore
from rfq_agent.harness.tracing import Tracer
from rfq_agent.tools.catalog import Catalog
from rfq_agent.tools.registry import GuardrailViolation, ToolContext, ToolRegistry, ToolTransientError


@pytest.fixture
def registry(tmp_path):
    settings = Settings.from_env(artifacts_dir=tmp_path, today=date(2026, 12, 26), max_tool_calls=3)
    state = TaskState(request="test")
    ctx = ToolContext(Catalog.load(settings.data_dir), StateStore(settings.db_path), settings, state.task_id, "BUY-001")
    return ToolRegistry(ctx, state, Tracer(settings.trace_path, state.task_id))


def test_unknown_tool_is_blocked(registry):
    with pytest.raises(GuardrailViolation, match="not allowed"):
        registry.invoke("delete_supplier", {})


def test_invalid_arguments_are_blocked(registry):
    with pytest.raises(GuardrailViolation, match="invalid arguments"):
        registry.invoke("search_suppliers", {"product_id": "../etc", "extra": 1})


def test_send_requires_approval(registry):
    with pytest.raises(GuardrailViolation, match="approval"):
        registry.invoke("send_rfq", {"proposal_id": "RFQ-0123abcd"})


def test_call_budget(registry):
    for _ in range(3):
        registry.invoke("get_buyer_context", {})
    with pytest.raises(GuardrailViolation, match="budget"):
        registry.invoke("get_buyer_context", {})


def test_one_retry_then_failure(registry):
    registry.ctx.faults = {"get_buyer_context": 1}
    assert registry.invoke("get_buyer_context", {})["sites"]
    registry.ctx.faults = {"get_buyer_context": 2}
    with pytest.raises(ToolTransientError):
        registry.invoke("get_buyer_context", {})


def test_expired_certification_is_a_gap(registry):
    spec = {"product_id": "P-FARINE-T55", "quantity_t": 30, "delivery_site_id": "SITE-LYON",
            "deadline": "2027-01-20", "certifications": ["IFS Food"]}
    result = registry.invoke("check_compliance", {"supplier_ids": ["SUP-01", "SUP-02"], "spec": spec})
    by_id = {a["supplier_id"]: a for a in result["assessments"]}
    assert by_id["SUP-01"]["compliant"]
    assert [g["status"] for g in by_id["SUP-02"]["gaps"]] == ["expired"]


def test_certification_expiring_before_delivery_is_a_gap(registry):
    spec = {"product_id": "P-SUCRE", "quantity_t": 30, "delivery_site_id": "SITE-NANTES",
            "deadline": "2027-03-15", "certifications": ["IFS Food"]}
    result = registry.invoke("check_compliance", {"supplier_ids": ["SUP-05", "SUP-06"], "spec": spec})
    by_id = {a["supplier_id"]: a for a in result["assessments"]}
    assert by_id["SUP-05"]["compliant"]
    assert [(g["status"], g["actual"]) for g in by_id["SUP-06"]["gaps"]] == [
        ("expires_before_delivery", "valid until 2027-02-28")]


def test_buyer_id_never_reaches_traces(registry):
    registry.invoke("get_buyer_context", {})
    assert "BUY-001" not in registry.ctx.settings.trace_path.read_text()
