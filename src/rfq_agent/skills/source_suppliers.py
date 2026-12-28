"""Skill 2: find suppliers and keep only those with no compliance gap, ranked deterministically."""

from ..schemas import RfqSpec


class SourceSuppliersSkill:
    name = "source_suppliers"
    description = "Search the catalogue, check every candidate's compliance, build a ranked shortlist."

    async def run(self, state, runtime) -> None:
        spec = RfqSpec.model_validate(state.spec)
        found = runtime.tools.invoke(
            "search_suppliers", {"product_id": spec.product_id, "delivery_site_id": spec.delivery_site_id}
        )
        candidate_ids = [row["supplier_id"] for row in found["results"]]
        state.assessments = []
        if candidate_ids:
            result = runtime.tools.invoke(
                "check_compliance", {"supplier_ids": candidate_ids, "spec": spec.model_dump(mode="json")}
            )
            state.assessments = result["assessments"]
        compliant = [a for a in state.assessments if a["compliant"]]
        compliant.sort(key=lambda a: (-(a["capacity_t_per_month"] or 0), a["lead_time_days"] or 99))
        state.shortlist = [a["supplier_id"] for a in compliant[: runtime.tools.ctx.settings.max_shortlist]]
        runtime.tracer.record(
            "skill", skill=self.name, candidates=candidate_ids, shortlist=state.shortlist,
            gaps={a["supplier_id"]: [g["key"] + ":" + g["status"] for g in a["gaps"]] for a in state.assessments},
        )
