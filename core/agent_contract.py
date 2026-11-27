"""Canonical TerraMind Agent Execution Contracts & 10-Category Failure Taxonomy.

Defines formal input/output validation schemas, timeouts, retry limits, provider
selection rules, and deterministic failure classification across all agents.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FAILURE_TAXONOMY: frozenset[str] = frozenset({
    "TRANSIENT_NETWORK",
    "RATE_LIMIT",
    "PROVIDER_UNAVAILABLE",
    "AUTH_FAILURE",
    "INVALID_RESPONSE",
    "SCHEMA_VALIDATION_FAILURE",
    "LOCAL_INFERENCE_FAILURE",
    "OUT_OF_MEMORY",
    "RENDERING_FAILURE",
    "PERMANENT_CONTENT_OR_EVIDENCE_FAILURE",
})

RETRYABLE_FAILURE_CLASSES: frozenset[str] = frozenset({
    "TRANSIENT_NETWORK",
    "RATE_LIMIT",
    "PROVIDER_UNAVAILABLE",
})


def classify_runtime_failure(
    error_type: str | None,
    message: str | None = "",
    *,
    status_code: int | None = None,
) -> dict[str, Any]:
    """Deterministically classify any agent/provider/render failure into the 10 canonical classes."""
    et = str(error_type or "").upper().strip()
    msg = str(message or "").lower()

    if status_code in (401, 403) or any(k in et for k in ("AUTH", "PERMISSION")) or any(
        k in msg for k in ("unauthorized", "invalid api key", "invalid_api_key", "forbidden", "authentication")
    ):
        cls = "AUTH_FAILURE"
    elif status_code == 429 or "QUOTA" in et or "RATE_LIMIT" in et or any(
        k in msg for k in ("429", "quota", "rate limit", "too many requests", "resource_exhausted")
    ):
        cls = "RATE_LIMIT"
    elif "MEMORY" in et or "OOM" in et or any(
        k in msg for k in ("out of memory", "cannot allocate memory", "killed", "oom")
    ):
        cls = "OUT_OF_MEMORY"
    elif status_code in (502, 503, 504) or "PROVIDER_UNAVAILABLE" in et or "WAITING_FOR" in et or any(
        k in msg for k in ("503", "unavailable", "high demand", "service unavailable", "circuit breaker", "circuit open")
    ):
        cls = "PROVIDER_UNAVAILABLE"
    elif any(k in et for k in ("TIMEOUT", "CONNECTION", "NETWORK")) or any(
        k in msg for k in ("timed out", "timeout", "connection refused", "connection reset", "name resolution", "database is locked")
    ):
        cls = "TRANSIENT_NETWORK"
    elif "OLLAMA" in msg or "LOCAL_INFERENCE" in et:
        cls = "LOCAL_INFERENCE_FAILURE"
    elif any(k in et for k in ("SCHEMA", "HANDOFF")) or "schema" in msg or "missing required" in msg:
        cls = "SCHEMA_VALIDATION_FAILURE"
    elif any(k in et for k in ("JSON", "PARSE", "RESPONSE")) or "invalid json" in msg or "empty response" in msg:
        cls = "INVALID_RESPONSE"
    elif any(k in et for k in ("RENDER", "FFMPEG", "DURATION", "VOICE")) or "ffmpeg" in msg or "pocket-tts" in msg:
        cls = "RENDERING_FAILURE"
    elif any(k in et for k in ("EVIDENCE", "FACT", "QUALITYGATE", "CREATIVE_QA", "TECHNICAL_QA", "SEMANTIC_QA", "INPUTERROR")):
        cls = "PERMANENT_CONTENT_OR_EVIDENCE_FAILURE"
    else:
        cls = "PERMANENT_CONTENT_OR_EVIDENCE_FAILURE"

    retryable = cls in RETRYABLE_FAILURE_CLASSES
    op_map = {
        "TRANSIENT_NETWORK": "PROVIDER_UNAVAILABLE",
        "RATE_LIMIT": "PROVIDER_UNAVAILABLE",
        "PROVIDER_UNAVAILABLE": "PROVIDER_UNAVAILABLE",
        "AUTH_FAILURE": "PRODUCTION_PAUSED",
        "INVALID_RESPONSE": "PRODUCTION_FAILED",
        "SCHEMA_VALIDATION_FAILURE": "PRODUCTION_FAILED",
        "LOCAL_INFERENCE_FAILURE": "PROVIDER_UNAVAILABLE",
        "OUT_OF_MEMORY": "PRODUCTION_FAILED",
        "RENDERING_FAILURE": "PRODUCTION_FAILED",
        "PERMANENT_CONTENT_OR_EVIDENCE_FAILURE": "EVIDENCE_INSUFFICIENT"
        if ("EVIDENCE" in et or "evidence" in msg)
        else ("QA_FAILED" if "QA" in et else "PRODUCTION_FAILED"),
    }
    return {
        "failure_class": cls,
        "retryable": retryable,
        "operator_status": op_map.get(cls, "PRODUCTION_FAILED"),
        "recommended_action": (
            "Automatic bounded retry / failover eligible."
            if retryable
            else "Do not blindly retry; inspect failure artifact, credentials, evidence, or host resources."
        ),
    }


@dataclass(frozen=True)
class AgentContract:
    name: str
    version: str
    capability: str
    required_input_keys: tuple[str, ...]
    required_output_any: tuple[str, ...]
    timeout_seconds: int
    retry_limit: int
    primary_provider: str
    local_fallback_allowed: bool
    checkpoint_stage_id: str


CANONICAL_AGENT_CONTRACTS: dict[str, AgentContract] = {
    "StudioManager": AgentContract(
        name="StudioManager",
        version="1.1",
        capability="production_brief",
        required_input_keys=("topic", "pillar"),
        required_output_any=("production_goal", "creative_principle", "audience", "angle"),
        timeout_seconds=60,
        retry_limit=3,
        primary_provider="gemini",
        local_fallback_allowed=True,
        checkpoint_stage_id="00_studio_brief",
    ),
    "TrendScout": AgentContract(
        name="TrendScout",
        version="1.1",
        capability="topic_framing",
        required_input_keys=("topic", "pillar"),
        required_output_any=("topic", "working_title", "hook", "angle"),
        timeout_seconds=60,
        retry_limit=3,
        primary_provider="gemini",
        local_fallback_allowed=True,
        checkpoint_stage_id="01_idea",
    ),
    "Researcher": AgentContract(
        name="Researcher",
        version="2.0",
        capability="scholarly_retrieval_and_claim_mapping",
        required_input_keys=("topic",),
        required_output_any=("key_claims", "scholarly_sources", "research_question", "key_facts"),
        timeout_seconds=180,
        retry_limit=3,
        primary_provider="gemini+openalex+crossref",
        local_fallback_allowed=True,
        checkpoint_stage_id="02_research",
    ),
    "FactChecker": AgentContract(
        name="FactChecker",
        version="2.0",
        capability="claim_and_evidence_verification",
        required_input_keys=("research",),
        required_output_any=("verdict", "claim_assessments", "evidence_gate_status"),
        timeout_seconds=120,
        retry_limit=3,
        primary_provider="gemini+deterministic_gate",
        local_fallback_allowed=True,
        checkpoint_stage_id="03_fact_check",
    ),
    "Scriptwriter": AgentContract(
        name="Scriptwriter",
        version="1.5",
        capability="narration_scriptwriting",
        required_input_keys=("topic", "research"),
        required_output_any=("scenes", "narration", "title", "hook"),
        timeout_seconds=120,
        retry_limit=3,
        primary_provider="gemini",
        local_fallback_allowed=True,
        checkpoint_stage_id="04_script_agent",
    ),
    "CreativeDirector": AgentContract(
        name="CreativeDirector",
        version="2.0",
        capability="storyboarding_and_scene_graph",
        required_input_keys=("topic", "script"),
        required_output_any=("scenes", "visual_style", "storyboard", "shots"),
        timeout_seconds=120,
        retry_limit=3,
        primary_provider="gemini+asset_intelligence",
        local_fallback_allowed=True,
        checkpoint_stage_id="05_storyboard_agent",
    ),
    "VoiceDirector": AgentContract(
        name="VoiceDirector",
        version="1.2",
        capability="narration_pacing_and_tts",
        required_input_keys=("topic", "script"),
        required_output_any=("voice_profile", "delivery_map", "pacing_notes", "scenes", "pacing", "tone"),
        timeout_seconds=180,
        retry_limit=2,
        primary_provider="gemini+pocket_tts",
        local_fallback_allowed=True,
        checkpoint_stage_id="06_voice_plan",
    ),
    "StoryArchitect": AgentContract(
        name="StoryArchitect",
        version="2.0",
        capability="story_blueprint_and_epistemic_classification",
        required_input_keys=("topic",),
        required_output_any=("beats", "story_subtype", "story_claims"),
        timeout_seconds=90,
        retry_limit=2,
        primary_provider="gemini",
        local_fallback_allowed=True,
        checkpoint_stage_id="04a_story_blueprint",
    ),
    "PostScriptFactCheckQA": AgentContract(
        name="PostScriptFactCheckQA",
        version="2.0",
        capability="post_script_dossier_audit",
        required_input_keys=("script",),
        required_output_any=("passed", "status", "grounded_claim_ratio"),
        timeout_seconds=30,
        retry_limit=1,
        primary_provider="deterministic",
        local_fallback_allowed=True,
        checkpoint_stage_id="04b_post_script_fact_check",
    ),
    "CreativeOrchestrator": AgentContract(
        name="CreativeOrchestrator",
        version="2.0",
        capability="multi_agent_dag_routing",
        required_input_keys=("topic",),
        required_output_any=("dag", "contracts", "stages_summary"),
        timeout_seconds=30,
        retry_limit=1,
        primary_provider="deterministic",
        local_fallback_allowed=True,
        checkpoint_stage_id="agent_execution_report",
    ),
}


def get_agent_contract(agent_name: str) -> AgentContract | None:
    if agent_name in CANONICAL_AGENT_CONTRACTS:
        return CANONICAL_AGENT_CONTRACTS[agent_name]
    low = str(agent_name or "").strip().lower().replace("_", "").replace(" ", "")
    aliases = {
        "manager": "StudioManager",
        "studiodirector": "StudioManager",
        "scout": "TrendScout",
        "trendscout": "TrendScout",
        "research": "Researcher",
        "researcher": "Researcher",
        "factcheck": "FactChecker",
        "factchecker": "FactChecker",
        "script": "Scriptwriter",
        "scriptwriter": "Scriptwriter",
        "storyboard": "CreativeDirector",
        "creativedirector": "CreativeDirector",
        "voiceplan": "VoiceDirector",
        "voicedirector": "VoiceDirector",
        "storyarchitect": "StoryArchitect",
        "story": "StoryArchitect",
        "postscriptfactcheckqa": "PostScriptFactCheckQA",
        "postscriptqa": "PostScriptFactCheckQA",
        "creativeorchestrator": "CreativeOrchestrator",
    }
    key = aliases.get(low)
    return CANONICAL_AGENT_CONTRACTS.get(key) if key else None


_EXPECTED_LIST_FIELDS: frozenset[str] = frozenset({
    "scenes", "beats", "scholarly_sources", "key_claims",
    "claim_assessments", "story_claims", "shots",
})


def validate_agent_output(agent_name: str, output: Any) -> tuple[bool, str]:
    """Validate structured agent output against its contract before propagating downstream."""
    if not isinstance(output, dict) or not output:
        return False, f"Agent '{agent_name}' returned non-dict or empty payload."
    for key in _EXPECTED_LIST_FIELDS:
        if key in output and output[key] is not None and not isinstance(output[key], list):
            return False, f"Agent '{agent_name}' output field '{key}' must be a list, got {type(output[key]).__name__}."
    contract = get_agent_contract(agent_name)
    if contract is None:
        return True, "PASSED"
    if contract.required_output_any and not any(output.get(k) not in (None, "", [], {}) for k in contract.required_output_any):
        return False, f"Agent '{agent_name}' output missing required contract fields (any of {contract.required_output_any})."
    return True, "PASSED"
