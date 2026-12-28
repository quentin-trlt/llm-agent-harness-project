from .prepare_rfq import PrepareRfqSkill
from .qualify_request import QualifyRequestSkill
from .source_suppliers import SourceSuppliersSkill


class SkillRegistry:
    def __init__(self):
        self._skills = {s.name: s for s in (QualifyRequestSkill(), SourceSuppliersSkill(), PrepareRfqSkill())}

    def get(self, name: str):
        if name not in self._skills:
            raise KeyError(f"unknown skill: {name}")
        return self._skills[name]

    def describe(self) -> list[dict[str, str]]:
        return [{"name": s.name, "description": s.description} for s in self._skills.values()]
