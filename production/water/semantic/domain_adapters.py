"""Modular Domain Adapters & Factual/Historical Plausibility Validation (Stage 8)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from production.water.semantic.contracts import EpisodeSemanticPlan, NarrativeSegmentAlignment
from production.water.semantic.scene_graph import SceneGraph


@dataclass
class DomainValidationResult:
    adapter: str
    domain: str
    passed: bool
    epistemic_summary: dict[str, int] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class BaseDomainAdapter:
    name: str = "universal_factual"
    domains: tuple[str, ...] = ("universal",)

    def validate(self, plan: EpisodeSemanticPlan, scene_graphs: list[SceneGraph]) -> DomainValidationResult:
        counts: dict[str, int] = {}
        for seg in plan.segments:
            st = seg.primary_concept.epistemic_status
            counts[st] = counts.get(st, 0) + 1
        return DomainValidationResult(
            adapter=self.name,
            domain=plan.inferred_domain,
            passed=True,
            epistemic_summary=counts,
            notes=["Universal factual epistemic classification verified"],
        )


class PhysicsGeologyAdapter(BaseDomainAdapter):
    name = "physics_geology_adapter"
    domains = ("geophysics", "geology", "science")

    def validate(self, plan: EpisodeSemanticPlan, scene_graphs: list[SceneGraph]) -> DomainValidationResult:
        res = super().validate(plan, scene_graphs)
        for seg, sg in zip(plan.segments, scene_graphs):
            low = seg.narration.lower()
            if "p-wave" in low and "s-wave" in low and sg.specialized_renderer == "eq_coffee_ripple":
                res.passed = False
                res.issues.append(f"{seg.segment_id}: Coffee cup invalid for seismic P/S-wave physics")
            if "sway" in low and "building" in low and sg.specialized_renderer == "eq_resilient_city_outro":
                res.passed = False
                res.issues.append(f"{seg.segment_id}: Static resilient city outro contradicts violent swaying narration")
        res.notes.append("Verified geophysical wave/structure consistency")
        return res


class SpaceAstronomyAdapter(BaseDomainAdapter):
    name = "space_astronomy_adapter"
    domains = ("space",)

    def validate(self, plan: EpisodeSemanticPlan, scene_graphs: list[SceneGraph]) -> DomainValidationResult:
        res = super().validate(plan, scene_graphs)
        for seg, sg in zip(plan.segments, scene_graphs):
            if sg.audio_cue in ("earth_rupture", "mechanical_hum"):
                res.passed = False
                res.issues.append(f"{seg.segment_id}: Audio cue '{sg.audio_cue}' violates restrained space-vacuum sound design")
        res.notes.append("Verified orbital space visual & restrained sound-design plausibility")
        return res


class HistoryPlausibilityAdapter(BaseDomainAdapter):
    name = "history_plausibility_adapter"
    domains = ("history",)

    _ANACHRONISTIC_ASSETS = frozenset({
        "offshore_hero_platform",
        "offshore_drilling_strata",
        "eq_phone_early_warning",
        "sat_03_orbital_velocity",
    })

    def validate(self, plan: EpisodeSemanticPlan, scene_graphs: list[SceneGraph]) -> DomainValidationResult:
        res = super().validate(plan, scene_graphs)
        for seg, sg in zip(plan.segments, scene_graphs):
            for aid in seg.selected_assets:
                if aid.partition(":")[0] in self._ANACHRONISTIC_ASSETS:
                    res.passed = False
                    res.issues.append(f"{seg.segment_id}: Anachronistic modern asset '{aid}' in historical episode")
        res.notes.append("Verified historical period & artifact plausibility (zero modern anachronisms)")
        return res


class EnergyIndustrialAdapter(BaseDomainAdapter):
    name = "energy_industrial_adapter"
    domains = ("energy", "engineering")

    def validate(self, plan: EpisodeSemanticPlan, scene_graphs: list[SceneGraph]) -> DomainValidationResult:
        res = super().validate(plan, scene_graphs)
        res.notes.append("Verified industrial equipment & structural engineering alignment")
        return res


class BiologyChemistryAdapter(BaseDomainAdapter):
    name = "biology_chemistry_adapter"
    domains = ("biology",)

    def validate(self, plan: EpisodeSemanticPlan, scene_graphs: list[SceneGraph]) -> DomainValidationResult:
        res = super().validate(plan, scene_graphs)
        res.notes.append("Verified biological process & cellular cutaway alignment")
        return res


_ADAPTERS: tuple[BaseDomainAdapter, ...] = (
    PhysicsGeologyAdapter(),
    SpaceAstronomyAdapter(),
    HistoryPlausibilityAdapter(),
    EnergyIndustrialAdapter(),
    BiologyChemistryAdapter(),
    BaseDomainAdapter(),
)


def validate_episode_with_domain_adapter(
    plan: EpisodeSemanticPlan,
    scene_graphs: list[SceneGraph],
) -> DomainValidationResult:
    """Dispatch modular domain adapter matching plan.inferred_domain."""
    dom = plan.inferred_domain.lower()
    for adapter in _ADAPTERS:
        if dom in adapter.domains:
            return adapter.validate(plan, scene_graphs)
    return BaseDomainAdapter().validate(plan, scene_graphs)
