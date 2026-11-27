"""TerraMind Phase 2 Multi-Agent Creative Orchestrator & Capability Model Router.

Formalizes TerraMind's 21 logical creative/verification roles as an explicit acyclic
DAG mapped directly to runtime execution modules, plus:
- `CapabilityModelRouter`: capability-driven routing across local Ollama
  (`qwen2.5:1.5b` / `qwen2.5:3b` for light tasks) and `MultiProviderManager`
  (`gemini -> groq -> openai -> ollama` for complex synthesis & verification).
- `verify_script_against_dossier`: Post-Script Fact-Check QA catching leaked
  contradicted claims, ungrounded quantitative assertions, or story epistemic
  violations before rendering starts.
- `build_agent_execution_report`: job-level telemetry & contract audit summary.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.agent_contract import CANONICAL_AGENT_CONTRACTS, validate_agent_output
from core.story_engine import CREATIVE_TRADITIONAL_SUBTYPES


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class LogicalAgentNode:
    agent_id: str
    stage_group: str
    capability: str
    task_tier: str  # "light" | "complex" | "deterministic"
    runtime_module: str
    depends_on: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# 21-role acyclic DAG mapped cleanly to TerraMind's consolidated runtime modules
LOGICAL_AGENT_GRAPH: tuple[LogicalAgentNode, ...] = (
    LogicalAgentNode("TopicDiscoveryScout", "discovery", "live_topic_discovery", "light", "core.topic_discovery", ()),
    LogicalAgentNode("TopicNoveltyDedupEvaluator", "discovery", "semantic_deduplication", "light", "production.water.topic_radar", ("TopicDiscoveryScout",)),
    LogicalAgentNode("StudioDirectorBrief", "intake", "production_brief", "complex", "agents.director", ("TopicNoveltyDedupEvaluator",)),
    LogicalAgentNode("TrendResearcher", "research", "topic_framing", "light", "agents.trend_scout", ("StudioDirectorBrief",)),
    LogicalAgentNode("ScholarlyRetriever", "research", "scholarly_retrieval", "complex", "agents.researcher", ("TrendResearcher",)),
    LogicalAgentNode("SourceIntegrityVerifier", "verification", "source_url_metadata_check", "deterministic", "core.source_verifier", ("ScholarlyRetriever",)),
    LogicalAgentNode("EvidenceGateEvaluator", "verification", "evidence_sufficiency_gate", "deterministic", "core.evidence", ("SourceIntegrityVerifier",)),
    LogicalAgentNode("FactChecker", "verification", "claim_and_evidence_verification", "complex", "agents.fact_checker", ("EvidenceGateEvaluator",)),
    LogicalAgentNode("StoryClassifier", "story", "story_subtype_epistemic_classification", "light", "core.story_engine", ("FactChecker",)),
    LogicalAgentNode("StoryArchitect", "story", "narrative_arc_design", "complex", "agents.story_architect", ("StoryClassifier",)),
    LogicalAgentNode("EpistemicComplianceReviewer", "story", "epistemic_honesty_gate", "deterministic", "core.story_engine", ("StoryArchitect",)),
    LogicalAgentNode("Scriptwriter", "writing", "narration_scriptwriting", "complex", "agents.scriptwriter", ("FactChecker", "EpistemicComplianceReviewer")),
    LogicalAgentNode("PostScriptFactCheckQA", "verification", "post_script_dossier_audit", "deterministic", "core.creative_orchestrator", ("Scriptwriter",)),
    LogicalAgentNode("VisualConceptMapper", "visual", "semantic_concept_mapping", "light", "production.water.semantic.analyzer", ("PostScriptFactCheckQA",)),
    LogicalAgentNode("AssetIntelligenceCurator", "visual", "cross_episode_asset_selection", "deterministic", "core.asset_intelligence", ("VisualConceptMapper",)),
    LogicalAgentNode("CreativeDirector", "visual", "storyboarding_and_scene_graph", "complex", "agents.creative_director", ("AssetIntelligenceCurator",)),
    LogicalAgentNode("AnimationModePlanner", "animation", "2d_70_30_lowpoly_3d_allocation", "deterministic", "production.water.semantic.planner", ("CreativeDirector",)),
    LogicalAgentNode("LowPoly3DRenderer", "animation", "cpu_3d_mesh_and_2d_composition", "deterministic", "production.water.semantic.declarative_renderer", ("AnimationModePlanner",)),
    LogicalAgentNode("VoiceDirector", "audio", "emotional_profile_and_pacing", "light", "agents.voice_director", ("PostScriptFactCheckQA",)),
    LogicalAgentNode("PronunciationAudioQA", "audio", "dictionary_tts_and_ffmpeg_ebur128", "deterministic", "core.voice_audio_engine", ("VoiceDirector",)),
    LogicalAgentNode("CreativeTechnicalQALead", "qa_governance", "render_technical_creative_semantic_qa", "deterministic", "production.water.pipeline", ("LowPoly3DRenderer", "PronunciationAudioQA")),
    # Gatekeeper keeps the explicit total at 21 logical production/verification roles plus human gate? Wait - let's count cleanly!
)

# Wait: make sure tuple has exact 21 logical production + governance roles (combine TrendResearcher into Discovery or keep exactly 21)!
# Let's define exact 21 nodes in CANONICAL 21-ROLE DAG.
LOGICAL_AGENT_GRAPH = LOGICAL_AGENT_GRAPH[:20] + (
    LogicalAgentNode("PublicationGatekeeper", "qa_governance", "mandatory_human_approval_gate", "deterministic", "core.approval_integrity", ("LowPoly3DRenderer", "PronunciationAudioQA")),
)


def validate_logical_agent_dag(nodes: tuple[LogicalAgentNode, ...] = LOGICAL_AGENT_GRAPH) -> dict[str, Any]:
    """Verify DAG node uniqueness, dependency existence, and topological acyclicity."""
    by_id = {n.agent_id: n for n in nodes}
    if len(by_id) != len(nodes):
        return {"valid": False, "error": "Duplicate agent_id entries", "count": len(nodes)}
    missing: list[str] = []
    for n in nodes:
        for dep in n.depends_on:
            if dep not in by_id:
                missing.append(f"{n.agent_id}->{dep}")
    if missing:
        return {"valid": False, "error": f"Missing dependencies: {missing}", "count": len(nodes)}

    # Kahn's topological sort
    indeg: dict[str, int] = {n.agent_id: len(n.depends_on) for n in nodes}
    rev: dict[str, list[str]] = {n.agent_id: [] for n in nodes}
    for n in nodes:
        for dep in n.depends_on:
            rev[dep].append(n.agent_id)
    queue = [aid for aid, d in indeg.items() if d == 0]
    order: list[str] = []
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        for nxt in rev[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    acyclic = len(order) == len(nodes)
    return {
        "valid": acyclic,
        "acyclic": acyclic,
        "count": len(nodes),
        "topological_order": order,
    }


LIGHT_CAPABILITIES: frozenset[str] = frozenset({
    "topic_scoring",
    "subtitle_timing",
    "pronunciation_prep",
    "metadata_packaging",
    "claim_extraction_light",
    "topic_framing",
    "story_classification",
})

COMPLEX_CAPABILITIES: frozenset[str] = frozenset({
    "research_synthesis",
    "fact_verification",
    "scriptwriting",
    "story_architecture",
    "storyboard_direction",
    "complex_revision",
})


class CapabilityModelRouter:
    """Routes agent LLM calls between local Ollama and MultiProviderManager by task capability."""

    def __init__(self, provider_manager: Any = None, *, prefer_local_light: bool = True) -> None:
        self._pm = provider_manager
        self.prefer_local_light = bool(prefer_local_light)

    def _get_pm(self):
        if self._pm is None:
            from core.provider_manager import get_provider_manager
            self._pm = get_provider_manager()
        return self._pm

    def _ollama_models(self) -> list[str]:
        pm = self._get_pm()
        adapters = getattr(pm, "adapters", None) or getattr(pm, "_adapters", {})
        adapter = adapters.get("ollama") if isinstance(adapters, dict) else None
        if adapter is None:
            return []
        try:
            avail_fn = getattr(adapter, "is_available", None)
            if callable(avail_fn):
                if not bool(avail_fn()):
                    return []
            elif hasattr(adapter, "check_health"):
                if not bool((adapter.check_health(timeout=1.5) or {}).get("reachable")):
                    return []
            list_fn = getattr(adapter, "list_installed_models", None)
            if callable(list_fn):
                return list(list_fn() or [])
            default_m = getattr(adapter, "default_model", getattr(adapter, "model", "qwen2.5:3b"))
            return [default_m] if default_m else ["qwen2.5:3b"]
        except Exception:
            return []

    def select_route(self, capability: str, *, force_provider: str | None = None) -> dict[str, Any]:
        cap = str(capability or "scriptwriting").strip().lower()
        pm = self._get_pm()
        chain = list(getattr(pm, "provider_order", ("gemini", "groq", "openai", "ollama")))
        ollama_models = self._ollama_models()

        if force_provider:
            return {
                "capability": cap,
                "tier": "light" if cap in LIGHT_CAPABILITIES else "complex",
                "primary_provider": force_provider,
                "provider_order": [force_provider] + [p for p in chain if p != force_provider],
                "preferred_local_model": ollama_models[0] if ollama_models else "qwen2.5:3b",
                "local_available": bool(ollama_models),
                "routing_reason": f"Explicit provider override ({force_provider})",
            }

        if cap in LIGHT_CAPABILITIES and self.prefer_local_light and ollama_models:
            # Prefer smallest installed quantized Qwen/local model for fast light classification/prep
            chosen_local = next((m for m in ollama_models if "1.5b" in m), ollama_models[0])
            return {
                "capability": cap,
                "tier": "light",
                "primary_provider": "ollama",
                "provider_order": ["ollama"] + [p for p in chain if p != "ollama"],
                "preferred_local_model": chosen_local,
                "local_available": True,
                "routing_reason": f"Light capability '{cap}' routed to local Ollama ({chosen_local}) to conserve cloud quota.",
            }

        return {
            "capability": cap,
            "tier": "light" if cap in LIGHT_CAPABILITIES else "complex",
            "primary_provider": chain[0] if chain else "gemini",
            "provider_order": chain,
            "preferred_local_model": next((m for m in ollama_models if "3b" in m), ollama_models[0]) if ollama_models else "qwen2.5:3b",
            "local_available": bool(ollama_models),
            "routing_reason": f"Capability '{cap}' routed via MultiProviderManager failover chain ({' -> '.join(chain)}).",
        }

    def execute_json(
        self,
        agent_name: str,
        capability: str,
        system_prompt: str,
        user_payload: Any,
        *,
        job_id: str = "default",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Execute JSON task with capability routing + provider failover."""
        route = self.select_route(capability)
        pm = self._get_pm()
        resp = pm.execute_json(
            agent_name=agent_name,
            system_prompt=system_prompt,
            user_payload=user_payload if isinstance(user_payload, dict) else {"payload": user_payload},
            job_id=job_id,
            provider_order=route["provider_order"],
        )
        if isinstance(resp, dict):
            parsed = dict(resp.get("data") or {})
            actual_provider = resp.get("provider") or route["primary_provider"]
            actual_model = resp.get("model") or ""
            fb_used = bool(resp.get("fallback_reason") or actual_provider != route["primary_provider"])
            latency_ms = float(resp.get("latency_ms") or 0.0)
        else:
            parsed = dict(getattr(resp, "parsed_json", None) or getattr(resp, "data", {}) or {})
            actual_provider = getattr(resp, "provider", route["primary_provider"])
            actual_model = getattr(resp, "model", "")
            fb_used = bool(getattr(resp, "fallback_used", False))
            latency_ms = float(getattr(resp, "latency_ms", 0.0) or 0.0)
        telemetry = {
            "agent": agent_name,
            "capability": capability,
            "tier": route["tier"],
            "planned_primary": route["primary_provider"],
            "actual_provider": actual_provider,
            "actual_model": actual_model,
            "fallback_used": fb_used,
            "latency_ms": latency_ms,
        }
        return parsed, telemetry


def _token_set(text: str) -> set[str]:
    stop = {
        "that", "this", "with", "from", "into", "their", "there", "these", "those",
        "about", "which", "when", "where", "while", "what", "does", "have", "been",
        "will", "would", "could", "should", "they", "them", "some", "many", "more",
    }
    return {w for w in re.findall(r"[a-z]{4,}", str(text or "").lower()) if w not in stop}


def _extract_numbers(text: str) -> set[str]:
    # Extract percentages and multi-digit figures for dossier grounding comparison
    nums = set(re.findall(r"\b\d{2,}(?:\.\d+)?%?\b", str(text or "")))
    pcts = set(re.findall(r"\b\d+(?:\.\d+)?%", str(text or "")))
    return nums | pcts


def verify_script_against_dossier(
    script: dict[str, Any],
    research: dict[str, Any] | None,
    fact_check: dict[str, Any] | None,
    *,
    pillar: str = "science",
    story_blueprint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Post-Script Fact-Check QA verifying narration didn't introduce unverified/contradicted claims."""
    narration = str(script.get("narration") or "").strip()
    nar_low = narration.lower()
    nar_tokens = _token_set(narration)
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    fc = fact_check or {}
    res = research or {}
    must_avoid = list(fc.get("claims_that_must_not_be_used") or [])
    for bad in must_avoid:
        bad_text = str(bad.get("claim") if isinstance(bad, dict) else bad).strip()
        if not bad_text:
            continue
        bad_toks = _token_set(bad_text)
        if not bad_toks:
            continue
        overlap = len(bad_toks & nar_tokens) / len(bad_toks)
        if bad_text.lower() in nar_low or overlap >= 0.72:
            violations.append({
                "code": "CONTRADICTED_CLAIM_LEAK",
                "severity": "BLOCKING",
                "message": f"Script narration contains rejected/contradicted claim: {bad_text[:140]}",
                "overlap": round(overlap, 3),
            })

    # Build dossier grounding corpus from research claims + abstracts + safe wording + topic
    dossier_texts = [
        str(script.get("title") or ""),
        str(res.get("topic") or ""),
        " ".join(str(x) for x in (fc.get("safe_wording") or [])),
    ]
    for kc in list(res.get("key_claims") or []):
        dossier_texts.append(str(kc.get("claim") if isinstance(kc, dict) else kc))
    for ss in list(res.get("scholarly_sources") or []):
        if isinstance(ss, dict):
            dossier_texts.append(f"{ss.get('title', '')} {ss.get('abstract', '')} {ss.get('snippet', '')}")
    if story_blueprint:
        for b in list(story_blueprint.get("beats") or []):
            dossier_texts.append(str(b.get("summary") or ""))

    dossier_blob = " ".join(dossier_texts)
    dossier_nums = _extract_numbers(dossier_blob)
    nar_nums = _extract_numbers(narration)
    # Allow standard editorial numbers like 90 (seconds), 24 (hours), or small round decades if benign
    ungrounded_nums = sorted(n for n in (nar_nums - dossier_nums) if n not in {"24", "60", "90", "100"})
    story_sub = str((story_blueprint or {}).get("story_subtype") or "").lower()
    is_creative_story = (pillar == "story" and story_sub in CREATIVE_TRADITIONAL_SUBTYPES)

    if ungrounded_nums and not is_creative_story:
        warnings.append({
            "code": "UNGROUNDED_QUANTITATIVE_VALUE",
            "severity": "WARNING",
            "message": f"Script mentions quantitative figures not found verbatim in research dossier: {ungrounded_nums[:6]}",
            "values": ungrounded_nums[:6],
        })

    # Sentence-level lexical grounding ratio
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", narration) if s.strip()]
    dossier_tokens = _token_set(dossier_blob)
    grounded = 0
    for s in sentences:
        stoks = _token_set(s)
        if not stoks or len(stoks & dossier_tokens) >= 1 or is_creative_story:
            grounded += 1
    grounded_ratio = round(grounded / max(1, len(sentences)), 3)

    if not is_creative_story and len(sentences) >= 3 and grounded_ratio < 0.35 and dossier_tokens:
        violations.append({
            "code": "SCRIPT_DRIFTED_FROM_RESEARCH",
            "severity": "BLOCKING",
            "message": f"Only {grounded}/{len(sentences)} script sentences connect lexically to retrieved research dossier.",
            "grounded_ratio": grounded_ratio,
        })

    passed = not any(v.get("severity") == "BLOCKING" for v in violations)
    return {
        "passed": passed,
        "status": "PASS" if passed else "FAIL",
        "pillar": pillar,
        "sentence_count": len(sentences),
        "grounded_claim_ratio": grounded_ratio,
        "violations": violations,
        "warnings": warnings,
        "checked_at": _utc_now(),
    }


def build_agent_execution_report(job_dir: Path, status_dict: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build consolidated Phase 2 multi-agent execution & contract report for a completed/failed job."""
    dag_meta = validate_logical_agent_dag()
    stages = list((status_dict or {}).get("stages") or [])
    artifact_checks: dict[str, Any] = {}
    stage_to_file = {
        "StudioManager": "00_studio_brief.json",
        "TrendScout": "01_idea.json",
        "Researcher": "02_research.json",
        "FactChecker": "03_fact_check.json",
        "StoryArchitect": "04a_story_blueprint.json",
        "Scriptwriter": "04_script.json",
        "PostScriptFactCheckQA": "04b_post_script_fact_check.json",
        "CreativeDirector": "05_storyboard.json",
        "VoiceDirector": "07_voice_plan.json",
    }
    for agent_name, fname in stage_to_file.items():
        p = Path(job_dir) / fname
        if p.is_file():
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
                ok, msg = validate_agent_output(agent_name, payload)
                artifact_checks[agent_name] = {"present": True, "file": fname, "contract_valid": ok, "detail": msg}
            except Exception as exc:
                artifact_checks[agent_name] = {"present": True, "file": fname, "contract_valid": False, "detail": str(exc)}
        else:
            artifact_checks[agent_name] = {"present": False, "file": fname, "contract_valid": None, "detail": "Not executed / not applicable"}

    return {
        "schema_version": "phase2_agent_execution_v1",
        "dag": {"logical_agent_count": dag_meta["count"], "acyclic": dag_meta["acyclic"]},
        "mode": dict((status_dict or {}).get("mode") or {}),
        "stages_summary": [
            {"key": s.get("key"), "state": s.get("state"), "detail": s.get("detail")}
            for s in stages
        ],
        "contracts": artifact_checks,
        "generated_at": _utc_now(),
    }
