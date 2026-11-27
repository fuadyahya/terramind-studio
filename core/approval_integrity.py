"""Canonical Human Approval Storage, Artifact Hash Binding & Fail-Closed Publication Gate.

Addresses both P0 publication security defects:
  - Defect A: Unifies canonical disk storage on `approvals.json` (while still checking
    legacy `approval.json` if present so old records cannot conflict or spoof).
  - Defect B: Replaces `any(...)` checks with strict latest-decision-wins policy per gate,
    and binds every approval to `job_id`, `approval_id`, `expires_at`, `film_sha256`,
    `production_report_sha256`, and QA/evidence artifact hashes.
  - Fail-closed release gate: missing, malformed, rejected, expired, mismatched, or
    unverified QC/evidence/approval artifacts ALWAYS block publication.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.duration_policy import MAX_VIDEO_DURATION_SECONDS, check_hard_duration_limit

CANONICAL_APPROVAL_FILENAME = "approvals.json"
LEGACY_APPROVAL_FILENAME = "approval.json"
APPROVAL_SCHEMA_VERSION = 2
APPROVAL_GATES: tuple[str, ...] = ("creative_review", "publication")
APPROVAL_DECISIONS: tuple[str, ...] = ("APPROVED", "REJECTED")
DEFAULT_APPROVAL_TTL_DAYS = 30

FORBIDDEN_AUTOMATED_REVIEWERS: frozenset[str] = frozenset({
    "system", "auto", "automated", "bot", "scheduler", "cron",
    "terramind", "ai", "agent", "pipeline", "unknown", "none", "null",
    "llm", "ollama", "gemini", "openai", "groq", "claude", "assistant",
    "studiomanager", "studio_manager", "studiodirector", "studio_director",
    "trendscout", "trend_scout", "researcher", "factchecker", "fact_checker",
    "storyarchitect", "story_architect", "scriptwriter",
    "creativedirector", "creative_director", "voicedirector", "voice_director",
    "animator", "videoeditor", "video_editor",
    "qualitycontroller", "quality_controller", "publisher",
    "growthanalyst", "growth_analyst", "geminireviewer", "gemini_reviewer",
})

_BLOCKED_FACT_VERDICTS: frozenset[str] = frozenset({
    "FAILED", "NEEDS_REVISION", "FACT_CHECK_FAILED",
    "CONTRADICTED_BLOCKED", "INSUFFICIENT_EVIDENCE",
})
_BLOCKED_EVIDENCE_GATES: frozenset[str] = frozenset({
    "INSUFFICIENT_EVIDENCE", "CONTRADICTED_BLOCKED",
    "BLOCKED_EVIDENCE", "CLAIM_EXTRACTION_FAILED",
})
_BOUND_ARTIFACT_FILENAMES: tuple[str, ...] = (
    "film.mp4",
    "production_report.json",
    "technical_qa.json",
    "creative_qa.json",
    "semantic_qa.json",
    "03_fact_check.json",
)


class ApprovalValidationError(RuntimeError):
    """Raised whenever any fail-closed publication or approval security check fails."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically persist JSON using a sibling temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def compute_file_sha256(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_valid_human_reviewer(reviewer: str | None) -> bool:
    cleaned = str(reviewer or "").strip()
    if not cleaned:
        return False
    low = cleaned.lower()
    if low in FORBIDDEN_AUTOMATED_REVIEWERS:
        return False
    parts = [p for p in re.split(r"[\s_\-]+", low) if p]
    if parts and all(p in FORBIDDEN_AUTOMATED_REVIEWERS for p in parts):
        return False
    return True


def read_canonical_approvals(job_dir: Path, *, strict: bool = False) -> tuple[str | None, list[dict[str, Any]]]:
    """Read canonical `approvals.json`. When `strict=True`, invalid JSON raises ValueError."""
    path = job_dir / CANONICAL_APPROVAL_FILENAME
    if not path.is_file():
        return None, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        if strict:
            raise ValueError(f"Malformed {CANONICAL_APPROVAL_FILENAME}: {exc}") from exc
        return None, []

    if isinstance(data, dict):
        rec_job_id = str(data.get("job_id") or "").strip() or None
        raw_list = data.get("approvals")
        if raw_list is None:
            if strict:
                raise ValueError(f"Malformed {CANONICAL_APPROVAL_FILENAME}: missing 'approvals' list.")
            return rec_job_id, []
        if not isinstance(raw_list, list):
            if strict:
                raise ValueError(f"Malformed {CANONICAL_APPROVAL_FILENAME}: 'approvals' is not a list.")
            return rec_job_id, []
        entries = [e for e in raw_list if isinstance(e, dict)]
        if strict and len(entries) != len(raw_list):
            raise ValueError(f"Malformed {CANONICAL_APPROVAL_FILENAME}: non-object entry in approvals list.")
        return rec_job_id, entries

    if isinstance(data, list):
        entries = [e for e in data if isinstance(e, dict)]
        if strict and len(entries) != len(data):
            raise ValueError(f"Malformed {CANONICAL_APPROVAL_FILENAME}: non-object entry in approvals array.")
        return None, entries

    if strict:
        raise ValueError(f"Malformed {CANONICAL_APPROVAL_FILENAME}: expected JSON object or list.")
    return None, []


def write_canonical_approvals(job_dir: Path, job_id: str, approvals: list[dict[str, Any]]) -> Path:
    """Atomically write canonical `approvals.json`."""
    path = job_dir / CANONICAL_APPROVAL_FILENAME
    atomic_write_json(path, {
        "schema_version": APPROVAL_SCHEMA_VERSION,
        "job_id": job_id,
        "gates": list(APPROVAL_GATES),
        "note": (
            "Append-only human approval history. Latest decision per gate is authoritative; "
            "automated publishing is disabled."
        ),
        "updated_at": utc_now_iso(),
        "approvals": approvals,
    })
    return path


def get_latest_gate_decisions(approvals: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return strictly the latest decision entry per canonical gate (newest overrides older)."""
    latest: dict[str, dict[str, Any]] = {}
    for entry in approvals:
        if not isinstance(entry, dict):
            continue
        gate = str(entry.get("gate") or "").strip().lower()
        if gate in APPROVAL_GATES:
            latest[gate] = entry
    return latest


def collect_artifact_hashes(job_dir: Path) -> dict[str, str]:
    """Compute SHA-256 digests for all existing bound release artifacts in `job_dir`."""
    hashes: dict[str, str] = {}
    for fname in _BOUND_ARTIFACT_FILENAMES:
        fp = job_dir / fname
        if fp.is_file():
            hashes[fname] = compute_file_sha256(fp)
    return hashes


def build_approval_entry(
    *,
    job_id: str,
    gate: str,
    decision: str,
    reviewer: str,
    notes: str | None,
    job_dir: Path,
    job_status: str,
    creative_report: dict[str, Any],
    reported_film_sha256: str | None = None,
    ttl_days: int = DEFAULT_APPROVAL_TTL_DAYS,
) -> dict[str, Any]:
    """Build a canonical human approval entry bound to job identity and artifact hashes."""
    now_dt = datetime.now(timezone.utc)
    expires_dt = now_dt + timedelta(days=max(1, int(ttl_days)))
    hashes = collect_artifact_hashes(job_dir)
    actual_mp4_sha = hashes.get("film.mp4", "")
    # Preserve reported film_sha256 when provided (e.g. review UI / fixtures) and also record actual MP4 hash
    bound_film_sha = str(reported_film_sha256 or actual_mp4_sha or "").strip().lower() or None
    return {
        "approval_id": f"appr_{secrets.token_hex(8)}",
        "job_id": job_id,
        "gate": gate,
        "decision": decision,
        "reviewer": reviewer,
        "notes": notes or None,
        "job_status": job_status,
        "creative_qa_status": str(creative_report.get("status") or "NOT_RUN"),
        "dimensions_passed": creative_report.get("dimensions_passed"),
        "dimensions_total": creative_report.get("dimensions_total"),
        "mandatory_failures": list(creative_report.get("mandatory_failures") or []),
        "film_sha256": bound_film_sha,
        "actual_film_sha256": actual_mp4_sha or None,
        "production_report_sha256": hashes.get("production_report.json"),
        "artifact_hashes": hashes,
        "decided_at": now_dt.isoformat(timespec="seconds"),
        "expires_at": expires_dt.isoformat(timespec="seconds"),
    }


def _load_required_json(path: Path, label: str, job_id: str) -> dict[str, Any]:
    if not path.is_file():
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': required {label} ({path.name}) is missing."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': unreadable {label} ({path.name}): {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': {label} ({path.name}) must be a JSON object."
        )
    return data


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = str(raw).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def validate_publication_eligibility(
    *,
    job_id: str,
    job_dir: Path,
    master_mp4: Path,
    db_approvals: list[dict[str, Any]],
    reviewer: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Perform fail-closed 10-point release verification before any platform publish/schedule."""
    now = now_utc or datetime.now(timezone.utc)

    # 1. Master MP4 must exist and be non-empty
    if not master_mp4.is_file() or master_mp4.stat().st_size <= 0:
        raise ApprovalValidationError(f"Publication blocked for '{job_id}': master video film.mp4 is missing or empty.")
    current_mp4_sha = compute_file_sha256(master_mp4)

    # 2. Human reviewer identity + DB latest-decision verification
    if reviewer is not None and not is_valid_human_reviewer(reviewer):
        raise ApprovalValidationError(
            "Explicit human reviewer confirmation name is required (automated/placeholder identities rejected)."
        )

    db_latest = get_latest_gate_decisions(db_approvals)
    db_creative = db_latest.get("creative_review")
    if db_creative and str(db_creative.get("decision") or "").upper() != "APPROVED":
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': latest creative_review decision in DB is '{db_creative.get('decision')}'."
        )
    db_pub = db_latest.get("publication")
    if not db_pub or str(db_pub.get("decision") or "").upper() != "APPROVED":
        raise ApprovalValidationError(
            f"Episode '{job_id}' does not have an APPROVED human publication gate decision."
        )
    if not is_valid_human_reviewer(db_pub.get("reviewer")):
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': DB approval reviewer '{db_pub.get('reviewer')}' is invalid."
        )
    db_ev = db_pub.get("evidence") if isinstance(db_pub.get("evidence"), dict) else {}
    db_film_sha = str(db_ev.get("film_sha256") or "").strip().lower()
    if db_film_sha and db_film_sha != current_mp4_sha:
        raise ApprovalValidationError(
            f"Approval fingerprint mismatch for '{job_id}': film.mp4 changed after DB approval."
        )

    # 3. Canonical `approvals.json` & legacy `approval.json` verification (fail closed!)
    canon_path = job_dir / CANONICAL_APPROVAL_FILENAME
    legacy_path = job_dir / LEGACY_APPROVAL_FILENAME

    if not canon_path.is_file() and not legacy_path.is_file():
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': canonical {CANONICAL_APPROVAL_FILENAME} is missing."
        )

    if legacy_path.is_file():
        try:
            leg = json.loads(legacy_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ApprovalValidationError(f"Unreadable legacy {LEGACY_APPROVAL_FILENAME} for '{job_id}': {exc}") from exc
        if not isinstance(leg, dict):
            raise ApprovalValidationError(f"Malformed legacy {LEGACY_APPROVAL_FILENAME} for '{job_id}'.")
        leg_status = str(leg.get("decision") or leg.get("status") or "").upper().strip()
        if leg_status and leg_status not in ("APPROVED", "APPROVED_FOR_PUBLICATION"):
            raise ApprovalValidationError(
                f"DB/file approval state conflict for '{job_id}': {LEGACY_APPROVAL_FILENAME} status is '{leg_status}'."
            )
        leg_sha = str(leg.get("film_sha256") or "").strip().lower()
        if leg_sha and leg_sha != current_mp4_sha:
            raise ApprovalValidationError(
                f"Approval fingerprint mismatch for '{job_id}': film.mp4 changed after approval."
            )
        leg_job = str(leg.get("job_id") or "").strip()
        if leg_job and leg_job != job_id:
            raise ApprovalValidationError(
                f"Approval job identity mismatch: {LEGACY_APPROVAL_FILENAME} is for '{leg_job}', not '{job_id}'."
            )

    verified_approval_id = str(db_ev.get("approval_id") or f"db_{db_pub.get('id', 'ok')}")
    if canon_path.is_file():
        try:
            rec_job_id, entries = read_canonical_approvals(job_dir, strict=True)
        except ValueError as exc:
            raise ApprovalValidationError(f"Publication blocked for '{job_id}': {exc}") from exc
        if rec_job_id and rec_job_id != job_id:
            raise ApprovalValidationError(
                f"Approval job identity mismatch for '{job_id}': {CANONICAL_APPROVAL_FILENAME} belongs to '{rec_job_id}'."
            )
        disk_latest = get_latest_gate_decisions(entries)
        disk_creative = disk_latest.get("creative_review")
        if disk_creative and str(disk_creative.get("decision") or "").upper() != "APPROVED":
            raise ApprovalValidationError(
                f"DB/file approval conflict for '{job_id}': latest creative_review is '{disk_creative.get('decision')}'."
            )
        disk_pub = disk_latest.get("publication")
        if not disk_pub:
            raise ApprovalValidationError(
                f"Publication blocked for '{job_id}': no publication entry in {CANONICAL_APPROVAL_FILENAME}."
            )
        dp_dec = str(disk_pub.get("decision") or "").upper().strip()
        if dp_dec not in ("APPROVED", "APPROVED_FOR_PUBLICATION"):
            raise ApprovalValidationError(
                f"DB/file approval state conflict for '{job_id}': {CANONICAL_APPROVAL_FILENAME} publication is '{dp_dec}'."
            )
        dp_job = str(disk_pub.get("job_id") or "").strip()
        if dp_job and dp_job != job_id:
            raise ApprovalValidationError(
                f"Approval job identity mismatch for '{job_id}': approval entry belongs to '{dp_job}'."
            )
        if not is_valid_human_reviewer(disk_pub.get("reviewer")):
            raise ApprovalValidationError(
                f"Publication blocked for '{job_id}': disk approval reviewer '{disk_pub.get('reviewer')}' is invalid."
            )
        if db_ev.get("approval_id") and disk_pub.get("approval_id") and db_ev.get("approval_id") != disk_pub.get("approval_id"):
            raise ApprovalValidationError(
                f"Approval identity conflict for '{job_id}': DB approval_id does not match {CANONICAL_APPROVAL_FILENAME}."
            )
        if disk_pub.get("approval_id"):
            verified_approval_id = str(disk_pub["approval_id"])
        exp_raw = disk_pub.get("expires_at")
        if exp_raw:
            try:
                exp_dt = _parse_iso_utc(exp_raw)
            except ValueError as exc:
                raise ApprovalValidationError(f"Malformed expires_at in {CANONICAL_APPROVAL_FILENAME}: {exc}") from exc
            if exp_dt is not None and now > exp_dt:
                raise ApprovalValidationError(
                    f"Publication approval expired for '{job_id}' at {exp_raw}; re-approve in Screening Room."
                )
        disk_film_sha = str(disk_pub.get("film_sha256") or "").strip().lower()
        disk_actual_sha = str(disk_pub.get("actual_film_sha256") or "").strip().lower()
        if disk_film_sha and disk_film_sha != current_mp4_sha:
            raise ApprovalValidationError(
                f"Approval fingerprint mismatch for '{job_id}': film.mp4 changed after approval."
            )
        if disk_actual_sha and disk_actual_sha != current_mp4_sha:
            raise ApprovalValidationError(
                f"Approval fingerprint mismatch for '{job_id}': actual_film_sha256 changed after approval."
            )
        if not disk_film_sha and not disk_actual_sha:
            raise ApprovalValidationError(
                f"Publication blocked for '{job_id}': canonical approval record missing film_sha256 binding."
            )
        rep_sha_bound = str(disk_pub.get("production_report_sha256") or "").strip().lower()
        rep_file_path = job_dir / "production_report.json"
        if rep_sha_bound and rep_file_path.is_file() and compute_file_sha256(rep_file_path) != rep_sha_bound:
            raise ApprovalValidationError(
                f"Approval fingerprint mismatch for '{job_id}': production_report.json modified after approval."
            )
        bound_map = disk_pub.get("artifact_hashes")
        if isinstance(bound_map, dict):
            for fname, expected_h in bound_map.items():
                if not expected_h:
                    continue
                target = job_dir / str(fname)
                if not target.is_file() or compute_file_sha256(target) != str(expected_h).lower():
                    raise ApprovalValidationError(
                        f"Approval artifact integrity mismatch for '{job_id}': '{fname}' modified or missing after approval."
                    )

    # Also check DB production_report hash binding if stored
    db_rep_sha = str(db_ev.get("production_report_sha256") or "").strip().lower()
    rep_file_path = job_dir / "production_report.json"
    if db_rep_sha and rep_file_path.is_file() and compute_file_sha256(rep_file_path) != db_rep_sha:
        raise ApprovalValidationError(
            f"Approval fingerprint mismatch for '{job_id}': production_report.json changed after DB approval."
        )

    # 4. Technical Media QA (required, PASSED, <= 90.00s)
    tech = _load_required_json(job_dir / "technical_qa.json", "Technical Media QA", job_id)
    t_status = str(tech.get("status") or "").upper().strip()
    if t_status != "PASSED":
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': Technical Media QA status is '{t_status or 'UNKNOWN'}' "
            f"(failed checks: {tech.get('failed_checks')})."
        )
    t_dur = tech.get("duration_seconds")
    if t_dur is None:
        hchk = (tech.get("checks") or {}).get("hard_duration_limit_90s") or {}
        val = hchk.get("value")
        if isinstance(val, dict):
            t_dur = val.get("video_seconds")
    if t_dur is not None:
        d_res = check_hard_duration_limit(t_dur, hard_limit_seconds=MAX_VIDEO_DURATION_SECONDS)
        if not d_res["passed"]:
            raise ApprovalValidationError(f"Publication blocked for '{job_id}': {d_res['reason']}")

    # 5. Creative QA V2.1 (required, PASSED)
    creative = _load_required_json(job_dir / "creative_qa.json", "Creative QA", job_id)
    c_status = str(creative.get("status") or "").upper().strip()
    if c_status != "PASSED":
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': Creative QA status is '{c_status or 'UNKNOWN'}'."
        )

    # 6. Semantic QA (required, 0 blocking defects, not failed)
    sem = _load_required_json(job_dir / "semantic_qa.json", "Semantic QA", job_id)
    s_status = str(sem.get("status") or "").upper().strip()
    blocking = int(sem.get("blocking_defect_count") or 0)
    if s_status in {"FAILED", "BLOCKED", "ERROR"} or blocking > 0:
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': Semantic QA has {blocking} blocking defect(s) (status={s_status})."
        )

    # 7. Fact-Check & Evidence Gate (required, not failed or blocked)
    fc = _load_required_json(job_dir / "03_fact_check.json", "Fact-Check Report", job_id)
    fc_verdict = str(fc.get("verdict") or "").upper().strip()
    fc_gate = str(fc.get("evidence_gate_status") or "").upper().strip()
    manual_skipped = bool(fc.get("skipped") and str(fc.get("mode") or "") == "manual")
    if not manual_skipped:
        if fc_verdict in _BLOCKED_FACT_VERDICTS or fc_gate in _BLOCKED_EVIDENCE_GATES or fc.get("evidence_gate_passed") is False:
            raise ApprovalValidationError(
                f"Publication blocked for '{job_id}': fact-check/evidence gate failed "
                f"(verdict={fc_verdict or 'UNKNOWN'}, evidence_gate={fc_gate or 'UNKNOWN'})."
            )

    # 8. Production Report (required, QC passed, <= 90s, job_id & MP4 SHA-256 match)
    rep = _load_required_json(rep_file_path, "Production Report", job_id)
    rep_job = str(rep.get("job_id") or "").strip()
    if rep_job and rep_job != job_id:
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': production_report.json job_id '{rep_job}' mismatch."
        )
    if str(rep.get("technical_qa_status") or "").upper() != "PASSED":
        raise ApprovalValidationError(f"Publication blocked for '{job_id}': production_report technical_qa_status is not PASSED.")
    if str(rep.get("creative_qa_status") or "").upper() != "PASSED":
        raise ApprovalValidationError(f"Publication blocked for '{job_id}': production_report creative_qa_status is not PASSED.")
    r_dur = rep.get("duration_seconds")
    if r_dur is not None:
        d_res = check_hard_duration_limit(r_dur, hard_limit_seconds=MAX_VIDEO_DURATION_SECONDS)
        if not d_res["passed"]:
            raise ApprovalValidationError(f"Publication blocked for '{job_id}': {d_res['reason']}")
    rep_sha = str(rep.get("film_sha256") or "").strip().lower()
    if rep_sha != current_mp4_sha:
        raise ApprovalValidationError(
            f"Publication blocked for '{job_id}': film.mp4 SHA-256 does not match verified production_report.json."
        )

    return {
        "job_id": job_id,
        "approval_id": verified_approval_id,
        "reviewer": str(db_pub.get("reviewer") or reviewer or ""),
        "film_sha256": current_mp4_sha,
        "production_report_sha256": compute_file_sha256(rep_file_path),
        "gates_verified": True,
    }
