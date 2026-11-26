"""Unified Observability, Diagnostics & Secret-Redacted Production Reporting (Workstream 7).

Provides one consistent operator diagnostic classification and unified job report
across Web UI, CLI, and queue orchestration, ensuring API keys/tokens are never
exposed in logs or artifacts.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.google_quota import read_local_host_resources
from core.provider_manager import redact_secrets

OPERATOR_STATUSES: frozenset[str] = frozenset({
    "PRODUCTION_FAILED",
    "PRODUCTION_PAUSED",
    "PROVIDER_UNAVAILABLE",
    "HUMAN_REVIEW_REQUIRED",
    "EVIDENCE_INSUFFICIENT",
    "QA_FAILED",
    "PUBLICATION_BLOCKED",
    "VERIFIED_AWAITING_APPROVAL",
})


def _scrub_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_scrub_obj(v) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_obj(v) for k, v in value.items()}
    return value


def classify_operator_status(report_or_status: dict[str, Any]) -> dict[str, str]:
    """Classify job/report state into an actionable, unambiguous operator status."""
    err = report_or_status.get("error") or {}
    err_type = str(err.get("type") or "").upper()
    err_msg = redact_secrets(str(err.get("message") or ""))
    status = str(report_or_status.get("status") or "").upper()
    pub_status = str(report_or_status.get("approval_status") or "").upper()
    fc_gate = str(report_or_status.get("evidence_gate_status") or "").upper()
    sem_status = str(report_or_status.get("semantic_qa_status") or "").upper()
    cre_status = str(report_or_status.get("creative_qa_status") or "").upper()
    tech_status = str(report_or_status.get("technical_qa_status") or "").upper()

    if "WAITING_FOR" in err_type or "PROVIDER" in err_type or "429" in err_msg or "503" in err_msg:
        return {
            "operator_status": "PROVIDER_UNAVAILABLE",
            "human_message": err_msg or "All eligible LLM providers are currently unavailable.",
            "next_action": "Verify Ollama or cloud API quota, then resume from checkpoint.",
        }
    if "PAUSED" in status or "AUTH" in err_type:
        return {
            "operator_status": "PRODUCTION_PAUSED",
            "human_message": err_msg or "Production paused awaiting credentials or operator action.",
            "next_action": "Resolve configuration/credentials and resume.",
        }
    if "EVIDENCE" in err_type or fc_gate in {"INSUFFICIENT_EVIDENCE", "CONTRADICTED_BLOCKED", "BLOCKED_EVIDENCE"}:
        return {
            "operator_status": "EVIDENCE_INSUFFICIENT",
            "human_message": err_msg or "Evidence gate blocked episode due to insufficient verified sources/claims.",
            "next_action": "Narrow topic angle or supply verifiable sources; do not bypass fact-checking.",
        }
    if "QA_FAILED" in err_type or tech_status == "FAILED" or cre_status == "FAILED" or sem_status == "FAILED":
        return {
            "operator_status": "QA_FAILED",
            "human_message": err_msg or "Mandatory Technical, Creative, or Semantic QA gate failed.",
            "next_action": "Inspect failing QA report dimensions before re-rendering.",
        }
    if "PUBLICATION" in err_type or "APPROVAL" in err_type:
        return {
            "operator_status": "PUBLICATION_BLOCKED",
            "human_message": err_msg or "Publication blocked by security or approval gate.",
            "next_action": "Complete human review and approval gates in Screening Room.",
        }
    if status == "FAILED":
        return {
            "operator_status": "PRODUCTION_FAILED",
            "human_message": err_msg or "Production failed.",
            "next_action": "Inspect error.json and failed stage logs, then resume.",
        }
    if status in {"VERIFIED", "VERIFIED_TECHNICAL_DELIVERY"}:
        if "HUMAN_SOURCE_REVIEW" in pub_status or sem_status == "NEEDS_HUMAN_REVIEW" or report_or_status.get("approval_required", True):
            return {
                "operator_status": "HUMAN_REVIEW_REQUIRED"
                if ("HUMAN_SOURCE_REVIEW" in pub_status or sem_status == "NEEDS_HUMAN_REVIEW")
                else "VERIFIED_AWAITING_APPROVAL",
                "human_message": "Episode passed automated gates and requires explicit human review/approval before publication.",
                "next_action": "Watch full video + audio in Screening Room and record creative_review & publication decisions.",
            }
    return {
        "operator_status": "PRODUCTION_PAUSED" if status == "RUNNING" else "HUMAN_REVIEW_REQUIRED",
        "human_message": redact_secrets(str(report_or_status.get("delivery_status") or status or "Pending review.")),
        "next_action": "Inspect Screening Room episode details.",
    }


def build_unified_production_report(
    *,
    job_id: str,
    topic: str,
    category: str,
    started_at: str,
    finished_at: str | None = None,
    current_stage: str | None = None,
    canonical_state: str = "CREATED",
    agent_history: list[dict[str, Any]] | None = None,
    provider_history: list[str] | None = None,
    fallback_events: list[str] | None = None,
    retry_counts: dict[str, int] | int = 0,
    token_usage: dict[str, Any] | int | None = None,
    api_errors: list[str] | None = None,
    render_duration_seconds: float | None = None,
    qa_results: dict[str, Any] | None = None,
    evidence_status: dict[str, Any] | None = None,
    human_approval_status: str = "PENDING_HUMAN_REVIEW",
    final_artifact_location: str = "",
    final_artifact_hash: str = "",
    jobs_dir: Path | None = None,
) -> dict[str, Any]:
    """Assemble the canonical secret-free Workstream 7 unified production observability report."""
    host_res = {}
    if jobs_dir is not None:
        try:
            host_res = read_local_host_resources(jobs_dir)
        except Exception:
            host_res = {}

    fin = finished_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    report: dict[str, Any] = {
        "schema_version": "terramind.observability/1.0",
        "job_id": str(job_id),
        "topic": str(topic),
        "category": str(category),
        "start_time": str(started_at),
        "end_time": str(fin),
        "current_stage": current_stage,
        "canonical_state": str(canonical_state),
        "agent_execution_history": _scrub_obj(list(agent_history or [])),
        "provider_history": _scrub_obj(list(provider_history or [])),
        "fallback_events": _scrub_obj(list(fallback_events or [])),
        "retry_counts": _scrub_obj(retry_counts),
        "token_usage": _scrub_obj(token_usage if token_usage is not None else {"total_tokens": 0}),
        "api_errors": _scrub_obj(list(api_errors or [])),
        "local_resource_usage": _scrub_obj(host_res),
        "render_duration_seconds": render_duration_seconds,
        "qa_results": _scrub_obj(dict(qa_results or {})),
        "evidence_status": _scrub_obj(dict(evidence_status or {})),
        "human_approval_status": str(human_approval_status),
        "final_artifact_location": str(final_artifact_location),
        "final_artifact_hash": str(final_artifact_hash),
    }
    diag = classify_operator_status({
        "status": "VERIFIED" if canonical_state in ("HUMAN_REVIEW", "APPROVED", "PUBLISHED") else canonical_state,
        "approval_status": human_approval_status,
        "evidence_gate_status": (evidence_status or {}).get("evidence_gate_status"),
        "technical_qa_status": (qa_results or {}).get("technical_qa_status"),
        "creative_qa_status": (qa_results or {}).get("creative_qa_status"),
        "semantic_qa_status": (qa_results or {}).get("semantic_qa_status"),
        "error": {"message": "; ".join(report["api_errors"])} if report["api_errors"] else {},
    })
    report["operator_diagnostic"] = diag
    return _scrub_obj(report)
