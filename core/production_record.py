"""The production record: what a job ACTUALLY consumed, and one honesty rule.

Every job writes `provenance.json` next to its master. It answers, from
artifacts rather than from intent:

* which LLM provider and model were configured, and **whether a real call
  happened** (`llm.real_calls_made`, `llm.providers_used`),
* which research providers answered, **which source IDs were retrieved**, and
  **whether real evidence was assessed** by the fact checker,
* which TTS backend produced the narration, and the **actual audio artifacts**
  (path, sha256, duration, sample rate) — fixture takes are named as fixtures,
* the **rendered MP4 hash**, size, resolution, frame rate and duration,
* the **technical and TerraMind V2.1 creative QA** verdicts.

`classify_record()` is the single rule for calling a job real production. Both
the pipeline (which writes the record) and `scripts/verify_production.py`
(which refuses to certify a demo) use it, so the two can never disagree about
what "LIVE" means.

Nothing here reads a credential value: only presence and length are recorded.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

LIVE = "LIVE"
DEMO = "DEMO"

# Research statuses that mean "no live retrieval happened".
NON_LIVE_RESEARCH = {
    "NOT_RUN_DEMO", "SKIPPED_DEMO", "NOT_RUN", "DISABLED", None, "",
}

RECORD_FILENAME = "provenance.json"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _file_facts(path: Path) -> dict[str, Any]:
    path = Path(path)
    facts: dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "sha256": None,
        "size_bytes": None,
    }
    if path.is_file():
        facts["sha256"] = _sha256(path)
        facts["size_bytes"] = path.stat().st_size
    return facts


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

def llm_record(settings: dict[str, Any], metrics: dict[str, Any] | None,
               mode_label: str, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Provider, model and whether a real inference actually happened."""
    from core.llm import LLMError, resolve_llm_selection
    env = dict(os.environ if env is None else env)
    llm = settings.get("llm") or {}
    metrics = metrics or {}
    calls = int(metrics.get("total_calls") or 0)
    try:
        sel = resolve_llm_selection(llm, env=env)
    except LLMError:
        sel = {
            "provider": str(llm.get("provider", "hybrid")),
            "primary": str(llm.get("primary", "gemini")),
            "active_provider": "invalid",
            "fallback_engine": str(llm.get("fallback", "ollama")),
            "allow_fallback": bool(llm.get("allow_fallback", True)),
            "model": "",
            "base_url": "",
            "api_key_present": False,
            "selected_via": "invalid",
        }
    return {
        "mode_label": mode_label,
        "demo_agents": "demo" in str(mode_label).lower(),
        "provider": sel["provider"],
        "primary": sel["primary"],
        "active_provider": sel["active_provider"],
        "selected_via": sel["selected_via"],
        "fallback_engine": sel["fallback_engine"],
        "allow_fallback": sel["allow_fallback"],
        "model": sel["model"],
        "base_url": sel["base_url"],
        "api_key_present": sel["api_key_present"],
        "real_calls_made": calls,
        "real_llm_call_occurred": calls > 0,
        "providers_used": list(metrics.get("providers_used") or []),
        "models_used": list(metrics.get("models_used") or []),
        "total_tokens": int(metrics.get("total_tokens") or 0),
        "avg_latency_ms": metrics.get("avg_latency_ms"),
    }


# ---------------------------------------------------------------------------
# Research and evidence
# ---------------------------------------------------------------------------

def research_record(artifact: dict[str, Any], *, demo: bool) -> dict[str, Any]:
    """Which providers answered, which sources were retrieved, and whether the
    retrieval was live. Source IDs are recorded; no source text is copied."""
    status = artifact.get("scholarly_search_status")
    sources = artifact.get("scholarly_sources")
    if not isinstance(sources, list):
        sources = artifact.get("relevant_sources") or artifact.get("sources") or []
    source_ids = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        identifier = (source.get("source_id") or source.get("id")
                      or source.get("doi") or source.get("url"))
        if identifier:
            source_ids.append(str(identifier))
    queries = artifact.get("search_queries_used") or artifact.get("queries_used") \
        or artifact.get("queries") or []
    providers = artifact.get("providers_used") or artifact.get("providers") or []
    if not providers and source_ids:
        # source ids are namespaced by the provider that returned them
        providers = sorted({str(identifier).split(":", 1)[0]
                            for identifier in source_ids if ":" in identifier})
    normalised = status if isinstance(status, str) else ""
    live_performed = bool((not demo) and normalised.strip()
                          and normalised.strip() not in NON_LIVE_RESEARCH)
    return {
        "live_performed": bool(live_performed),
        "demo_mode": bool(demo),
        "scholarly_search_status": status if isinstance(status, str) else None,
        "source_status": artifact.get("source_status"),
        "providers": [str(provider) for provider in providers],
        "provider_endpoints": {
            "openalex": "https://api.openalex.org",
            "crossref": "https://api.crossref.org",
        },
        "source_ids": source_ids,
        "source_count": len(source_ids),
        "relevant_source_count": artifact.get("relevant_source_count"),
        "retrieved_source_count": artifact.get("retrieved_source_count"),
        "queries_used": [str(query) for query in queries],
        "planner_status": (artifact.get("topic_profile") or {}).get("planner_status")
        if isinstance(artifact.get("topic_profile"), dict)
        else artifact.get("planner_status"),
        "evidence_verification":
            (artifact.get("source_verification_summary") or {}).get(
                "evidence_verification")
        if isinstance(artifact.get("source_verification_summary"), dict) else None,
        "uncertainty_notes": artifact.get("uncertainty_notes") or [],
    }


def fact_check_record(artifact: dict[str, Any]) -> dict[str, Any]:
    """Whether real evidence was assessed — zero assessed claims is never a pass."""
    accounting = artifact.get("claim_accounting") or {}
    assessed = int(accounting.get("claims_assessed_count") or 0)
    return {
        "verdict": artifact.get("verdict") or artifact.get("status"),
        "claims_assessed_count": assessed,
        "claims_verified_count": int(accounting.get("claims_verified_count") or 0),
        "evidence_backed_count": int(accounting.get("evidence_backed_count") or 0),
        "research_claim_count": int(accounting.get("research_claim_count") or 0),
        "insufficient_evidence": bool(artifact.get("insufficient_evidence")),
        "source_review_required": bool(artifact.get("source_review_required")),
        "real_evidence_assessed": assessed > 0,
    }


# ---------------------------------------------------------------------------
# Narration
# ---------------------------------------------------------------------------

def audio_record(job_dir: Path, episode: dict[str, Any], settings: dict[str, Any],
                 backend: str, takes_dir: str | None) -> dict[str, Any]:
    """The actual narration artifacts, and whether they were synthesised."""
    job_dir = Path(job_dir)
    audio_cfg = settings.get("audio") or {}
    fixture = str(backend) != "pocket_tts"
    takes: list[dict[str, Any]] = []
    for take in episode.get("takes") or []:
        path = Path(str(take))
        if not path.is_absolute():
            path = job_dir / path
        facts = _file_facts(path)
        facts["take"] = path.stem
        takes.append(facts)
    declared = episode.get("takes") or []
    produced_dir = job_dir / "takes"
    if not takes and produced_dir.is_dir():
        for path in sorted(produced_dir.glob("take*")):
            if path.is_file() and path.suffix.lower() in (".wav", ".mp3", ".flac"):
                facts = _file_facts(path)
                facts["take"] = path.stem
                takes.append(facts)
    attribution = produced_dir / "ATTRIBUTION.txt"
    present = [take for take in takes if take["exists"]]
    missing = [take["path"] for take in takes if not take["exists"]]
    return {
        "backend": str(backend),
        "declared_take_count": len(declared),
        "missing_takes": missing,
        "fixture_audio_used": fixture,
        "takes_dir": str(takes_dir) if takes_dir else None,
        "synthesised_by": (shutil.which("pocket-tts") if not fixture else None),
        "voice": str(audio_cfg.get("voice", "")),
        "language": str(audio_cfg.get("language", "")
                        or settings.get("language", "")),
        "speech_rate": audio_cfg.get("speech_rate"),
        "target_lufs": audio_cfg.get("target_lufs"),
        "take_count": len(present),
        "takes": takes,
        "all_takes_present": bool(takes) and not missing,
        "attribution": _file_facts(attribution) if attribution.is_file() else None,
    }


# ---------------------------------------------------------------------------
# Render and QA
# ---------------------------------------------------------------------------

def render_record(job_dir: Path, report: dict[str, Any]) -> dict[str, Any]:
    job_dir = Path(job_dir)
    film = job_dir / "film.mp4"
    facts = _file_facts(film)
    declared = report.get("film_sha256")
    facts.update({
        "declared_sha256": declared,
        "hash_matches_report": bool(declared) and declared == facts["sha256"],
        "resolution": report.get("resolution"),
        "fps": report.get("fps"),
        "frame_count": report.get("frame_count"),
        "duration_seconds": report.get("duration_seconds"),
        "delivery_window_seconds": report.get("delivery_window_seconds"),
        "video_codec": report.get("video_codec"),
        "audio_codec": report.get("audio_codec"),
        "audio_sync_delta_seconds": report.get("audio_sync_delta_seconds"),
        "motifs": report.get("motifs"),
    })
    return facts


def qa_record(report: dict[str, Any], creative: dict[str, Any]) -> dict[str, Any]:
    creative_block = report.get("creative_qa") or {}
    return {
        "technical_status": report.get("technical_qa_status"),
        "technical_report": "qa.json",
        "audio_audit": report.get("audio_audit"),
        "fact_check_verdict": report.get("fact_check_verdict"),
        "creative_standard": creative.get("standard")
        or creative_block.get("standard"),
        "creative_status": creative.get("status")
        or creative_block.get("status") or "NOT_RUN",
        "creative_dimensions_passed": creative.get("dimensions_passed",
                                                   creative_block.get("dimensions_passed")),
        "creative_dimensions_total": creative.get("dimensions_total",
                                                  creative_block.get("dimensions_total")),
        "creative_mandatory_failures": creative.get("mandatory_failures")
        or creative_block.get("mandatory_failures") or [],
        "creative_llm_used": creative.get("llm_used",
                                          creative_block.get("llm_used")),
        "creative_frames_sampled": creative.get("frames_sampled",
                                                creative_block.get("frames_sampled")),
        "delivery_status": report.get("delivery_status"),
        "approval_required": report.get("approval_required"),
        "approval_status": report.get("approval_status"),
        "auto_publish_allowed": report.get("auto_publish_allowed", False),
    }


# ---------------------------------------------------------------------------
# The honesty rule
# ---------------------------------------------------------------------------

def classify_record(record: dict[str, Any]) -> tuple[str, bool, list[str]]:
    """`(mode, is_real_production, reasons)`.

    LIVE requires every one of: no demo agents, a real Deploy call with the
    fallback disabled, live retrieval that produced source IDs, evidence
    actually assessed by the fact checker, pocket-tts narration (no fixture
    audio), a rendered master whose hash matches its report, and both QA gates
    passed. Anything else is DEMO, and the reasons say exactly which
    requirement was not met — never silently downgraded, never silently passed.
    """
    reasons: list[str] = []
    llm = record.get("llm") or {}
    research = record.get("research") or {}
    fact_check = record.get("fact_check") or {}
    audio = record.get("audio") or {}
    render = record.get("render") or {}
    qa = record.get("qa") or {}

    from core.llm import SUPPORTED_REAL_PROVIDERS
    active_provider = llm.get("active_provider") or llm.get("primary")
    if llm.get("demo_agents"):
        reasons.append("demo agents were used (built-in drafts, no LLM calls)")
    if not llm.get("real_llm_call_occurred"):
        reasons.append(f"no real LLM call was made "
                       f"(real_calls_made={llm.get('real_calls_made')})")
    if active_provider not in SUPPORTED_REAL_PROVIDERS:
        reasons.append(
            f"LLM provider {active_provider!r} is not an approved real provider "
            f"({', '.join(SUPPORTED_REAL_PROVIDERS)})"
        )
    providers_used = [str(p).lower() for p in (llm.get("providers_used") or []) if p]
    if "mock" in providers_used or "demo" in providers_used:
        reasons.append(f"non-production LLM provider recorded in metrics: {providers_used}")
    elif active_provider in SUPPORTED_REAL_PROVIDERS and providers_used:
        unexpected = [p for p in providers_used if p != active_provider]
        if unexpected:
            reasons.append(
                f"LLM provider mismatch: configured {active_provider!r} "
                f"but metrics recorded {providers_used}"
            )
    if llm.get("allow_fallback"):
        reasons.append("llm.allow_fallback is true: a provider failure could "
                       "silently switch models")
    if not research.get("live_performed"):
        reasons.append(
            f"no live scholarly retrieval "
            f"(scholarly_search_status={research.get('scholarly_search_status')!r})")
    if not research.get("source_ids"):
        reasons.append("no source IDs were retrieved, so nothing is traceable")
    if not fact_check.get("real_evidence_assessed"):
        reasons.append(
            f"no evidence was assessed "
            f"(claims_assessed_count={fact_check.get('claims_assessed_count')})")
    if audio.get("backend") != "pocket_tts":
        reasons.append(f"narration backend is {audio.get('backend')!r}, "
                       "not pocket_tts")
    if audio.get("fixture_audio_used"):
        reasons.append(
            f"fixture audio was used (takes_dir={audio.get('takes_dir')!r})")
    if not audio.get("all_takes_present"):
        reasons.append("not every narration take exists on disk")
    if not render.get("exists"):
        reasons.append("no rendered master (film.mp4) exists")
    if not render.get("hash_matches_report"):
        reasons.append("the master's sha256 does not match production_report")
    if qa.get("technical_status") != "PASSED":
        reasons.append(f"technical QA is {qa.get('technical_status')!r}")
    if qa.get("creative_status") != "PASSED":
        reasons.append(
            f"creative QA is {qa.get('creative_status')!r} "
            f"({qa.get('creative_dimensions_passed')}/"
            f"{qa.get('creative_dimensions_total')} dimensions)")

    is_real = not reasons
    return (LIVE if is_real else DEMO), is_real, reasons


def build_record(job_dir: Path, settings: dict[str, Any], *, mode_label: str,
                 voice_backend: str, takes_dir: str | None,
                 llm_metrics: dict[str, Any] | None,
                 demo: bool, readiness: dict[str, Any] | None = None,
                 env: dict[str, str] | None = None) -> dict[str, Any]:
    """Assemble `provenance.json` from the job's own artifacts."""
    job_dir = Path(job_dir)
    status = _read_json(job_dir / "status.json")
    report = _read_json(job_dir / "production_report.json")
    creative = _read_json(job_dir / "creative_qa.json")
    episode = _read_json(job_dir / "episode.json")
    research_artifact = _read_json(job_dir / "02_research.json")
    fact_check_artifact = _read_json(job_dir / "03_fact_check.json")
    handoff = _read_json(job_dir / "handoff_validation.json")

    effective_metrics = dict(llm_metrics or {})
    if not demo and int(effective_metrics.get("total_calls") or 0) == 0:
        # When a real job is resumed past LLM stages, recover its persisted real
        # LLM calls strictly from handoff_validation.json stage provenance.
        h_calls = 0
        h_providers: set[str] = set()
        h_models: set[str] = set()
        for rep in (handoff.get("reports") or []):
            if not isinstance(rep, dict):
                continue
            prov = rep.get("provenance") or {}
            if not isinstance(prov, dict):
                continue
            calls_i = int(prov.get("llm_calls") or 0)
            p_used = [str(p).lower() for p in (prov.get("providers_used") or []) if p]
            if calls_i > 0 and p_used and not any(p in ("demo", "mock") for p in p_used):
                h_calls += calls_i
                h_providers.update(p_used)
                h_models.update(str(m) for m in (prov.get("models_used") or []) if m)
        if h_calls > 0:
            effective_metrics["total_calls"] = h_calls
            effective_metrics["providers_used"] = sorted(h_providers)
            effective_metrics["models_used"] = sorted(h_models)

    record: dict[str, Any] = {
        "job_id": status.get("job_id") or report.get("job_id") or job_dir.name,
        "topic": status.get("topic") or report.get("topic"),
        "pillar": report.get("pillar"),
        "record_version": 1,
        "llm": llm_record(settings, effective_metrics, mode_label, env=env),
        "research": research_record(research_artifact, demo=demo),
        "fact_check": fact_check_record(fact_check_artifact),
        "audio": audio_record(job_dir, episode, settings, voice_backend,
                              takes_dir),
        "render": render_record(job_dir, report),
        "qa": qa_record(report, creative),
        "handoff": {
            "mode": handoff.get("mode"),
            "agent_count": handoff.get("agent_count"),
            "blocked_count": handoff.get("blocked_count"),
            "failed_count": handoff.get("failed_count"),
            "warning_count": handoff.get("warning_count"),
        },
        "readiness_at_start": readiness,
        "job_status": status.get("status"),
        "error": status.get("error"),
    }
    mode, is_real, reasons = classify_record(record)
    record["production_mode"] = mode
    record["is_real_production"] = is_real
    record["not_real_production_because"] = reasons
    record["classifier"] = "core.production_record.classify_record"
    record["note"] = (
        "LIVE means every dependency was real: a Deploy call, live retrieval "
        "with traceable sources, assessed evidence, pocket-tts narration and a "
        "master that passed both QA gates. Anything less is DEMO, with the "
        "reasons listed — scripts/verify_production.py applies this same rule."
    )
    return record


def load_record(job_dir: Path) -> dict[str, Any]:
    return _read_json(Path(job_dir) / RECORD_FILENAME)


__all__ = [
    "DEMO", "LIVE", "NON_LIVE_RESEARCH", "RECORD_FILENAME",
    "audio_record", "build_record", "classify_record", "fact_check_record",
    "llm_record", "load_record", "qa_record", "render_record",
    "research_record",
]
