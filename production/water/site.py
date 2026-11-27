"""TerraMind screening room — offline local production website.

Two production paths, one encoder lock (overlapping jobs are rejected):

1. Water v1.0.0 acceptance master (UNCHANGED fixture path):
   POST /produce renders the bundled five-take editorial master into
   delivery/ ; GET /status, /film.mp4 and /qa.json behave exactly as in
   the v1.0.0 release.

2. Dynamic episode production:
   POST /api/episodes {"topic": ..., "pillar": ...} runs the existing agents
   -> voice takes -> episode assembly -> Water renderer -> Technical QA ->
   Creative QA (TerraMind V2.1) in a worker thread. GET /api/episodes/<job_id>
   returns stage-by-stage progress from the persisted status.json
   (restart-safe), plus review, artifact, creative-QA, approval, MP4 preview
   and download routes.

State model (E4/E5): the job directory on disk is authoritative — status.json,
every agent artifact, qa.json, creative_qa.json, production_report.json and
approvals.json. The SQLite database is an index/ledger written best-effort
alongside it, so a job list and its approval history survive a refresh and a
server restart even when the database is disabled or unreachable.

Local trusted use only. No publishing or upload endpoints exist: the only
publication-related action is recording a human publication APPROVAL decision.
Provider status exposes presence flags only — never credentials.
"""
import json
import argparse
import os
import re
import shutil
import tempfile
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, request, send_file

from core.production_readiness import check_readiness
from core.production_record import RECORD_FILENAME as PROVENANCE_FILENAME

from .render import build
from .pipeline import (
    APPROVAL_GATES,
    CREATIVE_STANDARD,
    STAGE_PLAN,
    ProductionError,
    ScreeningRoomPipeline,
)

ROOT = Path(__file__).resolve().parents[2]
DELIVERY = (ROOT / "delivery").resolve()
JOBS = DELIVERY / "jobs"


def _load_dotenv(env_path: Path | None = None) -> None:
    """Load simple KEY=VALUE lines from .env without overriding explicit env vars."""
    path = env_path or (ROOT / ".env")
    if not path.is_file():
        return
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and val and not os.environ.get(key):
                os.environ[key] = val
    except OSError:
        pass


import sys
if "pytest" not in sys.modules and "PYTEST_CURRENT_TEST" not in os.environ:
    _load_dotenv()

class JobAdmission:
    """Single-slot production admission with token ownership.

    Replaces a raw ``threading.Lock`` that was acquired on the HTTP request
    thread and released from a spawned job thread. A primitive lock has no
    owner, so an initialisation failure between acquire and thread start
    leaked it forever, and a second release raised
    ``RuntimeError: release unlocked lock``.

    * ``try_admit()`` returns an opaque token, or ``None`` when busy.
    * ``release(token)`` only frees the slot for the token that owns it, and
      is idempotent: a stale or repeated release is a harmless no-op, so an
      old job can never free a *newer* job's admission.
    * ``release()`` with no token force-frees the slot (legacy/test helper)
      and also never raises.
    The internal guard is held for a few instructions only and is never
    carried across threads.
    """

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._token: object | None = None

    def try_admit(self) -> object | None:
        with self._guard:
            if self._token is not None:
                return None
            self._token = object()
            return self._token

    def release(self, token: object | None = None) -> bool:
        with self._guard:
            if self._token is None:
                return False
            if token is not None and token is not self._token:
                return False
            self._token = None
            return True

    def locked(self) -> bool:
        with self._guard:
            return self._token is not None

    def acquire(self, blocking: bool = False) -> bool:
        """Legacy ``Lock.acquire(False)`` shape; prefer :meth:`try_admit`."""
        return self.try_admit() is not None


app = Flask(__name__)
lock = JobAdmission()
status = 'Ready'                 # fixture render status (Water v1.0.0 semantics)
active_job: str | None = None    # job_id of the running dynamic production


@app.before_request
def _enforce_optional_api_token():
    """Enforce constant-time bearer/header token auth on mutating /api/* routes when TERRAMIND_API_TOKEN is set."""
    expected = str(os.environ.get("TERRAMIND_API_TOKEN") or "").strip()
    if not expected:
        return None
    if request.method in ("GET", "HEAD", "OPTIONS") or not request.path.startswith("/api/"):
        return None
    import hmac as _hmac
    auth_hdr = str(request.headers.get("Authorization") or "").strip()
    supplied = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
    if not supplied:
        supplied = str(request.headers.get("X-TerraMind-Token") or "").strip()
    if not supplied or not _hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        return jsonify(
            error="Unauthorized: valid API token required for mutating /api/* operations.",
            error_type="AUTH_REQUIRED",
        ), 401
    return None

# Database ledger. Best-effort: the filesystem stays authoritative, so a
# missing/locked database never breaks production or the API. Tests set
# DB_ENABLED = False (or inject DB_MANAGER) to keep the real database clean.
DB_ENABLED = True
DB_MANAGER = None

_JOB_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
_ASSET_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.(png|json)$")
LEGACY_PILLARS = ("space",)      # still accepted for historical jobs


def _validate_takes_dir(takes_dir: str | None) -> str | None:
    """Validate optional takes_dir against path traversal and outside-root access.

    Allows paths inside the studio ROOT or the system temp directory (used by
    automated tests) and rejects '..' segments, null bytes, or arbitrary host
    paths such as /etc or user home directories outside ROOT.
    """
    if not takes_dir:
        return None
    if "\x00" in takes_dir:
        return "Invalid takes_dir: null byte rejected."
    raw = Path(takes_dir)
    if ".." in raw.parts:
        return "Invalid takes_dir: parent directory traversal ('..') is not allowed."
    resolved = (raw if raw.is_absolute() else (ROOT / raw)).resolve()
    allowed_roots = (ROOT.resolve(), Path(tempfile.gettempdir()).resolve())
    for base in allowed_roots:
        if resolved == base or str(resolved).startswith(str(base) + os.sep):
            return None
    return "Invalid takes_dir: path must be inside the TerraMind workspace."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_settings():
    from core.utils import load_settings
    return load_settings(ROOT / "config" / "settings.json")


def _configured_pillars() -> list[str]:
    try:
        pillars = _load_settings().get("content_pillars") or []
        return [str(p) for p in pillars if str(p).strip()]
    except Exception:  # pragma: no cover - settings ship with the repo
        return []


def _db():
    """DatabaseManager for the configured database, or None when unavailable."""
    global DB_MANAGER
    if not DB_ENABLED:
        return None
    if DB_MANAGER is not None:
        return DB_MANAGER
    try:
        env_db = str(os.environ.get("TERRAMIND_DB_PATH") or "").strip()
        if env_db:
            from database.manager import DatabaseManager
            DB_MANAGER = DatabaseManager(Path(env_db))
            return DB_MANAGER
        settings = _load_settings()
        db_cfg = settings.get("database") or {}
        if not db_cfg.get("enabled", False):
            return None
        from database.manager import DatabaseManager
        DB_MANAGER = DatabaseManager(ROOT / str(db_cfg.get("path",
                                                           "database/terramind.db")))
        return DB_MANAGER
    except Exception:
        app.logger.warning("database unavailable — filesystem remains authoritative",
                           exc_info=True)
        return None


def _db_call(method: str, *args, **kwargs):
    """Run one database write/read; never let it break a request."""
    manager = _db()
    if manager is None:
        return None
    try:
        return getattr(manager, method)(*args, **kwargs)
    except Exception:
        app.logger.warning("database call %s failed", method, exc_info=True)
        return None


def _safe_job_dir(job_id: str) -> Path | None:
    """Resolve a job directory, rejecting traversal and unknown ids."""
    if not _JOB_ID.match(job_id or ""):
        return None
    folder = (JOBS / job_id).resolve()
    if not str(folder).startswith(str(JOBS.resolve()) + os.sep):
        return None
    return folder if folder.is_dir() else None


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_status(folder: Path):
    return _read_json(folder / "status.json")


def _read_approvals(folder: Path) -> list[dict]:
    """Persistent, append-only approval history for one job (canonical schema)."""
    from core.approval_integrity import read_canonical_approvals
    _job_id, entries = read_canonical_approvals(folder, strict=False)
    return entries


def _write_approvals(folder: Path, approvals: list[dict]) -> None:
    from core.approval_integrity import write_canonical_approvals
    write_canonical_approvals(folder, folder.name, approvals)


# One approval-state vocabulary for the API, the review panel and the SQLite
# ledger: "<GATE>_<DECISION>" for a decided gate, otherwise a blocked/pending
# label. database.manager.record_approval writes the same strings, so the
# website and `sqlite3 database/terramind.db` can never disagree about a job.
APPROVAL_STATUS_LABELS = (
    "PUBLICATION_APPROVED",
    "PUBLICATION_REJECTED",
    "CREATIVE_REVIEW_APPROVED",
    "CREATIVE_REVIEW_REJECTED",
    "BLOCKED_CREATIVE_QA_FAILED",
    "PENDING_HUMAN_REVIEW",
)


def approval_status_label(
    latest: dict[str, dict],
    creative_status: str,
    *,
    invalidated: bool = False,
) -> str:
    """Gate-qualified approval state derived from the latest decision per gate."""
    if invalidated:
        return "PENDING_HUMAN_REVIEW"
    publication = str((latest.get("publication") or {}).get("decision") or "").upper()
    creative_review = str((latest.get("creative_review") or {}).get("decision") or "").upper()
    if publication == "APPROVED":
        return "PUBLICATION_APPROVED"
    if publication == "REJECTED":
        return "PUBLICATION_REJECTED"
    if creative_review == "REJECTED":
        return "CREATIVE_REVIEW_REJECTED"
    if creative_review == "APPROVED":
        return "CREATIVE_REVIEW_APPROVED"
    if str(creative_status or "").upper() == "FAILED":
        return "BLOCKED_CREATIVE_QA_FAILED"
    return "PENDING_HUMAN_REVIEW"


def _approval_state(folder: Path, status_data: dict | None) -> dict:
    """Latest decision per gate, plus artifact-hash invalidation checks."""
    from core.approval_integrity import compute_file_sha256

    approvals = _read_approvals(folder)
    latest: dict[str, dict] = {}
    for entry in approvals:
        gate = str(entry.get("gate") or "")
        if gate in APPROVAL_GATES:
            latest[gate] = entry
    creative = _read_json(folder / "creative_qa.json") or {}
    creative_status = str(creative.get("status") or "NOT_RUN")
    job_status = str((status_data or {}).get("status") or "UNKNOWN")

    has_approved_gate = any(
        str(ent.get("decision") or "").upper() == "APPROVED"
        for ent in latest.values()
    )
    actual_film_sha = compute_file_sha256(folder / "film.mp4") if has_approved_gate else None
    actual_rep_sha = compute_file_sha256(folder / "production_report.json") if has_approved_gate else None
    explicit_inv_reason = str((status_data or {}).get("approval_invalidated_reason") or "").strip()

    invalidated = False
    invalidation_reasons: list[str] = []
    if explicit_inv_reason:
        invalidated = True
        invalidation_reasons.append(explicit_inv_reason)

    for gate_name in ("creative_review", "publication"):
        ent = latest.get(gate_name)
        if not ent or str(ent.get("decision") or "").upper() != "APPROVED":
            continue
        rec_film = str(ent.get("actual_film_sha256") or ent.get("film_sha256") or "").strip()
        rec_rep = str(ent.get("production_report_sha256") or "").strip()
        if rec_film and actual_film_sha and rec_film != actual_film_sha:
            invalidated = True
            invalidation_reasons.append(
                f"{gate_name} approval bound to film.mp4 {rec_film[:12]}…, but current file is {actual_film_sha[:12]}…."
            )
        if rec_rep and actual_rep_sha and rec_rep != actual_rep_sha:
            invalidated = True
            invalidation_reasons.append(
                f"{gate_name} approval bound to production_report.json {rec_rep[:12]}…, but current file is {actual_rep_sha[:12]}…."
            )

    creative_approved = (
        not invalidated and latest.get("creative_review", {}).get("decision") == "APPROVED"
    )
    pub_approved = (
        not invalidated
        and creative_approved
        and latest.get("publication", {}).get("decision") == "APPROVED"
    )
    return {
        "gates": list(APPROVAL_GATES),
        "standard": CREATIVE_STANDARD,
        "job_status": job_status,
        "creative_qa_status": creative_status,
        "creative_dimensions_passed": creative.get("dimensions_passed"),
        "creative_dimensions_total": creative.get("dimensions_total"),
        "creative_mandatory_failures": creative.get("mandatory_failures") or [],
        "decisions": {
            gate: {
                "decision": latest.get(gate, {}).get("decision"),
                "reviewer": latest.get(gate, {}).get("reviewer"),
                "notes": latest.get(gate, {}).get("notes"),
                "decided_at": latest.get(gate, {}).get("decided_at"),
                "approval_id": latest.get(gate, {}).get("approval_id"),
                "film_sha256": latest.get(gate, {}).get("film_sha256"),
            } for gate in APPROVAL_GATES
        },
        "creative_review_approved": creative_approved,
        "publication_approved": pub_approved,
        "approval_invalidated": invalidated,
        "invalidation_reasons": invalidation_reasons,
        "approval_status": approval_status_label(latest, creative_status, invalidated=invalidated),
        "auto_publish_allowed": False,
        "history_count": len(approvals),
    }


def _production_record_summary(folder: Path) -> dict:
    """The job's own production record (`provenance.json`), summarised.

    Answers the one question a reviewer must be able to settle without opening
    a file: was this episode made with real dependencies, and if not, exactly
    which one was missing? Derived by `core.production_record`; the label is
    never inferred from the job's status.
    """
    record = _read_json(folder / PROVENANCE_FILENAME)
    if not record:
        return {
            "available": False,
            "production_mode": None,
            "is_real_production": False,
            "note": "No provenance.json — this job predates the production "
                    "record. Run scripts/write_provenance.py to derive it from "
                    "the job's artifacts.",
        }
    llm = record.get("llm") or {}
    research = record.get("research") or {}
    fact_check = record.get("fact_check") or {}
    audio = record.get("audio") or {}
    render = record.get("render") or {}
    qa = record.get("qa") or {}
    return {
        "available": True,
        "production_mode": record.get("production_mode"),
        "is_real_production": bool(record.get("is_real_production")),
        "not_real_production_because":
            record.get("not_real_production_because") or [],
        "llm": {
            "provider": llm.get("provider"),
            "primary": llm.get("primary"),
            "model": llm.get("model"),
            "allow_fallback": llm.get("allow_fallback"),
            "demo_agents": llm.get("demo_agents"),
            "real_llm_call_occurred": llm.get("real_llm_call_occurred"),
            "real_calls_made": llm.get("real_calls_made"),
            "providers_used": llm.get("providers_used") or [],
        },
        "research": {
            "live_performed": research.get("live_performed"),
            "scholarly_search_status": research.get("scholarly_search_status"),
            "providers": research.get("providers") or [],
            "source_count": research.get("source_count"),
            "source_ids": (research.get("source_ids") or [])[:20],
        },
        "fact_check": {
            "verdict": fact_check.get("verdict"),
            "real_evidence_assessed": fact_check.get("real_evidence_assessed"),
            "claims_assessed_count": fact_check.get("claims_assessed_count"),
            "evidence_backed_count": fact_check.get("evidence_backed_count"),
        },
        "audio": {
            "backend": audio.get("backend"),
            "fixture_audio_used": audio.get("fixture_audio_used"),
            "takes_dir": audio.get("takes_dir"),
            "take_count": audio.get("take_count"),
            "all_takes_present": audio.get("all_takes_present"),
        },
        "render": {
            "exists": render.get("exists"),
            "sha256": render.get("sha256"),
            "hash_matches_report": render.get("hash_matches_report"),
            "size_bytes": render.get("size_bytes"),
        },
        "qa": {
            "technical_status": qa.get("technical_status"),
            "creative_status": qa.get("creative_status"),
            "creative_dimensions_passed": qa.get("creative_dimensions_passed"),
            "creative_dimensions_total": qa.get("creative_dimensions_total"),
        },
        "readiness_at_start": record.get("readiness_at_start"),
        "recorded_at": record.get("recorded_at"),
    }


def _provenance_limitations(status_data: dict, research: dict | None,
                            fact_check: dict | None) -> list[str]:
    """Plain-language limits of what this job actually verified.

    The review panel must never look more trustworthy than the run was: demo
    agents write drafts, not retrieved evidence, and fixture takes are not
    synthesised narration.
    """
    limits: list[str] = []
    mode = status_data.get("mode") or {}
    if "demo" in str(mode.get("llm", "")):
        limits.append("Demo agents: built-in drafts, no LLM calls and no live "
                      "scholarly retrieval.")
    if str(mode.get("tts")) == "file":
        limits.append("Voice comes from a pre-generated takes folder "
                      f"({mode.get('takes_dir') or 'path not recorded'}), not "
                      "from a live text-to-speech synthesis.")
    search_status = str((research or {}).get("scholarly_search_status") or "")
    if search_status in ("NOT_RUN_DEMO", "NOT_RUN", ""):
        limits.append("No source was retrieved, so no claim is evidence-backed.")
    elif search_status in ("FAILED", "NO_RELEVANT_SOURCES"):
        limits.append(f"Scholarly search ended as {search_status}.")
    verification = ((research or {}).get("source_verification_summary") or {})
    if str(verification.get("evidence_verification") or "") == "NOT_ESTABLISHED":
        limits.append("Source evidence verification is NOT_ESTABLISHED.")
    if (fact_check or {}).get("insufficient_evidence"):
        limits.append("Fact check assessed zero claims: "
                      f"{(fact_check or {}).get('verdict') or 'verdict missing'}.")
    for note in (research or {}).get("uncertainty_notes") or []:
        if str(note) not in limits:
            limits.append(str(note))
    return limits


JOB_LIFECYCLE_STATES: tuple[str, ...] = (
    "QUEUED",
    "RESEARCHING",
    "RESEARCH_COMPLETED",
    "CLAIM_EXTRACTION",
    "FACT_CHECKING",
    "FACT_CHECK_FAILED",
    "SCRIPTING",
    "STORYBOARDING",
    "RENDERING",
    "QA",
    "HUMAN_REVIEW",
    "APPROVED",
    "REJECTED",
)


def _derive_lifecycle_and_diagnostics(
    folder: Path,
    status_data: dict,
    states: dict[str, str],
    error: dict,
    approval: dict,
) -> tuple[str, dict | None]:
    """Derive canonical 13-state job lifecycle and structured error diagnostics."""
    job_status = str(status_data.get("status") or "UNKNOWN").upper()
    cur_stage = str(status_data.get("current_stage") or "").lower()
    err_stage = str(error.get("stage") or "").lower()

    if approval.get("publication_approved"):
        lifecycle = "APPROVED"
    elif str(approval.get("approval_status") or "").upper() == "REJECTED":
        lifecycle = "REJECTED"
    elif job_status == "VERIFIED":
        lifecycle = "HUMAN_REVIEW"
    elif job_status == "FAILED" and err_stage == "fact_check":
        lifecycle = "FACT_CHECK_FAILED"
    elif job_status == "FAILED" and err_stage in ("qa", "qa_creative"):
        lifecycle = "REJECTED"
    elif job_status == "QUEUED":
        lifecycle = "QUEUED"
    elif cur_stage == "research":
        lifecycle = "RESEARCHING"
    elif cur_stage == "claim_extraction":
        lifecycle = "CLAIM_EXTRACTION"
    elif cur_stage == "fact_check":
        lifecycle = "FACT_CHECKING"
    elif cur_stage == "script":
        lifecycle = "SCRIPTING"
    elif cur_stage == "storyboard":
        lifecycle = "STORYBOARDING"
    elif cur_stage in ("render", "takes", "episode"):
        lifecycle = "RENDERING"
    elif cur_stage in ("qa", "qa_creative"):
        lifecycle = "QA"
    elif states.get("research") == "PASSED" and states.get("fact_check") == "PENDING":
        lifecycle = "RESEARCH_COMPLETED"
    elif job_status == "FAILED":
        lifecycle = "REJECTED"
    else:
        lifecycle = "QUEUED"

    diagnostics: dict | None = None
    if job_status == "FAILED" or error:
        research = _read_json(folder / "02_research.json") or {}
        fact_check = _read_json(folder / "03_fact_check.json") or {}
        recovery = _read_json(folder / "evidence_recovery.json") or {}
        ver_reports = research.get("source_verification_reports") or []
        valid_sources = sum(
            1 for r in ver_reports
            if isinstance(r, dict) and ((r.get("identity_verification") or {}).get("status") == "IDENTITY_VERIFIED")
        )
        rejected_sources = sum(
            1 for r in ver_reports
            if isinstance(r, dict) and ((r.get("identity_verification") or {}).get("status") in ("IDENTITY_MISMATCH", "IDENTITY_UNVERIFIED"))
        )
        claim_count = int(fact_check.get("claim_count") or len(research.get("key_claims") or []))
        rec_attempts = len(recovery.get("attempts") or [])
        affected = "03_fact_check.json" if err_stage == "fact_check" else (
            "02_research.json" if err_stage == "research" else (
                "creative_qa.json" if err_stage == "qa_creative" else "status.json"
            )
        )
        next_action = (
            "Supply verified abstracts/claims or refine research query terms and resume from fact_check."
            if err_stage == "fact_check"
            else f"Inspect {affected} and resume job after resolving root cause."
        )
        diagnostics = {
            "stage": err_stage or (cur_stage or "unknown"),
            "root_cause": str(error.get("message") or error.get("type") or "Stage execution failed"),
            "affected_artifact": affected,
            "claim_count": claim_count,
            "valid_source_count": valid_sources,
            "rejected_source_count": rejected_sources,
            "recovery_attempts": rec_attempts,
            "next_recommended_action": next_action,
        }
    return lifecycle, diagnostics


def _is_live_job_lock(folder: Path) -> bool:
    """Return True only when job.lock exists AND belongs to an alive OS process."""
    lock_file = folder / "job.lock"
    if not lock_file.is_file():
        return False
    from core.production_state import JobExecutionLock
    probe = JobExecutionLock(folder, folder.name)
    return not probe._is_stale_lock()


def _compute_empirical_progress(folder: Path, status_data: dict) -> dict:
    """Compute discrete stage progress and empirical ETA from local completed jobs (never fabricated)."""
    import statistics

    stages = [s for s in (status_data.get("stages") or []) if isinstance(s, dict)]
    total = len(STAGE_PLAN)
    passed = sum(1 for s in stages if s.get("state") == "PASSED")
    skipped = sum(1 for s in stages if s.get("state") == "SKIPPED")
    completed = passed + skipped
    job_status = str(status_data.get("status") or "UNKNOWN").upper()
    cur_stage = status_data.get("current_stage")

    elapsed = 0.0
    cur_stage_elapsed = 0.0
    now_dt = datetime.now(timezone.utc)
    for s in stages:
        sec = s.get("seconds")
        if isinstance(sec, (int, float)) and sec >= 0:
            elapsed += float(sec)
        elif s.get("state") == "RUNNING" and s.get("started_at"):
            try:
                st_dt = datetime.fromisoformat(str(s["started_at"]).replace("Z", "+00:00"))
                if st_dt.tzinfo is None:
                    st_dt = st_dt.replace(tzinfo=timezone.utc)
                cur_stage_elapsed = max(0.0, (now_dt - st_dt).total_seconds())
                elapsed += cur_stage_elapsed
            except ValueError:
                pass

    elapsed = round(elapsed, 1)
    if job_status == "VERIFIED":
        return {
            "stages_passed": passed,
            "stages_skipped": skipped,
            "stages_completed": completed,
            "stages_total": total,
            "current_stage": None,
            "elapsed_seconds": elapsed,
            "eta_seconds": 0.0,
            "eta_display": "Completed",
            "eta_basis": "completed",
            "eta_sample_count": 0,
        }
    if job_status in ("FAILED", "CANCELLED"):
        return {
            "stages_passed": passed,
            "stages_skipped": skipped,
            "stages_completed": completed,
            "stages_total": total,
            "current_stage": cur_stage,
            "elapsed_seconds": elapsed,
            "eta_seconds": None,
            "eta_display": (
                "Cancelled by operator" if job_status == "CANCELLED"
                else "Stopped — awaiting operator recovery"
            ),
            "eta_basis": job_status.lower(),
            "eta_sample_count": 0,
        }

    # Gather real measured per-stage durations from completed episodes in JOBS
    by_stage: dict[str, list[float]] = {}
    sample_jobs = 0
    if JOBS.is_dir():
        for cand in sorted(JOBS.iterdir(), reverse=True)[:30]:
            if not cand.is_dir() or cand.name == folder.name:
                continue
            cst = _read_status(cand)
            if not isinstance(cst, dict) or cst.get("status") != "VERIFIED":
                continue
            sample_jobs += 1
            for st_item in (cst.get("stages") or []):
                if isinstance(st_item, dict) and st_item.get("state") == "PASSED":
                    s_val = st_item.get("seconds")
                    if isinstance(s_val, (int, float)) and s_val > 0:
                        by_stage.setdefault(str(st_item.get("key")), []).append(float(s_val))

    if sample_jobs == 0 or not by_stage:
        return {
            "stages_passed": passed,
            "stages_skipped": skipped,
            "stages_completed": completed,
            "stages_total": total,
            "current_stage": cur_stage,
            "elapsed_seconds": elapsed,
            "eta_seconds": None,
            "eta_display": "ETA unavailable (no completed local episodes yet — never fabricated)",
            "eta_basis": "insufficient_history",
            "eta_sample_count": 0,
        }

    rem_est = 0.0
    missing_stage_data = False
    for s in stages:
        st_state = s.get("state")
        if st_state in ("PASSED", "SKIPPED"):
            continue
        samples = by_stage.get(str(s.get("key")))
        if not samples:
            missing_stage_data = True
            continue
        med = float(statistics.median(samples))
        if st_state == "RUNNING":
            rem_est += max(1.0, med - cur_stage_elapsed)
        else:
            rem_est += med

    if missing_stage_data and rem_est <= 0.0:
        return {
            "stages_passed": passed,
            "stages_skipped": skipped,
            "stages_completed": completed,
            "stages_total": total,
            "current_stage": cur_stage,
            "elapsed_seconds": elapsed,
            "eta_seconds": None,
            "eta_display": "ETA unavailable for remaining stage(s)",
            "eta_basis": "partial_history",
            "eta_sample_count": sample_jobs,
        }

    eta_sec = round(max(1.0, rem_est), 1)
    mins = int(eta_sec // 60)
    secs = int(round(eta_sec % 60))
    disp = f"~{mins}m {secs}s remaining (empirical median from {sample_jobs} completed run{'s' if sample_jobs != 1 else ''})" if mins else f"~{secs}s remaining (empirical median from {sample_jobs} completed run{'s' if sample_jobs != 1 else ''})"
    return {
        "stages_passed": passed,
        "stages_skipped": skipped,
        "stages_completed": completed,
        "stages_total": total,
        "current_stage": cur_stage,
        "elapsed_seconds": elapsed,
        "eta_seconds": eta_sec,
        "eta_display": disp,
        "eta_basis": "empirical_median",
        "eta_sample_count": sample_jobs,
    }


def _build_workflow_chain(
    folder: Path,
    status_data: dict,
    approval_info: dict,
    *,
    research: dict | None,
    fact_check: dict | None,
    script: dict | None,
    creative: dict | None,
    technical_qa: dict | None,
    semantic_qa: dict | None,
) -> list[dict]:
    """Construct the 12-step End-to-End Human & Agent Workflow trail with states, actors & recovery."""
    stages = {str(s.get("key")): str(s.get("state") or "PENDING") for s in (status_data.get("stages") or []) if isinstance(s, dict)}
    job_status = str(status_data.get("status") or "UNKNOWN").upper()
    is_manual = str(status_data.get("script_source") or (script or {}).get("script_source") or "ai") == "manual"
    sem_status = str((semantic_qa or {}).get("status") or ("PASSED" if stages.get("qa_creative") == "PASSED" else "PENDING"))
    tech_status = str((technical_qa or {}).get("status") or stages.get("qa", "PENDING"))
    crea_status = str((creative or {}).get("status") or stages.get("qa_creative", "PENDING"))
    film_exists = (folder / "film.mp4").is_file()
    pub_approved = bool(approval_info.get("publication_approved"))
    crea_approved = bool(approval_info.get("creative_review_approved"))

    prod_states = [stages.get(k, "PENDING") for k in ("voice_plan", "takes", "episode", "render")]
    if "FAILED" in prod_states:
        prod_state = "FAILED"
    elif "RUNNING" in prod_states:
        prod_state = "RUNNING"
    elif all(s in ("PASSED", "SKIPPED") for s in prod_states):
        prod_state = "PASSED"
    else:
        prod_state = "PENDING"

    sem_combined = (
        "FAILED" if crea_status == "FAILED" or sem_status in ("FAILED", "BLOCKED")
        else ("PASSED" if crea_status == "PASSED" and sem_status in ("PASSED", "NEEDS_HUMAN_REVIEW") else stages.get("qa_creative", "PENDING"))
    )
    review_state = (
        "COMPLETED" if (crea_approved or pub_approved or approval_info.get("history_count", 0) > 0)
        else ("AWAITING_HUMAN" if job_status == "VERIFIED" else "BLOCKED")
    )
    app_state = approval_info.get("approval_status") or "PENDING_HUMAN_REVIEW"
    deliv_state = "READY_FOR_DELIVERY" if (pub_approved and film_exists) else ("PREVIEW_AVAILABLE" if film_exists else "LOCKED")

    return [
        {
            "step": 1,
            "key": "radar",
            "title": "Topic Radar Discovery",
            "responsible": "TrendScout + TopicRadarManager",
            "actor_type": "agent",
            "state": "PASSED" if stages.get("scout") == "PASSED" else stages.get("scout", "PENDING"),
            "available_actions": ["Refresh 6-pillar suggestions", "Save or reject candidate", "Inspect score breakdown"],
            "failure_conditions": "Live discovery providers unreachable or zero non-duplicate candidates.",
            "recovery_actions": "Retry refresh or use curated reserve fallback / manual topic entry.",
            "audit_artifact": "01_idea.json",
        },
        {
            "step": 2,
            "key": "topic_selection",
            "title": "Topic Selection & Production Brief",
            "responsible": "Human Operator + StudioManager",
            "actor_type": "human_and_agent",
            "state": stages.get("manager", "PENDING"),
            "available_actions": ["One-Click Produce", "Enqueue to 3-slot Daily Queue", "Select AI or Manual Script Mode"],
            "failure_conditions": "Empty/overlong topic, unapproved queue slot, or active render lock busy.",
            "recovery_actions": "Correct topic input or wait for active render slot to release.",
            "audit_artifact": "00_studio_brief.json",
        },
        {
            "step": 3,
            "key": "research",
            "title": "Scholarly Research & Claim Extraction",
            "responsible": "Researcher" if not is_manual else "Bypassed (Manual Script Mode)",
            "actor_type": "agent",
            "state": stages.get("research", "PENDING"),
            "available_actions": ["Inspect retrieved scholarly DOIs/sources", "Export NotebookLM source pack"],
            "failure_conditions": "OpenAlex/Crossref timeout or zero domain-relevant scholarly sources.",
            "recovery_actions": "Bounded 3-attempt targeted evidence recovery or resume from checkpoint.",
            "audit_artifact": "02_research.json",
        },
        {
            "step": 4,
            "key": "fact_check",
            "title": "Fact-Check & Evidence Gate",
            "responsible": "FactChecker" if not is_manual else "Bypassed (Manual Script Mode)",
            "actor_type": "agent",
            "state": stages.get("fact_check", "PENDING"),
            "available_actions": ["Inspect claim assessments & safe wording", "Run independent Gemini review"],
            "failure_conditions": "Contradicted/inaccurate claim (NEEDS_REVISION) or insufficient verified evidence.",
            "recovery_actions": "Refine topic scope or review source dossier; never bypasses factual rejection.",
            "audit_artifact": "03_fact_check.json",
        },
        {
            "step": 5,
            "key": "script",
            "title": "Narration Script & Pacing",
            "responsible": "Human Author (Verbatim Lock)" if is_manual else "Scriptwriter + StoryArchitect",
            "actor_type": "human" if is_manual else "agent",
            "state": stages.get("script", "PENDING"),
            "available_actions": ["Read full script & readability score", "Inspect post-script fact-check"],
            "failure_conditions": "Ungrounded script claim, Story QA epistemic violation, or >90.0s hard cap.",
            "recovery_actions": "Bounded pacing revision (AI mode) or user edit (Manual mode).",
            "audit_artifact": "04_script.json",
        },
        {
            "step": 6,
            "key": "creative_direction",
            "title": "Storyboard & 70:30 2D/3D Visual Direction",
            "responsible": "CreativeDirector",
            "actor_type": "agent",
            "state": stages.get("storyboard", "PENDING"),
            "available_actions": ["Inspect scene storyboard & cinematic shotlist", "Review 2D/3D mode ratio"],
            "failure_conditions": "Empty storyboard, narration drift, or invalid shot timing.",
            "recovery_actions": "Resume/retry from storyboard checkpoint.",
            "audit_artifact": "05_storyboard.json",
        },
        {
            "step": 7,
            "key": "production",
            "title": "Voice Synthesis & Hybrid 2D/3D Rendering",
            "responsible": "VoiceDirector + Pocket TTS + Water Renderer",
            "actor_type": "agent",
            "state": prod_state,
            "available_actions": ["Listen to per-scene WAV takes", "Inspect scene plates", "Replace scene plate PNG"],
            "failure_conditions": "Missing TTS CLI, DurationGate violation (>90s), low disk space, or FFmpeg error.",
            "recovery_actions": "Resume from checkpoint (reuses passed takes) or retry failed stage.",
            "audit_artifact": "episode.json / film.mp4",
        },
        {
            "step": 8,
            "key": "technical_qa",
            "title": "Technical Media & Audio Loudness QA",
            "responsible": "TechnicalQAValidator (Deterministic FFprobe/EBU R128)",
            "actor_type": "validator",
            "state": tech_status,
            "available_actions": ["Inspect 23-check technical_qa.json", "Verify -16 LUFS & <=-1.5 dBFS true peak"],
            "failure_conditions": "Codec/aspect mismatch, >90.00s duration, loudness/peak overshoot, or missing asset.",
            "recovery_actions": "Restore/replace missing asset or re-render from episode checkpoint.",
            "audit_artifact": "technical_qa.json",
        },
        {
            "step": 9,
            "key": "semantic_qa",
            "title": "Creative V2.1 & Semantic Visual QA",
            "responsible": "CreativeQAValidator + SemanticQAValidator",
            "actor_type": "validator",
            "state": sem_combined,
            "available_actions": ["Inspect 8 V2.1 dimensions", "Inspect semantic_qa.json & contact sheet"],
            "failure_conditions": "Text clipping, low contrast, static span, or cross-domain visual mismatch.",
            "recovery_actions": "Bounded storyboard repair or replace scene asset and re-verify.",
            "audit_artifact": "creative_qa.json / semantic_qa.json",
        },
        {
            "step": 10,
            "key": "human_review",
            "title": "Human Screening Room Review",
            "responsible": "Human Editorial Reviewer",
            "actor_type": "human",
            "state": review_state,
            "available_actions": ["Watch 9:16 MP4 master", "Audit contact sheet & scene audio", "Verify sources"],
            "failure_conditions": "Editorial, visual, or pronunciation defect spotted by human reviewer.",
            "recovery_actions": "Record REJECTED decision with actionable notes.",
            "audit_artifact": "review_pack/contact_sheet.png",
        },
        {
            "step": 11,
            "key": "approval",
            "title": "Cryptographic Human Gate Sign-Off",
            "responsible": "Human Reviewer (Agents Forbidden)",
            "actor_type": "human",
            "state": app_state,
            "available_actions": ["Approve/Reject creative_review", "Approve/Reject publication"],
            "failure_conditions": "Automated reviewer identity, failed QA gate, or post-approval SHA-256 modification.",
            "recovery_actions": "Re-review current master and record fresh human approval.",
            "audit_artifact": "approvals.json",
        },
        {
            "step": 12,
            "key": "delivery",
            "title": "Master Delivery & Controlled Distribution",
            "responsible": "Human Operator (auto_publish_allowed = False)",
            "actor_type": "human",
            "state": deliv_state,
            "available_actions": ["Download verified MP4", "Prepare Manual Fallback package", "Schedule/Dispatch"],
            "failure_conditions": "Missing human publication approval, expired OAuth token, or duplicate NOW dispatch.",
            "recovery_actions": "Complete human approval, refresh OAuth, or use zero-cost Manual Fallback.",
            "audit_artifact": "production_report.json",
        },
    ]


def _job_summary(folder: Path, status_data: dict) -> dict:
    """One row of the episode list: real state only, no invented progress."""
    stages = [s for s in (status_data.get("stages") or []) if isinstance(s, dict)]
    states = {str(s.get("key")): str(s.get("state")) for s in stages}
    passed = sum(1 for state in states.values() if state == "PASSED")
    failed = [key for key, state in states.items() if state == "FAILED"]
    report = _read_json(folder / "production_report.json") or {}
    sem_rep = _read_json(folder / "semantic_qa.json") or {}
    error = status_data.get("error") or {}
    job_status = status_data.get("status") or "UNKNOWN"
    outcome_class = status_data.get("outcome_class")
    if not outcome_class:
        if job_status == "VERIFIED":
            outcome_class = "VERIFIED"
        elif job_status == "RUNNING":
            outcome_class = "RUNNING"
        elif job_status == "CANCELLED":
            outcome_class = "CANCELLED"
        elif job_status == "FAILED" and error.get("stage") in ("qa", "qa_creative"):
            outcome_class = "QUALITY_REJECTED"
        else:
            outcome_class = job_status

    # Explicit NOT_RUN when pipeline halted before QA stages (never ambiguous PENDING/?)
    raw_tech_qa = states.get("qa", "PENDING")
    raw_crea_qa = states.get("qa_creative", "PENDING")
    raw_sem_qa = str(sem_rep.get("status") or ("NOT_RUN" if job_status in ("FAILED", "CANCELLED") and raw_crea_qa != "PASSED" else "PENDING"))
    if job_status in ("FAILED", "CANCELLED"):
        if raw_tech_qa == "PENDING":
            raw_tech_qa = "NOT_RUN"
        if raw_crea_qa == "PENDING":
            raw_crea_qa = "NOT_RUN"

    film_exists = (folder / "film.mp4").is_file()
    film_sha = str(report.get("film_sha256") or "") if film_exists else ""
    approval_info = _approval_state(folder, status_data)
    lifecycle_state, diagnostics = _derive_lifecycle_and_diagnostics(
        folder, status_data, states, error, approval_info
    )
    if job_status == "CANCELLED":
        lifecycle_state = "REJECTED"
    live_locked = _is_live_job_lock(folder)
    progress = _compute_empirical_progress(folder, status_data)

    summary = {
        "job_id": status_data.get("job_id") or folder.name,
        "topic": status_data.get("topic") or "",
        "pillar": report.get("pillar") or (status_data.get("pillar") or ""),
        "status": job_status,
        "lifecycle_state": lifecycle_state,
        "outcome_class": outcome_class,
        "script_source": report.get("script_source") or status_data.get("script_source") or ((status_data.get("mode") or {}).get("script_source")) or "ai",
        "editorial_review_status": report.get("editorial_review_status") or status_data.get("editorial_review_status") or "completed",
        "current_stage": status_data.get("current_stage"),
        "stopped_at_stage": error.get("stage") or (failed[0] if failed else None),
        "stages_passed": passed,
        "stages_total": len(STAGE_PLAN),
        "stages_failed": failed,
        "progress": progress,
        "technical_qa": raw_tech_qa,
        "creative_qa": raw_crea_qa,
        "semantic_qa": raw_sem_qa,
        "created_at": status_data.get("created_at"),
        "updated_at": status_data.get("updated_at"),
        "mode": status_data.get("mode") or {},
        "film_preview": film_exists,
        "film_sha256": film_sha,
        "duration_seconds": report.get("duration_seconds"),
        "delivery_status": report.get("delivery_status"),
        "error_type": error.get("type"),
        "error_stage": error.get("stage"),
        "error_message": error.get("message"),
        "diagnostics": diagnostics,
        "artifacts": sorted((status_data.get("artifacts") or {}).keys()),
        "resumable": job_status in ("FAILED", "CANCELLED") and not live_locked,
        "cancellable": job_status in ("FAILED", "QUEUED") or (job_status == "RUNNING" and not live_locked),
    }
    record = _production_record_summary(folder)
    summary["production_mode"] = record["production_mode"]
    summary["is_real_production"] = record["is_real_production"]
    summary.update({
        key: value for key, value in approval_info.items()
        if key in ("creative_qa_status", "creative_dimensions_passed",
                   "creative_dimensions_total", "creative_mandatory_failures",
                   "approval_status", "creative_review_approved",
                   "publication_approved", "approval_invalidated",
                   "invalidation_reasons", "history_count")
    })
    if raw_crea_qa == "NOT_RUN" and not summary.get("creative_qa_status"):
        summary["creative_qa_status"] = "NOT_RUN"
    return summary


# ---------------------------------------------------------------------------
# Water v1.0.0 fixture endpoints — preserved
# ---------------------------------------------------------------------------

@app.get('/')
def home():
    return send_file(Path(__file__).with_name('index.html'))


@app.post('/produce')
def produce():
    global status
    token = lock.try_admit()
    if token is None:
        return 'Render in progress', 409
    status = 'Rendering'

    def job():
        global status
        try:
            build(DELIVERY)
            status = 'Verified'
        except Exception as exc:
            app.logger.exception('Production failed')
            status = f'Failed: {exc}'
        finally:
            lock.release(token)

    try:
        threading.Thread(target=job, daemon=True).start()
    except BaseException:
        status = 'Ready'
        lock.release(token)
        raise
    return jsonify(status=status), 202


@app.get('/status')
def progress():
    return jsonify(status=status, preview=(DELIVERY / 'film.mp4').is_file())


@app.get('/film.mp4')
def film():
    return send_file(DELIVERY / 'film.mp4') if (DELIVERY / 'film.mp4').exists() else ('Not rendered', 404)


@app.get('/qa.json')
def qa():
    return send_file(DELIVERY / 'qa.json') if (DELIVERY / 'qa.json').exists() else ('Not rendered', 404)


# ---------------------------------------------------------------------------
# Dynamic episode production API
# ---------------------------------------------------------------------------

@app.get('/api/providers')
def providers():
    """Provider capability flags for the UI. Presence only — never secrets."""
    from core.llm import DeployClient, GeminiClient, LLMError, resolve_llm_selection
    settings = _load_settings()
    llm = settings.get("llm", {})
    deploy_cfg = llm.get("deploy", {}) if isinstance(llm.get("deploy"), dict) else {}
    gemini_cfg = llm.get("gemini", {}) if isinstance(llm.get("gemini"), dict) else {}
    try:
        selection = resolve_llm_selection(llm)
    except LLMError:
        selection = {
            "provider": llm.get("provider", "hybrid"),
            "primary": llm.get("primary", "gemini"),
            "active_provider": "invalid",
            "allow_fallback": bool(llm.get("allow_fallback", False)),
            "selected_via": "invalid",
        }
    from core.provider_manager import get_provider_manager
    mgr = get_provider_manager()
    dash = mgr.get_health_dashboard(probe_local=True)
    return jsonify({
        "provider": selection["provider"],
        "primary": selection["primary"],
        "active_provider": selection["active_provider"],
        "selected_via": selection["selected_via"],
        "allow_fallback": selection["allow_fallback"],
        "multi_provider_failover": True,
        "provider_order": list(dash.get("provider_order") or ["gemini", "groq", "openai", "ollama"]),
        "local_fallback_active": bool(dash.get("local_fallback_active")),
        "local_fallback_notification": dash.get("local_fallback_notification"),
        "active_provider_by_agent": dash.get("active_provider_by_agent") or {},
        "ollama_installed_models": (dash.get("ollama_health") or {}).get("installed_models") or [],
        "deploy_configured": bool(os.environ.get("DEPLOY_API_KEY", "").strip()),
        "deploy_model": (
            os.environ.get("DEPLOY_MODEL", "").strip()
            or deploy_cfg.get("model", DeployClient.DEFAULT_MODEL)
        ),
        "deploy_base_url": (
            os.environ.get("DEPLOY_BASE_URL", "").strip()
            or deploy_cfg.get("base_url", DeployClient.DEFAULT_BASE_URL)
        ),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "gemini_model": (
            os.environ.get("GEMINI_MODEL", "").strip()
            or gemini_cfg.get("model", GeminiClient.DEFAULT_MODEL)
        ),
        "gemini_lite_model": (
            os.environ.get("GEMINI_LITE_MODEL", "").strip()
            or gemini_cfg.get("lite_model", GeminiClient.DEFAULT_LITE_MODEL)
        ),
        "ollama_model": (
            os.environ.get("OLLAMA_MODEL", "").strip()
            or (llm.get("ollama", {}) or {}).get("model", "qwen2.5:3b")
        ),
        "pocket_tts_installed": bool(
            shutil.which("pocket-tts")
            or shutil.which("pocket-tts", path=str(Path(sys.executable).parent))
        ),
        "ffmpeg_installed": bool(shutil.which("ffmpeg")),
        "ffprobe_installed": bool(shutil.which("ffprobe")),
        "stage_plan": [{"key": key, "label": label} for key, label in STAGE_PLAN],
        "creative_standard": CREATIVE_STANDARD,
        "approval_gates": list(APPROVAL_GATES),
        "database_enabled": bool(_db() is not None),
        "content_pillars": _configured_pillars(),
    })


@app.get('/api/providers/health')
def api_providers_health():
    """Live Multi-Provider Health Center snapshot (secret-free)."""
    from core.provider_manager import get_provider_manager
    mgr = get_provider_manager()
    return jsonify(mgr.get_health_dashboard(probe_local=True))


@app.get('/api/episodes/<job_id>/checkpoints')
def api_episode_checkpoints(job_id: str):
    """Return persistent per-stage checkpoint & recovery states for a job."""
    from core.checkpoint_store import CheckpointStore
    db = _db()
    store = CheckpointStore(db_path=db.db_path if db is not None else None)
    return jsonify({
        "job_id": job_id,
        "checkpoints": store.list_job_checkpoints(job_id),
    })


@app.get('/api/pillars')
def pillars():
    """The configured content pillars, for the create-episode selector (E1)."""
    return jsonify({
        "pillars": _configured_pillars(),
        "legacy_pillars": list(LEGACY_PILLARS),
        "auto_classify": True,
        "note": ("Leave the pillar on 'auto-classify' to route the topic by its "
                 "own subject matter (core/director.py:_infer_pillar)."),
    })


@app.post('/api/classify')
def classify_topic():
    """Topic-aware pillar routing + the plate identity it implies (E1)."""
    data = request.get_json(silent=True) or {}
    topic = str(data.get("topic") or "").strip()
    if not topic:
        return jsonify(error="A non-empty topic is required."), 400
    from core.director import StudioDirector
    from production.water import episode as episode_contract
    pillar = StudioDirector._infer_pillar(topic)
    series, domain = episode_contract.resolve_identity(pillar, topic)
    return jsonify({
        "topic": topic,
        "pillar": pillar,
        "configured_pillars": _configured_pillars(),
        "series_label": series,
        "footer_domain": domain,
        "routed_by": "core.director.StudioDirector._infer_pillar",
    })


@app.get('/api/production-readiness')
def production_readiness():
    """Read-only pre-flight: what a REAL (non-demo) job needs, right now.

    Query parameters mirror the production request so an operator can check the
    exact configuration they intend to run:
      ?demo=0|1  &voice_backend=pocket_tts|file  &takes_dir=PATH
      &network=0|1  (default 1; set 0 to skip the live provider probes)
    No job is created and no secret value is returned.
    """
    demo = request.args.get("demo", "0").lower() in ("1", "true", "yes")
    voice_backend = request.args.get("voice_backend", "pocket_tts")
    takes_dir = request.args.get("takes_dir") or None
    network = request.args.get("network", "1").lower() not in ("0", "false", "no")
    report = check_readiness(
        _load_settings(), ROOT,
        demo=demo,
        voice_backend=voice_backend,
        takes_dir=takes_dir,
        check_network=network and not demo,
    )
    payload = report.to_dict()
    payload["endpoint"] = "/api/production-readiness"
    payload["enforced_by"] = "POST /api/episodes (409 before job creation)"
    return jsonify(payload), (200 if report.ready else 503)


@app.post('/api/episodes/estimate-script')
def estimate_manual_script():
    """Estimate word count and rendered video duration for Manual Script Mode before launch."""
    from core.duration_policy import estimate_narration_duration_seconds, resolve_duration_policy

    data = request.get_json(silent=True) or {}
    text = str(data.get("script_text") or data.get("manual_script") or "").strip()
    settings = _load_settings()
    policy = resolve_duration_policy(settings)
    speech_rate = float((settings.get("audio") or {}).get("speech_rate", 0.92))
    est = estimate_narration_duration_seconds(
        text,
        speech_rate=speech_rate,
        scene_count=6,
        hard_limit_seconds=policy["hard_limit_seconds"],
    )
    warning = None
    if not text:
        warning = "Manual script is empty. Paste or type your final narration script."
    elif est["exceeds_hard_limit"]:
        warning = (
            f"Estimated video duration ({est['estimated_video_seconds']:.1f}s) exceeds the hard "
            f"{policy['hard_limit_seconds']:.0f}s maximum. Please shorten or edit your script "
            "(TerraMind never modifies manual scripts automatically)."
        )
    elif est["estimated_video_seconds"] < policy["window_min_seconds"]:
        warning = (
            f"Estimated video duration ({est['estimated_video_seconds']:.1f}s) is shorter than the "
            f"recommended {policy['min_seconds']:.0f}-{policy['max_seconds']:.0f}s target "
            f"(delivery window {policy['window_min_seconds']:.0f}-{policy['window_max_seconds']:.0f}s)."
        )
    return jsonify(
        **est,
        target_min_seconds=policy["min_seconds"],
        target_max_seconds=policy["max_seconds"],
        window_min_seconds=policy["window_min_seconds"],
        window_max_seconds=policy["window_max_seconds"],
        max_video_duration_seconds=policy["hard_limit_seconds"],
        warning=warning,
    )


@app.post('/api/episodes')
def produce_episode():
    """Start one dynamic production job: topic -> verified 720x1280 MP4 (AI or Manual Script Mode)."""
    global active_job, status
    from core.duration_policy import estimate_narration_duration_seconds, resolve_duration_policy

    data = request.get_json(silent=True) or {}
    topic = str(data.get("topic") or "").strip()
    if not topic:
        return jsonify(error="A non-empty topic is required."), 400
    if len(topic) > 200:
        return jsonify(error="Topic must be 200 characters or fewer."), 400

    script_source = str(data.get("script_source") or "ai").strip().lower()
    if script_source not in ("ai", "manual"):
        return jsonify(error="script_source must be 'ai' or 'manual'."), 400
    manual_script = str(data.get("manual_script") or "").strip() if script_source == "manual" else None

    settings_now = _load_settings()
    if script_source == "manual":
        if not manual_script:
            return jsonify(
                error="Manual Script Mode requires a non-empty manual script.",
                error_type="MANUAL_SCRIPT_EMPTY",
            ), 400
        policy = resolve_duration_policy(settings_now)
        speech_rate = float((settings_now.get("audio") or {}).get("speech_rate", 0.92))
        est = estimate_narration_duration_seconds(
            manual_script,
            speech_rate=speech_rate,
            scene_count=6,
            hard_limit_seconds=policy["hard_limit_seconds"],
        )
        if est["exceeds_hard_limit"]:
            return jsonify(
                error=(
                    f"Manual script is estimated at {est['estimated_video_seconds']:.1f}s "
                    f"({est['word_count']} words), exceeding the mandatory "
                    f"{policy['hard_limit_seconds']:.0f}-second maximum video duration. "
                    "Please shorten or edit your script before starting production."
                ),
                error_type="MANUAL_SCRIPT_TOO_LONG",
                word_count=est["word_count"],
                estimated_duration_seconds=est["estimated_video_seconds"],
                max_video_duration_seconds=policy["hard_limit_seconds"],
            ), 400

    demo = bool(data.get("demo", False))
    voice_backend = str(data.get("voice_backend") or "pocket_tts")
    if voice_backend not in ("pocket_tts", "file"):
        return jsonify(error="voice_backend must be 'pocket_tts' or 'file'."), 400
    takes_dir = str(data.get("takes_dir") or "").strip() or None
    takes_err = _validate_takes_dir(takes_dir)
    if takes_err:
        return jsonify(error=takes_err), 400

    # Pillar: explicit selection or topic-aware auto-classification (E1).
    configured = _configured_pillars()
    allowed = set(configured) | set(LEGACY_PILLARS)
    pillar = str(data.get("pillar") or "").strip().lower() or None
    if pillar == "auto":
        pillar = None
    if pillar and allowed and pillar not in allowed:
        return jsonify(
            error=f"Unknown pillar '{pillar}'.",
            allowed_pillars=sorted(allowed),
        ), 400

    from core.director import StudioDirector
    resolved_pillar = pillar or StudioDirector._infer_pillar(topic)

    # ------------------------------------------------------------------
    # Production pre-flight. A live episode needs Deploy (no fallback),
    # reachable scholarly providers, pocket-tts and no fixture audio. When
    # any mandatory dependency is missing the request is refused HERE: no
    # job directory, no database row, no encoder lock, no partial render
    # that could later be mistaken for production output.
    # ------------------------------------------------------------------
    check_network = bool(data.get("check_dependencies", True))
    readiness = None
    if not demo:
        readiness = check_readiness(
            settings_now, ROOT,
            demo=False,
            voice_backend=voice_backend,
            takes_dir=takes_dir,
            check_network=check_network,
            script_source=script_source,
        )
    if readiness is not None and not readiness.ready:
        app.logger.warning(
            "Refused %s production before job creation: %s",
            readiness.mode, "; ".join(readiness.blockers))
        return jsonify(
            error=(f"{readiness.mode.capitalize()} refused: mandatory "
                   "dependencies are unavailable."),
            error_type="PRODUCTION_DEPENDENCIES_UNAVAILABLE",
            mode=readiness.mode,
            job_created=False,
            blockers=readiness.blockers,
            missing=readiness.missing_keys,
            requirements=[requirement.to_dict()
                          for requirement in readiness.requirements],
            configuration=readiness.configuration,
            auto_publish_allowed=False,
            next_step=("Satisfy every blocking requirement, then retry. "
                       "Nothing was created. A demo run stays available via "
                       "demo=true and is labelled demo everywhere."),
        ), 409

    token = lock.try_admit()
    if token is None:
        return jsonify(
            error="Another production job is running. Wait for it to finish.",
            status=status, active_job=active_job,
        ), 409

    # From here until the job thread starts, ANY failure (slug generation,
    # pipeline construction, database start_job, thread creation) must give
    # the admission slot back, otherwise one bad request wedges every later
    # one. The error itself is re-raised, never swallowed.
    try:
        from core.utils import slugify, utc_job_id
        job_id = f"{utc_job_id()}_{slugify(topic)}"
        try:
            pipeline = ScreeningRoomPipeline(
                ROOT, settings_now,
                demo=demo,
                voice_backend=voice_backend,
                takes_dir=takes_dir,
                jobs_root=JOBS,
                # the pre-flight snapshot travels with the job: provenance.json
                # records what the host looked like when production was allowed
                readiness=readiness.to_dict() if readiness else None,
                script_source=script_source,
                manual_script=manual_script,
            )
        except ValueError as exc:
            lock.release(token)
            return jsonify(error=str(exc)), 400

        active_job = job_id
        status = "Producing"
        _db_call("start_job", job_id, topic, resolved_pillar,
                 "demo" if demo else "live", str(JOBS / job_id), job_id)

        def job():
            global active_job, status
            try:
                result = pipeline.run(topic, pillar=resolved_pillar, job_id=job_id)
                status = "Verified"
                _db_call("complete_job", job_id, "APPROVED_FOR_HUMAN_REVIEW",
                         None, None, result.get("duration_seconds"))
                _db_call("update_job_creative_qa", job_id,
                         result.get("creative_qa_status") or "UNKNOWN",
                         result.get("creative_dimensions_passed"),
                         "PENDING_HUMAN_REVIEW")
                vua = _read_json(JOBS / job_id / "visual_uniqueness_audit.json")
                if isinstance(vua, dict):
                    _db_call("record_scene_composition_audit", job_id, vua)
            except ProductionError as exc:
                app.logger.warning("Production failed at %s: %s", exc.stage, exc)
                status = f"Failed at {exc.stage}: {exc}"
                _db_call("fail_job", job_id, str(exc))
                if exc.stage == "qa_creative":
                    _db_call("update_job_creative_qa", job_id, "FAILED",
                             (exc.report or {}).get("dimensions_passed"),
                             "BLOCKED_CREATIVE_QA_FAILED")
            except Exception as exc:
                app.logger.exception("Production failed")
                status = f"Failed: {exc}"
                _db_call("fail_job", job_id, f"{type(exc).__name__}: {exc}")
            finally:
                active_job = None
                lock.release(token)

        threading.Thread(target=job, daemon=True).start()
    except BaseException as exc:
        active_job = None
        status = f"Failed: {type(exc).__name__}: {exc}"
        lock.release(token)
        raise
    return jsonify(
        job_id=job_id, status="RUNNING", topic=topic,
        pillar=resolved_pillar,
        pillar_source="selected" if pillar else "auto-classified",
        script_source=script_source,
        editorial_review_status=(
            "skipped_manual_input" if script_source == "manual" else "pending"
        ),
        creative_standard=CREATIVE_STANDARD,
        approval_gates=list(APPROVAL_GATES),
    ), 202


@app.get('/api/episodes')
def list_episodes():
    """Every job on disk — survives refresh and restart (E4)."""
    jobs = []
    if JOBS.is_dir():
        for folder in sorted(JOBS.iterdir(), reverse=True):
            if not folder.is_dir():
                continue
            data = _read_status(folder)
            if not isinstance(data, dict):
                continue
            jobs.append(_job_summary(folder, data))
    limit = request.args.get("limit", default=50, type=int) or 50
    return jsonify(jobs=jobs[:max(1, min(limit, 200))], total=len(jobs))


@app.post('/api/episodes/<job_id>/resume')
def resume_episode(job_id):
    """Resume a failed or interrupted job from its last PASSED stage."""
    global status, active_job
    folder = _safe_job_dir(job_id)
    if folder is None or not (folder / "status.json").is_file():
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    if not isinstance(data, dict):
        return jsonify(error="Job status is corrupted."), 500
    if data.get("status") == "VERIFIED":
        return jsonify(error="Job is already VERIFIED.", job_id=job_id), 409
    if _is_live_job_lock(folder):
        return jsonify(error="Job is currently locked/running.", job_id=job_id), 409
    if (folder / "job.lock").exists():
        (folder / "job.lock").unlink(missing_ok=True)

    topic = str(data.get("topic") or "").strip()
    if not topic:
        return jsonify(error="Job has no topic recorded; cannot resume."), 400
    mode = data.get("mode") or {}
    demo = "demo" in str(mode.get("llm") or "").lower()
    voice_backend = str(mode.get("tts") or "pocket_tts")
    takes_dir = mode.get("takes_dir")

    token = lock.try_admit()
    if token is None:
        return jsonify(
            error="Another production job is running. Wait for it to finish.",
            status=status, active_job=active_job,
        ), 409

    try:
        pipeline = ScreeningRoomPipeline(
            ROOT, _load_settings(),
            demo=demo,
            voice_backend=voice_backend,
            takes_dir=takes_dir,
            jobs_root=JOBS,
        )
        active_job = job_id
        status = "Producing"

        def job():
            global status, active_job
            try:
                result = pipeline.run(topic, job_id=job_id, resume=True)
                status = "Verified"
                _db_call("complete_job", job_id, "APPROVED_FOR_HUMAN_REVIEW",
                         None, None, result.get("duration_seconds"))
                _db_call("update_job_creative_qa", job_id,
                         result.get("creative_qa_status") or "UNKNOWN",
                         result.get("creative_dimensions_passed"),
                         "PENDING_HUMAN_REVIEW")
                vua = _read_json(JOBS / job_id / "visual_uniqueness_audit.json")
                if isinstance(vua, dict):
                    _db_call("record_scene_composition_audit", job_id, vua)
            except ProductionError as exc:
                app.logger.warning("Resumed job failed at %s: %s", exc.stage, exc)
                status = f"Failed at {exc.stage}: {exc}"
                _db_call("fail_job", job_id, str(exc))
                if exc.stage == "qa_creative":
                    _db_call("update_job_creative_qa", job_id, "FAILED",
                             (exc.report or {}).get("dimensions_passed"),
                             "BLOCKED_CREATIVE_QA_FAILED")
            except Exception as exc:
                status = f"Failed: {exc}"
                _db_call("fail_job", job_id, f"{type(exc).__name__}: {exc}")
            finally:
                active_job = None
                lock.release(token)

        threading.Thread(target=job, daemon=True).start()
    except BaseException as exc:
        active_job = None
        status = f"Failed: {type(exc).__name__}: {exc}"
        lock.release(token)
        raise
    return jsonify(job_id=job_id, status="RUNNING", resumed=True, topic=topic), 202


@app.post('/api/episodes/<job_id>/retry')
def retry_episode(job_id):
    """Explicitly retry a FAILED or CANCELLED job, recording audit history and resetting failed stages."""
    from core.production_state import write_job_state_snapshot

    folder = _safe_job_dir(job_id)
    if folder is None or not (folder / "status.json").is_file():
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    if not isinstance(data, dict):
        return jsonify(error="Job status is corrupted."), 500
    if data.get("status") == "VERIFIED":
        return jsonify(error="Job is already VERIFIED; refusing to overwrite verified master.", job_id=job_id), 409
    if _is_live_job_lock(folder):
        return jsonify(error="Job is currently locked/running.", job_id=job_id), 409

    payload = request.get_json(silent=True) or {}
    reason = str(payload.get("reason") or "Operator triggered stage retry").strip()
    reset_stages = []
    for st in (data.get("stages") or []):
        if isinstance(st, dict) and st.get("state") == "FAILED":
            st["state"] = "PENDING"
            st["detail"] = ""
            st["started_at"] = None
            st["ended_at"] = None
            st["seconds"] = None
            reset_stages.append(st.get("key"))
    data.setdefault("recovery_history", []).append({
        "action": "RETRY",
        "reason": reason,
        "reset_stages": reset_stages,
        "recorded_at": _now(),
    })
    if data.get("status") == "CANCELLED":
        data["status"] = "FAILED"
    write_job_state_snapshot(folder, data)
    return resume_episode(job_id)


@app.post('/api/episodes/<job_id>/cancel')
def cancel_episode(job_id):
    """Cancel a FAILED, QUEUED, or stale-interrupted job with clear audit history (never deletes artifacts)."""
    from core.production_state import write_job_state_snapshot

    folder = _safe_job_dir(job_id)
    if folder is None or not (folder / "status.json").is_file():
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    if not isinstance(data, dict):
        return jsonify(error="Job status is corrupted."), 500
    if data.get("status") == "VERIFIED":
        return jsonify(error="Job is already VERIFIED and cannot be cancelled.", job_id=job_id), 409
    if _is_live_job_lock(folder):
        return jsonify(
            error="Job is actively executing in a worker thread; wait for the current stage boundary to finish.",
            job_id=job_id,
        ), 409

    if (folder / "job.lock").exists():
        (folder / "job.lock").unlink(missing_ok=True)

    payload = request.get_json(silent=True) or {}
    reason = str(payload.get("reason") or "Cancelled by operator in Screening Room").strip()
    prev_status = data.get("status")
    data["status"] = "CANCELLED"
    data["canonical_state"] = "CANCELLED"
    data["outcome_class"] = "CANCELLED"
    data["current_stage"] = None
    data.setdefault("recovery_history", []).append({
        "action": "CANCEL",
        "previous_status": prev_status,
        "reason": reason,
        "recorded_at": _now(),
    })
    data["updated_at"] = _now()
    write_job_state_snapshot(folder, data)
    _db_call("fail_job", job_id, f"CANCELLED: {reason}")
    return jsonify({
        "job_id": job_id,
        "status": "CANCELLED",
        "previous_status": prev_status,
        "reason": reason,
        "summary": _job_summary(folder, data),
    }), 200


@app.post('/api/episodes/<job_id>/assets/replace')
def replace_episode_asset(job_id):
    """Validate and atomically replace a scene plate/art PNG, updating asset_manifest.json & invalidating stale approvals."""
    import base64
    import io
    from PIL import Image
    from production.water import assets as asset_mgr
    from core.production_state import write_job_state_snapshot

    folder = _safe_job_dir(job_id)
    if folder is None or not (folder / "status.json").is_file():
        return jsonify(error="Unknown job."), 404
    if _is_live_job_lock(folder):
        return jsonify(error="Cannot replace assets while job is actively rendering."), 409

    payload = request.get_json(silent=True) or {}
    try:
        scene_num = int(payload.get("scene_number") or 0)
    except (TypeError, ValueError):
        scene_num = 0
    if scene_num < 1 or scene_num > 20:
        return jsonify(error="scene_number must be between 1 and 20."), 400

    role = str(payload.get("role") or "plate").strip().lower()
    if role not in ("plate", "art_panel"):
        return jsonify(error="role must be 'plate' or 'art_panel'."), 400
    expected_size = asset_mgr.EXPECTED_PLATE_SIZE if role == "plate" else asset_mgr.EXPECTED_ART_SIZE

    raw_b64 = str(payload.get("image_base64") or "").strip()
    if not raw_b64:
        return jsonify(error="image_base64 PNG payload is required."), 400
    if "," in raw_b64 and raw_b64.lower().startswith("data:image/"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        img_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        return jsonify(error="Invalid base64 image encoding."), 400
    if len(img_bytes) > 15 * 1024 * 1024:
        return jsonify(error="Image payload exceeds 15 MiB safety limit."), 400

    try:
        with Image.open(io.BytesIO(img_bytes)) as probe_im:
            probe_im.verify()
        with Image.open(io.BytesIO(img_bytes)) as loaded_im:
            rgb_im = loaded_im.convert("RGB")
            actual_size = rgb_im.size
    except Exception as exc:
        return jsonify(error=f"Corrupt or unreadable image file: {exc}"), 400

    if actual_size != expected_size:
        return jsonify(
            error=(
                f"Invalid {role} dimensions {actual_size[0]}x{actual_size[1]} "
                f"(expected {expected_size[0]}x{expected_size[1]})."
            ),
            expected_resolution=list(expected_size),
            actual_resolution=list(actual_size),
        ), 400

    suffix_lbl = "plate" if role == "plate" else "art"
    asset_id = f"scene_{scene_num:02d}_{suffix_lbl}"
    dest = folder / "assets" / f"{asset_id}.png"
    asset_mgr.save_image_atomic(rgb_im, dest)
    new_sha = asset_mgr._sha256_file(dest)

    manifest_path = folder / "assets" / "asset_manifest.json"
    st_data = _read_status(folder) or {}
    manifest = _read_json(manifest_path) if manifest_path.is_file() else None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("assets"), list):
        manifest = asset_mgr.register_scene_assets(
            folder,
            topic=str(st_data.get("topic") or job_id),
            renderer_version="operator_asset_replacement",
            scene_records=[{
                "asset_id": asset_id,
                "scene_id": f"scene_{scene_num:02d}",
                "scene_number": scene_num,
                "role": role,
                "abs_path": dest,
                "provenance": "human_operator_replacement",
            }],
        )
    else:
        updated_existing = False
        for item in manifest["assets"]:
            if isinstance(item, dict) and item.get("asset_id") == asset_id:
                item["size_bytes"] = dest.stat().st_size
                item["sha256"] = new_sha
                item["width"] = expected_size[0]
                item["height"] = expected_size[1]
                item["provenance"] = "human_operator_replacement"
                item["generated_at"] = _now()
                updated_existing = True
                break
        if not updated_existing:
            manifest["assets"].append({
                "asset_id": asset_id,
                "scene_id": f"scene_{scene_num:02d}",
                "scene_number": scene_num,
                "role": role,
                "path": str(dest.relative_to(folder)),
                "format": "PNG",
                "width": expected_size[0],
                "height": expected_size[1],
                "aspect_ratio": "9:16" if role == "plate" else "1:1",
                "size_bytes": dest.stat().st_size,
                "sha256": new_sha,
                "provenance": "human_operator_replacement",
                "generated_at": _now(),
            })
            manifest["asset_count"] = len(manifest["assets"])
        from core.approval_integrity import atomic_write_json
        atomic_write_json(manifest_path, manifest)

    val_check = asset_mgr.validate_asset_manifest(folder)
    existing_approvals = _read_approvals(folder)
    approval_invalidated = len(existing_approvals) > 0
    if approval_invalidated:
        st_data["approval_invalidated_reason"] = (
            f"Asset '{asset_id}' was replaced ({new_sha[:12]}…) after prior review; "
            "re-render or record fresh human approval before publication."
        )
    st_data.setdefault("recovery_history", []).append({
        "action": "ASSET_REPLACE",
        "asset_id": asset_id,
        "sha256": new_sha,
        "approval_invalidated": approval_invalidated,
        "recorded_at": _now(),
    })
    write_job_state_snapshot(folder, st_data)

    return jsonify({
        "job_id": job_id,
        "asset_id": asset_id,
        "path": str(dest.relative_to(folder)),
        "sha256": new_sha,
        "manifest_validation": val_check,
        "approval_invalidated": approval_invalidated,
        "approval": _approval_state(folder, st_data),
    }), 200


@app.post('/api/episodes/recover-restart')
def recover_episodes_after_restart():
    """Scan disk jobs, CheckpointStore, and Daily Queue to cleanly recover interrupted jobs after restart."""
    from core.checkpoint_store import CheckpointStore
    from core.production_orchestrator import ProductionOrchestrator
    from core.production_state import write_job_state_snapshot
    from production.water import assets as asset_mgr

    recovered_disk_jobs: list[dict] = []
    if JOBS.is_dir():
        for folder in sorted(JOBS.iterdir()):
            if not folder.is_dir() or not (folder / "status.json").is_file():
                continue
            if _is_live_job_lock(folder):
                continue
            had_stale_lock = (folder / "job.lock").is_file()
            if had_stale_lock:
                (folder / "job.lock").unlink(missing_ok=True)
            cleaned_tmp = asset_mgr.cleanup_temp_artifacts(folder)
            st = _read_status(folder)
            if isinstance(st, dict) and st.get("status") == "RUNNING":
                cur_stg = st.get("current_stage") or "unknown"
                for s in (st.get("stages") or []):
                    if isinstance(s, dict) and s.get("state") == "RUNNING":
                        s["state"] = "FAILED"
                        s["detail"] = "Interrupted by application restart; ready to resume from checkpoint."
                        s["ended_at"] = _now()
                st["status"] = "FAILED"
                st["canonical_state"] = "RECOVERING"
                st["current_stage"] = None
                st["error"] = {
                    "stage": cur_stg,
                    "type": "InterruptedByRestart",
                    "failure_category": "INTERRUPTED_BY_RESTART",
                    "message": "Process restarted while job was RUNNING; safe to resume from last passed stage.",
                    "actual_reason": "Application restart detected stale RUNNING state.",
                    "can_resume_from_last_valid_stage": True,
                    "failed_at": _now(),
                }
                st.setdefault("recovery_history", []).append({
                    "action": "RESTART_RECOVERY",
                    "interrupted_stage": cur_stg,
                    "stale_lock_removed": had_stale_lock,
                    "temp_files_cleaned": len(cleaned_tmp),
                    "recorded_at": _now(),
                })
                write_job_state_snapshot(folder, st)
                recovered_disk_jobs.append({
                    "job_id": folder.name,
                    "interrupted_stage": cur_stg,
                    "stale_lock_removed": had_stale_lock,
                    "temp_files_cleaned": len(cleaned_tmp),
                })
            elif had_stale_lock or cleaned_tmp:
                recovered_disk_jobs.append({
                    "job_id": folder.name,
                    "interrupted_stage": None,
                    "stale_lock_removed": had_stale_lock,
                    "temp_files_cleaned": len(cleaned_tmp),
                })

    db = _db()
    queue_rec = {"recovered_count": 0, "recovered_items": []}
    cp_recovered = 0
    if db is not None:
        queue_rec = ProductionOrchestrator(db, jobs_dir=JOBS).recover_after_restart()
        cp_recovered = CheckpointStore(db.db_path).recover_interrupted_running_stages()

    return jsonify({
        "recovered_disk_jobs": recovered_disk_jobs,
        "recovered_disk_count": len(recovered_disk_jobs),
        "recovered_queue": queue_rec,
        "recovered_checkpoints_count": cp_recovered,
        "checked_at": _now(),
    }), 200


@app.get('/api/episodes/<job_id>')
def episode_status(job_id):
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    if not isinstance(data, dict):
        if not (folder / "status.json").is_file():
            return jsonify(error="Job has no status record."), 404
        return jsonify(error="Job status is corrupted."), 500
    data["film_preview"] = (folder / "film.mp4").is_file()
    data["download_url"] = f"/api/episodes/{job_id}/download"
    data["creative_standard"] = CREATIVE_STANDARD
    data["approval"] = _approval_state(folder, data)
    data["progress"] = _compute_empirical_progress(folder, data)
    data["summary"] = _job_summary(folder, data)
    return jsonify(data)


@app.get('/api/episodes/<job_id>/review')
def episode_review(job_id):
    """Everything a human reviewer needs in one payload (E3).

    Script, storyboard, research evidence, fact-check verdict, voice takes,
    technical QA, creative QA (all eight dimensions with their measurements)
    and the approval history. No field is invented: anything missing on disk
    is reported as null so the UI never shows fabricated content.
    """
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    if not isinstance(data, dict):
        return jsonify(error="Job has no status record."), 404

    creative = _read_json(folder / "creative_qa.json") or None
    visual_uniqueness_audit = (
        ((creative or {}).get("visual_uniqueness_audit") if isinstance(creative, dict) and (creative.get("visual_uniqueness_audit") or {}).get("total_shots") else None)
        or _read_json(folder / "visual_uniqueness_audit.json")
        or None
    )
    technical_qa = _read_json(folder / "technical_qa.json") or None
    asset_manifest = _read_json(folder / "assets" / "asset_manifest.json") or None
    report = _read_json(folder / "production_report.json") or None
    qa = _read_json(folder / "qa.json") or None
    script = _read_json(folder / "04_script.json") or None
    storyboard = _read_json(folder / "05_storyboard.json") or None
    cinematic_storyboard = _read_json(folder / "cinematic_storyboard.json") or None
    research = _read_json(folder / "02_research.json") or None
    fact_check = _read_json(folder / "03_fact_check.json") or None
    idea = _read_json(folder / "01_idea.json") or None
    brief = _read_json(folder / "00_studio_brief.json") or None
    episode = _read_json(folder / "episode.json") or None
    evidence_recovery = _read_json(folder / "evidence_recovery.json") or None
    narration_qa = _read_json(folder / "narration_qa.json") or None
    gemini_review = _read_json(folder / "gemini_scientific_review.json") or None
    monetization_audit = _read_json(folder / "monetization_audit.json") or None
    rights_manifest = _read_json(folder / "rights_manifest.json") or None
    semantic_qa = _read_json(folder / "semantic_qa.json") or None
    story_qa = _read_json(folder / "story_qa.json") or None
    post_script_fc = _read_json(folder / "04b_post_script_fact_check.json") or None
    visual_mode_ratio = _read_json(folder / "visual_mode_ratio_report.json") or None
    audio_mix_report = _read_json(folder / "audio_mix_report.json") or None
    error_data = _read_json(folder / "error.json") or (data.get("error") if isinstance(data.get("error"), dict) else None)

    from core.duration_policy import HARD_DURATION_LIMIT_SECONDS, check_hard_duration_limit
    from core.evidence import classify_research_warnings, evaluate_evidence_gate

    evidence_gate = (
        evaluate_evidence_gate(research, fact_check)
        if (isinstance(research, dict) or isinstance(fact_check, dict))
        else None
    )
    research_warnings = (
        (research or {}).get("warning_details")
        if isinstance(research, dict) and isinstance(research.get("warning_details"), list)
        else (classify_research_warnings(research) if isinstance(research, dict) else [])
    )

    failure_diagnostics = None
    if str(data.get("status") or "").upper() == "FAILED":
        err = error_data if isinstance(error_data, dict) else {}
        stage = str(err.get("stage") or "unknown")
        msg = str(err.get("actual_reason") or err.get("message") or "Production stopped before completion.")
        fcat = str(err.get("failure_category") or (evidence_gate or {}).get("failure_category") or err.get("type") or "PRODUCTION_ERROR")
        is_res_fail = bool(
            err.get("is_research_failure")
            or stage in ("research", "fact_check")
            or fcat in ("SOURCE_RETRIEVAL_FAILURE", "UNSUPPORTED_CLAIM", "CONTRADICTORY_EVIDENCE", "FACT_CHECKER_REJECTION")
            or ("insufficient verified evidence" in msg.lower())
        )
        failure_diagnostics = {
            "failed_stage": stage,
            "error_type": err.get("type"),
            "failure_category": fcat,
            "actual_reason": msg,
            "is_research_failure": is_res_fail,
            "affected_claims": list(err.get("affected_claims") or (evidence_gate or {}).get("affected_claims") or []),
            "missing_evidence": list(err.get("missing_evidence") or (evidence_gate or {}).get("missing_evidence") or []),
            "recommended_recovery_action": (
                err.get("recommended_recovery_action")
                or (evidence_gate or {}).get("recommended_recovery_action")
                or "Resume from last valid stage after reviewing the failed artifact."
            ),
            "evidence_gate_status": err.get("evidence_gate_status") or (evidence_gate or {}).get("evidence_gate_status"),
            "publication_approval_status": err.get("publication_approval_status") or (evidence_gate or {}).get("publication_approval_status"),
            "can_resume_from_last_valid_stage": bool(_job_summary(folder, data).get("resumable")),
            "failed_at": err.get("failed_at"),
        }

    # Duration telemetry across Script -> Narration -> Storyboard -> Final MP4
    dur_telemetry = (report or {}).get("duration_telemetry") if isinstance(report, dict) else None
    if not isinstance(dur_telemetry, dict):
        final_dur = (report or {}).get("duration_seconds") if isinstance(report, dict) else None
        if final_dur is None and isinstance(qa, dict):
            final_dur = ((qa.get("probe") or {}).get("format") or {}).get("duration")
            try:
                final_dur = float(final_dur) if final_dur is not None else None
            except (TypeError, ValueError):
                final_dur = None
        sb_scenes = (storyboard or {}).get("scenes") if isinstance(storyboard, dict) else []
        planned_sb = round(sum(float(sc.get("duration_seconds") or 0.0) for sc in (sb_scenes or []) if isinstance(sc, dict)), 2) if sb_scenes else None
        hard_lim = float((report or {}).get("hard_duration_limit_seconds") or HARD_DURATION_LIMIT_SECONDS)
        hchk = check_hard_duration_limit(final_dur, hard_limit_seconds=hard_lim) if final_dur is not None else None
        dur_telemetry = {
            "estimated_script_seconds": (script or {}).get("estimated_duration_seconds") if isinstance(script, dict) else None,
            "actual_narration_seconds": (narration_qa or {}).get("total_narration_seconds") if isinstance(narration_qa, dict) else None,
            "planned_storyboard_seconds": planned_sb,
            "final_mp4_seconds": round(float(final_dur), 4) if final_dur is not None else None,
            "max_video_duration_seconds": hard_lim,
            "hard_limit_seconds": hard_lim,
            "within_90s_limit": bool(hchk["passed"]) if hchk else None,
            "overshoot_seconds": hchk["overshoot_seconds"] if hchk else None,
        }

    # Narration preview: one entry per scene, with the take file that was
    # actually measured. Missing takes are reported, never substituted.
    takes = []
    for index, path in enumerate((episode or {}).get("takes") or [], start=1):
        take_path = Path(str(path))
        if not take_path.is_absolute():
            take_path = folder / take_path
        scene = None
        scenes = (episode or {}).get("scenes") or []
        if index - 1 < len(scenes) and isinstance(scenes[index - 1], dict):
            scene = scenes[index - 1]
        takes.append({
            "scene_number": index,
            "path": str(path),
            "exists": take_path.is_file(),
            "size_bytes": take_path.stat().st_size if take_path.is_file() else None,
            "artifact_name": f"take{index}",
            "url": (f"/api/episodes/{job_id}/artifact/take{index}"
                    if f"take{index}" in ((data.get("artifacts") or {})) else None),
            "narration": (scene or {}).get("narration"),
            "title": (scene or {}).get("title"),
        })

    sources = []
    for source in ((research or {}).get("scholarly_sources") or []):
        if isinstance(source, dict):
            sources.append({
                "source_id": source.get("source_id"),
                "title": source.get("title"),
                "url": source.get("url") or source.get("source_url"),
                "year": source.get("year"),
                "type": source.get("type") or source.get("source_type"),
                "coverage": source.get("coverage"),
                "relevance_level": source.get("relevance_level"),
                "identity_verification_status":
                    source.get("identity_verification_status"),
            })
    claims = []
    for claim in ((research or {}).get("key_claims") or []):
        if isinstance(claim, dict):
            claims.append({
                "claim": claim.get("claim"),
                "evidence_status": claim.get("evidence_status"),
                "primary_source_id": claim.get("primary_source_id"),
                "source_name": claim.get("source_name"),
                "source_url": claim.get("source_url"),
                "verification_needed": claim.get("verification_needed"),
                "coverage": claim.get("coverage"),
            })

    dimensions = None
    if isinstance(creative, dict) and isinstance(creative.get("dimensions"), dict):
        dimensions = [
            {
                "dimension": name,
                "status": item.get("status"),
                "criteria": item.get("criteria"),
                "evidence": item.get("evidence") or [],
                "measurements": item.get("measurements") or {},
                "measured_from": item.get("measured_from") or [],
            }
            for name, item in creative["dimensions"].items()
            if isinstance(item, dict)
        ]

    return jsonify({
        "job_id": data.get("job_id") or job_id,
        "topic": data.get("topic"),
        "status": data.get("status"),
        "outcome_class": _job_summary(folder, data).get("outcome_class"),
        "resumable": _job_summary(folder, data).get("resumable"),
        "mode": data.get("mode") or {},
        "pillar": (report or {}).get("pillar"),
        "brief": brief,
        "idea": idea,
        "script": script,
        "storyboard": storyboard,
        "research": {
            "status": (research or {}).get("scholarly_search_status"),
            "source_status": (research or {}).get("source_status"),
            "research_question": (research or {}).get("research_question"),
            "relevant_source_count": (research or {}).get("relevant_source_count"),
            "retrieved_source_count": (research or {}).get("retrieved_source_count"),
            "queries_used": (research or {}).get("search_queries_used"),
            "retrieval_rounds": (research or {}).get("retrieval_rounds"),
            "topic_profile": (research or {}).get("topic_profile"),
            "source_verification_summary":
                (research or {}).get("source_verification_summary"),
            "evidence_map": (research or {}).get("evidence_map") or [],
            "uncertainty_notes": (research or {}).get("uncertainty_notes") or [],
            "warning_details": research_warnings,
            "dropped_candidates": (research or {}).get("dropped_candidates") or [],
            "sources": sources,
            "claims": claims,
        },
        "fact_check": {
            "verdict": (fact_check or {}).get("verdict"),
            "evidence_gate_status": (
                (fact_check or {}).get("evidence_gate_status")
                or (evidence_gate or {}).get("evidence_gate_status")
            ),
            "publication_approval_status": (
                (fact_check or {}).get("publication_approval_status")
                or (evidence_gate or {}).get("publication_approval_status")
            ),
            "canonical_claims": (
                (fact_check or {}).get("canonical_claims")
                or (evidence_gate or {}).get("canonical_claims")
                or []
            ),
            "claim_accounting": (fact_check or {}).get("claim_accounting"),
            "insufficient_evidence": (fact_check or {}).get("insufficient_evidence"),
            "source_review_required": (fact_check or {}).get("source_review_required"),
            "source_status_at_decision":
                (fact_check or {}).get("source_status_at_decision"),
            "retrieved_source_count": (fact_check or {}).get("retrieved_source_count"),
            "issues": (fact_check or {}).get("issues") or [],
            "claims_that_must_not_be_used":
                (fact_check or {}).get("claims_that_must_not_be_used") or [],
            "safe_wording": (fact_check or {}).get("safe_wording"),
            "raw": fact_check,
        },
        "evidence_recovery": evidence_recovery,
        "failure_diagnostics": failure_diagnostics,
        "duration_telemetry": dur_telemetry,
        "narration_qa": narration_qa,
        "gemini_scientific_review": gemini_review,
        "monetization_audit": monetization_audit,
        "rights_manifest": rights_manifest,
        "semantic_qa": semantic_qa,
        "story_qa": story_qa,
        "post_script_fact_check": post_script_fc,
        "visual_mode_ratio": visual_mode_ratio,
        "audio_mix_report": audio_mix_report,
        "progress": _compute_empirical_progress(folder, data),
        "workflow_chain": _build_workflow_chain(
            folder,
            data,
            _approval_state(folder, data),
            research=research,
            fact_check=fact_check,
            script=script,
            creative=creative,
            technical_qa=technical_qa,
            semantic_qa=semantic_qa,
        ),
        "recovery_history": data.get("recovery_history") or [],
        "readability_report": (script or {}).get("readability_report") if isinstance(script, dict) else None,
        "provenance": {
            "mode": data.get("mode") or {},
            "demo_agents": "demo" in str((data.get("mode") or {}).get("llm", "")),
            "voice_source": (data.get("mode") or {}).get("tts"),
            "takes_dir": (data.get("mode") or {}).get("takes_dir"),
            "live_research_performed": (
                "demo" not in str((data.get("mode") or {}).get("llm", ""))
                and str((research or {}).get("scholarly_search_status") or "")
                not in ("", "NOT_RUN_DEMO", "NOT_RUN", "FAILED",
                        "NO_RELEVANT_SOURCES")
            ),
            "limitations": _provenance_limitations(data, research, fact_check),
            "record": _production_record_summary(folder),
        },
        "production_record": _production_record_summary(folder),
        "episode": {
            "series_label": (episode or {}).get("series_label"),
            "footer_label": (episode or {}).get("footer_label"),
            "source_provenance": (episode or {}).get("source"),
            "scenes": (episode or {}).get("scenes") or [],
        },
        "narration_takes": takes,
        "technical_qa": {
            "status": (technical_qa or {}).get("status") or (report or {}).get("technical_qa_status"),
            "checks_passed": (technical_qa or {}).get("checks_passed"),
            "checks_total": (technical_qa or {}).get("checks_total"),
            "failed_checks": (technical_qa or {}).get("failed_checks") or [],
            "audio_engineering": (technical_qa or {}).get("audio_engineering") or (report or {}).get("audio_engineering"),
            "video_integrity": (technical_qa or {}).get("video_integrity") or (report or {}).get("video_integrity"),
            "duration_seconds": (report or {}).get("duration_seconds"),
            "delivery_window_seconds": (report or {}).get("delivery_window_seconds"),
            "resolution": (report or {}).get("resolution"),
            "fps": (report or {}).get("fps"),
            "video_codec": (report or {}).get("video_codec"),
            "audio_codec": (report or {}).get("audio_codec"),
            "audio_sync_delta_seconds": (report or {}).get("audio_sync_delta_seconds"),
            "audio_audit": (report or {}).get("audio_audit"),
            "frame_count": (report or {}).get("frame_count"),
            "film_sha256": (report or {}).get("film_sha256"),
            "scene_timing": (qa or {}).get("scenes"),
            "motifs": (qa or {}).get("motifs"),
            "compositions": (qa or {}).get("compositions"),
            "palette": (qa or {}).get("palette"),
            "presentation_mode": (qa or {}).get("presentation_mode"),
            "renderer": (qa or {}).get("renderer"),
            "render_cache": (qa or {}).get("render_cache"),
            "render_performance": (qa or {}).get("render_performance"),
            "cinematic_storyboard_summary": (qa or {}).get("cinematic_storyboard"),
        },
        "cinematic_storyboard": cinematic_storyboard,
        "visual_uniqueness_audit": visual_uniqueness_audit,
        "asset_manifest": asset_manifest,
        "scene_generation_state": _read_json(folder / "scene_generation_state.json"),
        "atlas_visual_plan": (episode or {}).get("atlas_visual_plan"),
        "review_pack": _read_json(folder / "review_pack" / "review_manifest.json"),
        "creative_qa": {
            "standard": (creative or {}).get("standard") or CREATIVE_STANDARD,
            "status": (creative or {}).get("status"),
            "dimensions_passed": (creative or {}).get("dimensions_passed"),
            "dimensions_total": (creative or {}).get("dimensions_total"),
            "mandatory_failures": (creative or {}).get("mandatory_failures") or [],
            "llm_used": (creative or {}).get("llm_used"),
            "frames_sampled": (creative or {}).get("frames_sampled"),
            "limitations": (creative or {}).get("limitations") or [],
            "thresholds": (creative or {}).get("thresholds") or {},
            "storytelling_audit": (creative or {}).get("storytelling_audit") or {},
            "creative_qa_3": (creative or {}).get("creative_qa_3") or None,
            "creative_qa_4": (creative or {}).get("creative_qa_4") or None,
            "human_review_checklist": (creative or {}).get("human_review_checklist") or [],
            "dimensions": dimensions,
            "generated_at": (creative or {}).get("generated_at"),
        },
        "production_report": report,
        "script_source": (
            (script or {}).get("script_source")
            or (report or {}).get("script_source")
            or data.get("script_source")
            or "ai"
        ),
        "editorial_review_status": (
            (script or {}).get("editorial_review_status")
            or (report or {}).get("editorial_review_status")
            or data.get("editorial_review_status")
            or "completed"
        ),
        "approval": _approval_state(folder, data),
        "approvals": _read_approvals(folder),
        "film_url": f"/api/episodes/{job_id}/film.mp4",
        "download_url": f"/api/episodes/{job_id}/download",
        "artifacts": data.get("artifacts") or {},
    })


@app.get('/api/episodes/<job_id>/creative-qa')
def episode_creative_qa(job_id):
    """The TerraMind V2.1 report: eight dimensions with their measurements."""
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    creative = _read_json(folder / "creative_qa.json")
    if creative is None:
        return jsonify(
            error="Creative QA has not run for this job.",
            hint=("creative_qa.json is written by the qa_creative stage after "
                  "the master is encoded; older jobs can be validated with "
                  "'python -m production.water.creative_qa <job_dir>'."),
        ), 404
    return jsonify(creative)


@app.get('/api/episodes/<job_id>/approvals')
def episode_approvals(job_id):
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    return jsonify({
        "job_id": job_id,
        "gates": list(APPROVAL_GATES),
        "state": _approval_state(folder, data),
        "approvals": _read_approvals(folder),
    })


@app.post('/api/episodes/<job_id>/approvals')
def record_approval(job_id):
    """Record one human decision at a required gate (E3).

    Gates are evidence-checked, never rubber-stamped:
      * creative_review APPROVED requires a creative_qa.json whose status is
        PASSED (all eight mandatory V2.1 dimensions).
      * publication APPROVED additionally requires a VERIFIED job and an
        approved creative review. Publishing itself is out of scope: this row
        records the decision and nothing is ever uploaded.
    REJECTED is always allowed (with notes) — stopping an episode needs no
    evidence, shipping one does.
    """
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    data = _read_status(folder)
    if not isinstance(data, dict):
        return jsonify(error="Job has no status record."), 404

    payload = request.get_json(silent=True) or {}
    gate = str(payload.get("gate") or "").strip().lower()
    decision = str(payload.get("decision") or "").strip().upper()
    reviewer = str(payload.get("reviewer") or "").strip()
    notes = str(payload.get("notes") or "").strip()

    from core.approval_integrity import (
        build_approval_entry,
        get_latest_gate_decisions,
        is_valid_human_reviewer,
    )

    if gate not in APPROVAL_GATES:
        return jsonify(error=f"Unknown gate '{gate}'.",
                       gates=list(APPROVAL_GATES)), 400
    if decision not in ("APPROVED", "REJECTED"):
        return jsonify(error="decision must be APPROVED or REJECTED."), 400
    if not is_valid_human_reviewer(reviewer):
        return jsonify(error="A valid human reviewer name is required for an audit trail (automated/placeholder identities are rejected)."), 400
    if decision == "REJECTED" and not notes:
        return jsonify(error="Rejecting requires notes so the failure is actionable."), 400

    creative = _read_json(folder / "creative_qa.json") or {}
    creative_status = str(creative.get("status") or "NOT_RUN")
    job_status = str(data.get("status") or "UNKNOWN")
    approvals = _read_approvals(folder)
    cur_approval_state = _approval_state(folder, data)
    # Defect B fix: strict latest-decision-wins policy + post-approval invalidation check
    latest_gates = get_latest_gate_decisions(approvals)
    creative_approved = bool(cur_approval_state.get("creative_review_approved"))

    blockers = []
    if decision == "APPROVED":
        if gate == "creative_review" and creative_status != "PASSED":
            blockers.append(
                f"Creative QA status is {creative_status}, not PASSED "
                f"(failed dimensions: "
                f"{', '.join(creative.get('mandatory_failures') or []) or 'none recorded'})."
            )
        if gate == "publication":
            if cur_approval_state.get("approval_invalidated"):
                blockers.append(
                    "Previous approval was invalidated because episode artifacts changed after sign-off; "
                    "re-approve creative_review on the current master first."
                )
            if job_status != "VERIFIED":
                blockers.append(f"Job status is {job_status}, not VERIFIED.")
            if creative_status != "PASSED":
                blockers.append(f"Creative QA status is {creative_status}, not PASSED.")
            if not creative_approved:
                if latest_gates.get("creative_review", {}).get("decision") == "REJECTED":
                    blockers.append("The latest creative_review decision is REJECTED.")
                else:
                    blockers.append("The creative_review gate has not been approved yet.")
            tech_rep = _read_json(folder / "technical_qa.json")
            if isinstance(tech_rep, dict) and str(tech_rep.get("status") or "").upper() != "PASSED":
                blockers.append(f"Technical Media QA status is {tech_rep.get('status') or 'UNKNOWN'}, not PASSED.")
            sem_rep = _read_json(folder / "semantic_qa.json")
            if isinstance(sem_rep, dict) and (
                str(sem_rep.get("status") or "").upper() in {"FAILED", "BLOCKED", "ERROR"}
                or int(sem_rep.get("blocking_defect_count") or 0) > 0
            ):
                blockers.append("Semantic QA has unresolved blocking defects.")
            fc_rep = _read_json(folder / "03_fact_check.json")
            if isinstance(fc_rep, dict):
                fc_v = str(fc_rep.get("verdict") or "").upper()
                fc_g = str(fc_rep.get("evidence_gate_status") or "").upper()
                if (
                    fc_v in {"FAILED", "NEEDS_REVISION", "FACT_CHECK_FAILED", "CONTRADICTED_BLOCKED", "INSUFFICIENT_EVIDENCE"}
                    or fc_g in {"INSUFFICIENT_EVIDENCE", "CONTRADICTED_BLOCKED", "BLOCKED_EVIDENCE", "CLAIM_EXTRACTION_FAILED"}
                    or fc_rep.get("evidence_gate_passed") is False
                ):
                    blockers.append(f"Fact-check/evidence gate blocked ({fc_v or fc_g}).")
    if blockers:
        return jsonify(
            error="Approval refused: the quality gate is not satisfied.",
            gate=gate, decision=decision, blockers=blockers,
            creative_qa_status=creative_status, job_status=job_status,
            auto_publish_allowed=False,
        ), 409

    rep_json = _read_json(folder / "production_report.json") or {}
    entry = build_approval_entry(
        job_id=job_id,
        gate=gate,
        decision=decision,
        reviewer=reviewer,
        notes=notes or None,
        job_dir=folder,
        job_status=job_status,
        creative_report=creative,
        reported_film_sha256=rep_json.get("film_sha256"),
    )
    approvals.append(entry)                 # append-only: history is preserved
    _write_approvals(folder, approvals)
    if gate == "creative_review" and decision == "APPROVED" and data.get("approval_invalidated_reason"):
        from core.production_state import write_job_state_snapshot
        data.pop("approval_invalidated_reason", None)
        write_job_state_snapshot(folder, data)
    _db_call("record_approval", job_id, gate, decision, reviewer, notes or None,
             {"approval_id": entry["approval_id"],
              "creative_qa_status": creative_status,
              "dimensions_passed": creative.get("dimensions_passed"),
              "job_status": job_status,
              "mandatory_failures": creative.get("mandatory_failures") or [],
              "film_sha256": entry.get("film_sha256"),
              "actual_film_sha256": entry.get("actual_film_sha256"),
              "production_report_sha256": entry.get("production_report_sha256"),
              "expires_at": entry.get("expires_at")})

    state = _approval_state(folder, data)
    return jsonify({
        "recorded": entry,
        "state": state,
        "approvals": approvals,
        "auto_publish_allowed": False,
        "note": ("Publication approval records a human decision only; this tool "
                 "never uploads or publishes anything."),
    }), 201


@app.get('/api/episodes/<job_id>/film.mp4')
def episode_film(job_id):
    folder = _safe_job_dir(job_id)
    movie = folder / "film.mp4" if folder else None
    if movie is None or not movie.is_file():
        return jsonify(error="Not rendered."), 404
    # conditional=True enables HTTP range requests so the browser player
    # can seek inside the master.
    return send_file(movie, mimetype="video/mp4", conditional=True)


@app.get('/api/episodes/<job_id>/download')
def episode_download(job_id):
    """Deliverable endpoint: the reviewed master as a download (E4)."""
    folder = _safe_job_dir(job_id)
    movie = folder / "film.mp4" if folder else None
    if movie is None or not movie.is_file():
        return jsonify(error="Not rendered."), 404
    return send_file(movie, mimetype="video/mp4", as_attachment=True,
                     download_name=f"{job_id}.mp4", conditional=True)


@app.get('/api/episodes/<job_id>/assets/<filename>')
def episode_asset_file(job_id, filename):
    """Serve a verified visual asset PNG or asset_manifest.json from folder/assets/."""
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    if not _ASSET_FILENAME.match(filename or ""):
        return jsonify(error="Invalid asset filename."), 400
    assets_root = (folder / "assets").resolve()
    target = (assets_root / filename).resolve()
    if not str(target).startswith(str(assets_root) + os.sep):
        return jsonify(error="Rejected asset path."), 400
    if not target.is_file():
        return jsonify(error="Asset not found."), 404
    mime = "image/png" if target.suffix.lower() == ".png" else "application/json"
    return send_file(target, mimetype=mime, conditional=True)


@app.get('/api/episodes/<job_id>/review-pack/<filename>')
def episode_review_pack_file(job_id, filename):
    """Serve contact sheet, keyframes, short scene previews, or review_manifest.json from review_pack/."""
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    if not filename or "/" in filename or "\\" in filename or ".." in filename or not re.match(r"^[A-Za-z0-9._-]+$", filename):
        return jsonify(error="Invalid review-pack filename."), 400
    rp_root = (folder / "review_pack").resolve()
    target = (rp_root / filename).resolve()
    if not str(target).startswith(str(rp_root) + os.sep) or not target.is_file():
        return jsonify(error="Review-pack asset not found."), 404
    ext = target.suffix.lower()
    mime = "image/png" if ext == ".png" else ("video/mp4" if ext == ".mp4" else "application/json")
    return send_file(target, mimetype=mime, conditional=True)


@app.get('/api/episodes/<job_id>/artifact/<name>')
def episode_artifact(job_id, name):
    """Serve a whitelisted artifact recorded in the job's own status.json."""
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    status_path = folder / "status.json"
    if not status_path.is_file():
        return jsonify(error="Job has no status record."), 404
    try:
        data = json.loads(status_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return jsonify(error="Job status is corrupted."), 500
    artifacts = data.get("artifacts") or {}
    rel = artifacts.get(name)
    if not rel:
        fallback_files = {
            "semantic_qa_json": "semantic_qa.json",
            "provenance": PROVENANCE_FILENAME,
            "story_qa": "story_qa.json",
            "04b_post_script_fact_check": "04b_post_script_fact_check.json",
            "visual_mode_ratio_report": "visual_mode_ratio_report.json",
            "audio_mix_report": "audio_mix_report.json",
        }
        cand_rel = fallback_files.get(name)
        if cand_rel and (folder / cand_rel).is_file():
            rel = cand_rel
    if not rel:
        return jsonify(error=f"Unknown artifact '{name}'.",
                       available=sorted(artifacts)), 404
    path = (folder / str(rel)).resolve()
    if not str(path).startswith(str(folder.resolve()) + os.sep):
        return jsonify(error="Rejected artifact path."), 400
    if not path.is_file():
        return jsonify(error="Artifact file is missing on disk."), 404
    return send_file(path, conditional=True)


# ---------------------------------------------------------------------------
# Water 4.0 Evolution APIs — Topic Radar, Production Library, Multi-Platform
# Publishing Manager (/api/distribution/*), and Honest Performance Analytics.
# NOTE: Legacy probe routes (/api/publish, /api/youtube, /api/episodes/<id>/publish,
#       /api/episodes/<id>/upload) deliberately remain 404; ALL distribution actions
#       enforce mandatory human publication gate approval (auto_publish_allowed=False).
# ---------------------------------------------------------------------------

PUB_MANAGER = None
PUB_SCHEDULER = None


def _get_evolution_managers():
    """Return `(db, radar_mgr, pub_mgr, analytics_mgr)` bound to current DB & JOBS dir."""
    global PUB_MANAGER
    db = _db()
    if db is None:
        return None, None, None, None
    from production.water.topic_radar import TopicRadarManager
    from publishing.analytics import AnalyticsManager
    from publishing.manager import PublishingManager

    radar_mgr = TopicRadarManager(db, jobs_dir=JOBS)
    if PUB_MANAGER is None or PUB_MANAGER.db is not db or PUB_MANAGER.jobs_dir != JOBS:
        PUB_MANAGER = PublishingManager(db, JOBS)
    analytics_mgr = AnalyticsManager(PUB_MANAGER)
    return db, radar_mgr, PUB_MANAGER, analytics_mgr


def _sync_disk_approvals_to_db(db, job_id: str) -> None:
    """Ensure disk approvals.json decisions are mirrored into SQLite before gate checks."""
    folder = _safe_job_dir(job_id)
    if folder is None or db is None:
        return
    disk_approvals = _read_approvals(folder)
    if not disk_approvals:
        return
    db_approvals = db.get_approvals(job_id)
    if len(db_approvals) >= len(disk_approvals):
        return
    # Ensure job row exists so foreign key constraint on `approvals` succeeds
    with db.transaction() as conn:
        row = conn.execute("SELECT job_id FROM production_jobs WHERE job_id = ?;", (job_id,)).fetchone()
    if not row:
        st = _read_status(folder) or {}
        rep = _read_json(folder / "production_report.json") or {}
        db.start_job(
            job_id=job_id,
            topic=str(st.get("topic") or job_id),
            pillar=str(rep.get("pillar") or st.get("pillar") or "science"),
            run_mode="demo" if "demo" in str((st.get("mode") or {}).get("llm", "")) else "live",
            job_directory=str(folder),
            episode_id=job_id,
        )
    for entry in disk_approvals[len(db_approvals):]:
        try:
            db.record_approval(
                job_id,
                str(entry.get("gate") or ""),
                str(entry.get("decision") or ""),
                str(entry.get("reviewer") or "operator"),
                entry.get("notes"),
                {
                    "approval_id": entry.get("approval_id"),
                    "creative_qa_status": entry.get("creative_qa_status"),
                    "dimensions_passed": entry.get("dimensions_passed"),
                    "job_status": entry.get("job_status"),
                    "film_sha256": entry.get("film_sha256"),
                    "actual_film_sha256": entry.get("actual_film_sha256"),
                    "production_report_sha256": entry.get("production_report_sha256"),
                    "expires_at": entry.get("expires_at"),
                },
            )
        except Exception:
            continue


def _build_library_rows() -> list[dict]:
    """Assemble Production Library rows combining disk job artifacts, uniqueness audit & publication statuses."""
    db, _radar, _pub, _am = _get_evolution_managers()
    pub_by_job: dict[str, dict[str, dict]] = {}
    if db is not None:
        for pj in db.list_publication_jobs(limit=500):
            jid = pj["job_id"]
            plat = pj["platform"]
            pub_by_job.setdefault(jid, {})
            if plat not in pub_by_job[jid]:
                pub_by_job[jid][plat] = pj

    rows = []
    if JOBS.is_dir():
        for folder in sorted(JOBS.iterdir(), reverse=True):
            if not folder.is_dir():
                continue
            st = _read_status(folder)
            if not isinstance(st, dict):
                continue
            summary = _job_summary(folder, st)
            jid = summary["job_id"]
            qa = _read_json(folder / "qa.json") or {}
            cqa = _read_json(folder / "creative_qa.json") or {}
            vua = _read_json(folder / "visual_uniqueness_audit.json") or (cqa.get("visual_uniqueness_audit") or {})
            csb = _read_json(folder / "cinematic_storyboard.json") or {}
            vmr = _read_json(folder / "visual_mode_ratio_report.json") or {}
            sqa = _read_json(folder / "story_qa.json") or {}
            pfc = _read_json(folder / "04b_post_script_fact_check.json") or {}
            pubs = pub_by_job.get(jid) or {}
            pub_statuses = {p: info["status"] for p, info in pubs.items()}
            published_platforms = [p for p, s in pub_statuses.items() if s == "PUBLISHED"]
            scheduled_platforms = [p for p, s in pub_statuses.items() if s == "SCHEDULED"]
            failed_platforms = [p for p, s in pub_statuses.items() if s == "FAILED"]
            if published_platforms:
                overall_pub_status = "PUBLISHED"
            elif scheduled_platforms:
                overall_pub_status = "SCHEDULED"
            elif failed_platforms:
                overall_pub_status = "FAILED"
            elif any(s == "REQUIRES_MANUAL_ACTION" for s in pub_statuses.values()):
                overall_pub_status = "REQUIRES_MANUAL_ACTION"
            elif summary.get("publication_approved"):
                overall_pub_status = "READY_TO_PUBLISH"
            else:
                overall_pub_status = "NOT_PUBLISHED"

            rows.append({
                **summary,
                "renderer": qa.get("renderer") or "legacy",
                "total_shots": csb.get("total_shots") or (qa.get("cinematic_storyboard") or {}).get("total_shots"),
                "within_episode_composition_uniqueness": (
                    vua.get("within_episode_composition_uniqueness")
                    if isinstance(vua, dict) else None
                ),
                "scene_repetition_count": (
                    vua.get("scene_repetition_count")
                    if isinstance(vua, dict) else None
                ),
                "uniqueness_audit_status": vua.get("audit_status") if isinstance(vua, dict) else None,
                "visual_mode_ratio": vmr if vmr else None,
                "story_qa_status": sqa.get("status") if sqa else None,
                "post_script_fact_check_status": pfc.get("status") if pfc else None,
                "publication_status": overall_pub_status,
                "platform_statuses": pub_statuses,
                "published_platforms": published_platforms,
                "scheduled_platforms": scheduled_platforms,
                "film_url": f"/api/episodes/{jid}/film.mp4" if summary["film_preview"] else None,
                "download_url": f"/api/episodes/{jid}/download" if summary["film_preview"] else None,
            })
    return rows


@app.get('/api/evolution/dashboard')
def evolution_dashboard():
    """Unified studio overview powering the Water 4.0 Evolution Dashboard tab."""
    from production.water import ai_illustration
    db, radar, pub, am = _get_evolution_managers()
    episodes = _build_library_rows()
    verified_cnt = sum(1 for e in episodes if e.get("status") == "VERIFIED")
    approved_cnt = sum(1 for e in episodes if e.get("publication_approved"))
    unique_100 = sum(
        1 for e in episodes
        if e.get("within_episode_composition_uniqueness") is not None
        and float(e["within_episode_composition_uniqueness"]) >= 1.0
    )

    radar_summary = {"total_active": 0, "saved": 0, "top_suggestions": []}
    platforms = []
    scheduled_jobs = []
    recent_pubs = []
    analytics = {}
    if db is not None and radar is not None and pub is not None and am is not None:
        active_sugs = radar.ensure_initial_suggestions(probe_live_sources=False)
        radar_summary = {
            "total_active": len(active_sugs),
            "saved": sum(1 for s in active_sugs if s["status"] == "SAVED"),
            "top_suggestions": active_sugs[:6],
        }
        platforms = pub.list_platforms_overview()
        all_pubs = db.list_publication_jobs(limit=100)
        scheduled_jobs = [p for p in all_pubs if p["status"] == "SCHEDULED"]
        recent_pubs = all_pubs[:12]
        analytics = am.get_studio_summary()

    return jsonify({
        "studio_version": "Water 4.0 Evolution",
        "auto_publish_allowed": False,
        "local_timezone": str(datetime.now().astimezone().tzinfo or "UTC"),
        "counts": {
            "total_episodes": len(episodes),
            "verified_episodes": verified_cnt,
            "publication_approved_episodes": approved_cnt,
            "unique_100pct_episodes": unique_100,
            "scheduled_publications": len(scheduled_jobs),
            "connected_platforms": sum(
                1 for p in platforms if (p.get("account") or {}).get("connection_status") == "CONNECTED"
            ),
        },
        "recent_episodes": episodes[:8],
        "radar": radar_summary,
        "platforms": platforms,
        "scheduled_publications": scheduled_jobs[:10],
        "recent_publications": recent_pubs,
        "analytics": analytics,
        "layer3_ai_capabilities": ai_illustration.probe_local_ai_capabilities(check_ollama=False),
    })


@app.get('/api/library/episodes')
def library_episodes():
    """Searchable, filterable Production Library tying scripts, QA, uniqueness, MP4 & distribution."""
    q = str(request.args.get("q") or "").strip().lower()
    pillar = str(request.args.get("pillar") or "").strip().lower()
    prod_status = str(request.args.get("production_status") or "").strip().upper()
    pub_status = str(request.args.get("publication_status") or "").strip().upper()

    rows = _build_library_rows()
    filtered = []
    for row in rows:
        if q and q not in f"{row.get('topic', '')} {row.get('job_id', '')} {row.get('pillar', '')}".lower():
            continue
        if pillar and pillar != "all" and str(row.get("pillar") or "").lower() != pillar:
            continue
        if prod_status and prod_status != "ALL" and str(row.get("status") or "").upper() != prod_status:
            continue
        if pub_status and pub_status != "ALL" and str(row.get("publication_status") or "").upper() != pub_status:
            continue
        filtered.append(row)

    return jsonify({"total": len(filtered), "episodes": filtered})


# --- Topic Radar Endpoints ---
_RADAR_REFRESH_LOCK = threading.Lock()


@app.get('/api/radar/suggestions')
def radar_list_suggestions():
    db, radar, _pub, _am = _get_evolution_managers()
    if radar is None:
        return jsonify(error="Database unavailable for Topic Radar."), 503
    cat = request.args.get("category") or None
    if cat and cat.lower() == "all":
        cat = None
    st = request.args.get("status") or None
    if st and st.upper() == "ALL":
        st = None
    radar.ensure_initial_suggestions(probe_live_sources=False)
    items = radar.list_active_suggestions(category=cat, status=st)
    from production.water.topic_radar import CATEGORIES, CATEGORY_LABELS
    counts = {c: sum(1 for x in radar.list_active_suggestions(category=c) if x["status"] in ("SUGGESTED", "SAVED", "SELECTED")) for c in CATEGORIES}
    refreshes = db.list_topic_refresh_requests(limit=5)
    return jsonify({
        "categories": [{"key": c, "label": CATEGORY_LABELS[c], "active_count": counts[c]} for c in CATEGORIES],
        "total": len(items),
        "suggestions": items,
        "latest_refresh": refreshes[0] if refreshes else None,
        "trend_signal_status": "UNAVAILABLE",
        "auto_publish_allowed": False,
    })


@app.post('/api/radar/refresh')
def radar_refresh():
    db, radar, _pub, _am = _get_evolution_managers()
    if radar is None:
        return jsonify(error="Database unavailable for Topic Radar."), 503
    if not _RADAR_REFRESH_LOCK.acquire(blocking=False):
        return jsonify(error="A Topic Radar discovery refresh is already in progress."), 409
    try:
        payload = request.get_json(silent=True) or {}
        cat = str(payload.get("category") or "").strip().lower()
        req_id = str(payload.get("refresh_request_id") or "").strip() or None
        live_disc = bool(payload.get("live_discovery", payload.get("probe_live_sources", True)))
        allow_fallback = bool(payload.get("allow_curated_fallback", True))
        from production.water.topic_radar import CATEGORIES
        cats = [cat] if cat in CATEGORIES else list(CATEGORIES)
        res = radar.refresh_topics(
            categories=cats,
            per_category=5,
            refresh_request_id=req_id,
            live_discovery=live_disc,
            allow_curated_fallback=allow_fallback,
            replace_unsaved=True,
        )
        return jsonify(res), 200
    finally:
        _RADAR_REFRESH_LOCK.release()


@app.get('/api/radar/refreshes')
def radar_refresh_history():
    db, _radar, _pub, _am = _get_evolution_managers()
    if db is None:
        return jsonify(error="Database unavailable for Topic Radar."), 503
    return jsonify({"refreshes": db.list_topic_refresh_requests(limit=30)})


@app.post('/api/radar/suggestions/<suggestion_id>/status')
def radar_update_status(suggestion_id):
    db, radar, _pub, _am = _get_evolution_managers()
    if radar is None:
        return jsonify(error="Database unavailable for Topic Radar."), 503
    payload = request.get_json(silent=True) or {}
    new_status = str(payload.get("status") or "").upper().strip()
    try:
        updated = radar.set_status(suggestion_id, new_status)
        return jsonify({"suggestion": updated})
    except KeyError as exc:
        return jsonify(error=str(exc)), 404
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/radar/suggestions/<suggestion_id>/produce')
def radar_one_click_produce(suggestion_id):
    """One-Click Produce from Topic Radar: duplicate-click protected, feeds normal pipeline, NEVER publishes."""
    global active_job, status
    db, radar, _pub, _am = _get_evolution_managers()
    if radar is None:
        return jsonify(error="Database unavailable for Topic Radar."), 503

    payload = request.get_json(silent=True) or {}
    demo = bool(payload.get("demo", False))
    voice_backend = str(payload.get("voice_backend") or "pocket_tts")
    takes_dir = str(payload.get("takes_dir") or "").strip() or None
    takes_err = _validate_takes_dir(takes_dir)
    if takes_err:
        return jsonify(error=takes_err), 400

    # Pre-flight dependency check BEFORE claiming topic
    check_network = bool(payload.get("check_dependencies", True))
    readiness = None
    if not demo:
        readiness = check_readiness(
            _load_settings(), ROOT,
            demo=False, voice_backend=voice_backend, takes_dir=takes_dir, check_network=check_network,
        )
        if not readiness.ready:
            return jsonify(
                error="Live production refused: mandatory dependencies are unavailable.",
                blockers=readiness.blockers,
                auto_publish_allowed=False,
            ), 409

    token = lock.try_admit()
    if token is None:
        return jsonify(
            error="Another production job is running. Wait for it to finish.",
            status=status, active_job=active_job,
        ), 409

    claimed = False
    try:
        claimed_ok, suggestion, msg = radar.claim_for_production(suggestion_id)
        if not claimed_ok or suggestion is None:
            lock.release(token)
            code = 404 if suggestion is None else 409
            return jsonify(error=msg, suggestion=suggestion, auto_publish_allowed=False), code
        claimed = True

        topic = suggestion["title"]
        resolved_pillar = suggestion["category"]
        from core.utils import slugify, utc_job_id
        job_id = f"{utc_job_id()}_{slugify(topic)}"
        try:
            pipeline = ScreeningRoomPipeline(
                ROOT, _load_settings(),
                demo=demo, voice_backend=voice_backend, takes_dir=takes_dir, jobs_root=JOBS,
                readiness=readiness.to_dict() if readiness else None,
            )
        except ValueError as exc:
            radar.revert_failed_production(suggestion_id, str(exc))
            lock.release(token)
            return jsonify(error=str(exc)), 400

        active_job = job_id
        status = "Producing"
        _db_call("start_job", job_id, topic, resolved_pillar, "demo" if demo else "live", str(JOBS / job_id), job_id)
        db.update_topic_suggestion_status(suggestion_id, "PRODUCING", job_id=job_id)

        def _radar_job():
            global active_job, status
            try:
                result = pipeline.run(topic, pillar=resolved_pillar, job_id=job_id)
                status = "Verified"
                _db_call("complete_job", job_id, "APPROVED_FOR_HUMAN_REVIEW", None, None, result.get("duration_seconds"))
                _db_call("update_job_creative_qa", job_id,
                         result.get("creative_qa_status") or "UNKNOWN",
                         result.get("creative_dimensions_passed"),
                         "PENDING_HUMAN_REVIEW")
                vua = _read_json(JOBS / job_id / "visual_uniqueness_audit.json")
                if isinstance(vua, dict):
                    _db_call("record_scene_composition_audit", job_id, vua)
                radar.mark_produced(suggestion_id, job_id)
            except Exception as exc:
                app.logger.warning("Topic Radar production failed for %s: %s", suggestion_id, exc)
                status = f"Failed: {exc}"
                _db_call("fail_job", job_id, str(exc))
                radar.revert_failed_production(suggestion_id, str(exc))
            finally:
                active_job = None
                lock.release(token)

        threading.Thread(target=_radar_job, daemon=True).start()
    except BaseException as exc:
        active_job = None
        status = f"Failed: {type(exc).__name__}: {exc}"
        if claimed:
            try:
                radar.revert_failed_production(suggestion_id, f"{type(exc).__name__}: {exc}")
            except Exception:  # never mask the original error
                app.logger.exception("Could not revert radar claim")
        lock.release(token)
        raise
    return jsonify({
        "job_id": job_id,
        "suggestion_id": suggestion_id,
        "topic": topic,
        "pillar": resolved_pillar,
        "narrative_angle": suggestion.get("narrative_angle"),
        "status": "RUNNING",
        "auto_publish_allowed": False,
    }), 202


@app.get('/api/radar/history')
def radar_history():
    db, _radar, _pub, _am = _get_evolution_managers()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    return jsonify({"history": db.list_topic_history(limit=200)})


# --- Multi-Platform Publishing Manager (/api/distribution/*) & Analytics ---

@app.get('/api/distribution/platforms')
def distribution_platforms():
    from production.water import ai_illustration
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    return jsonify({
        "platforms": pub.list_platforms_overview(),
        "auto_publish_allowed": False,
        "local_timezone": str(datetime.now().astimezone().tzinfo or "UTC"),
        "layer3_ai_capabilities": ai_illustration.probe_local_ai_capabilities(check_ollama=False),
    })


@app.post('/api/distribution/oauth/<platform>/start')
def distribution_oauth_start(platform):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    default_cb = f"{request.host_url.rstrip('/')}/api/distribution/oauth/{platform}/callback"
    redirect_uri = str(payload.get("redirect_uri") or default_cb)
    try:
        res = pub.start_oauth(platform, redirect_uri)
        return jsonify(res), (200 if res.get("configured") else 400)
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.get('/api/distribution/oauth/<platform>/callback')
def distribution_oauth_callback(platform):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    code = str(request.args.get("code") or "")
    state = str(request.args.get("state") or "")
    err = str(request.args.get("error") or "")
    if err:
        return jsonify(error=f"OAuth provider returned error: {err}"), 400
    if not code or not state:
        return jsonify(error="Missing OAuth code or state parameter."), 400
    try:
        res = pub.complete_oauth_callback(platform, code=code, state=state)
        return jsonify({"connected": True, **res})
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/distribution/accounts/<platform>/check')
def distribution_account_check(platform):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    try:
        return jsonify(pub.check_account(platform))
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/distribution/accounts/<platform>/disconnect')
def distribution_account_disconnect(platform):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    try:
        return jsonify({"account": pub.disconnect_account(platform)})
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.get('/api/distribution/prepare/<job_id>')
def distribution_prepare(job_id):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    if _safe_job_dir(job_id) is None:
        return jsonify(error="Unknown job."), 404
    _sync_disk_approvals_to_db(db, job_id)
    try:
        return jsonify(pub.prepare_episode(job_id))
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/distribution/dispatch')
def distribution_dispatch():
    from publishing.manager import ApprovalRequiredError, PublishingError
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    job_id = str(payload.get("job_id") or "").strip()
    if _safe_job_dir(job_id) is None:
        return jsonify(error="Unknown job."), 404
    _sync_disk_approvals_to_db(db, job_id)
    try:
        res = pub.dispatch_publications(
            job_id=job_id,
            reviewer=str(payload.get("reviewer") or ""),
            mode=str(payload.get("mode") or "NOW"),
            platforms=list(payload.get("platforms") or []),
            metadata_by_platform=payload.get("metadata_by_platform") or {},
            scheduled_for_local=payload.get("scheduled_for_local"),
            local_timezone=payload.get("local_timezone"),
            cost_acknowledged_platforms=list(payload.get("cost_acknowledged_platforms") or []),
            request_idempotency_token=payload.get("idempotency_token"),
        )
        return jsonify(res), 200
    except ApprovalRequiredError as exc:
        return jsonify(error=str(exc), error_type="HUMAN_APPROVAL_REQUIRED", auto_publish_allowed=False), 403
    except PublishingError as exc:
        return jsonify(error=str(exc)), 400


@app.get('/api/distribution/jobs')
def distribution_jobs():
    db, _radar, _pub, _am = _get_evolution_managers()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    job_id = request.args.get("job_id") or None
    plat = request.args.get("platform") or None
    if plat and plat.lower() == "all":
        plat = None
    st = request.args.get("status") or None
    if st and st.upper() == "ALL":
        st = None
    items = db.list_publication_jobs(job_id=job_id, platform=plat, status=st, limit=200)
    return jsonify({"total": len(items), "jobs": items})


@app.get('/api/distribution/jobs/<pub_job_id>/attempts')
def distribution_job_attempts(pub_job_id):
    db, _radar, _pub, _am = _get_evolution_managers()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    return jsonify({"pub_job_id": pub_job_id, "attempts": db.list_publication_attempts(pub_job_id)})


@app.post('/api/distribution/jobs/<pub_job_id>/cancel')
def distribution_job_cancel(pub_job_id):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    try:
        return jsonify({"job": pub.cancel_scheduled_job(pub_job_id)})
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/distribution/jobs/<pub_job_id>/retry')
def distribution_job_retry(pub_job_id):
    from publishing.manager import ApprovalRequiredError
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    try:
        return jsonify({"job": pub.retry_publication_job(pub_job_id)})
    except ApprovalRequiredError as exc:
        return jsonify(error=str(exc)), 403
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/distribution/jobs/<pub_job_id>/manual-complete')
def distribution_job_manual_complete(pub_job_id):
    db, _radar, pub, _am = _get_evolution_managers()
    if pub is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    try:
        updated = pub.mark_manual_published(
            pub_job_id,
            external_post_url=payload.get("external_post_url"),
            external_post_id=payload.get("external_post_id"),
            notes=payload.get("notes"),
        )
        return jsonify({"job": updated})
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.get('/api/distribution/analytics')
def distribution_analytics():
    db, _radar, _pub, am = _get_evolution_managers()
    if am is None:
        return jsonify(error="Database unavailable."), 503
    return jsonify(am.get_studio_summary())


@app.post('/api/distribution/analytics/<job_id>/sync')
def distribution_analytics_sync(job_id):
    db, _radar, _pub, am = _get_evolution_managers()
    if am is None:
        return jsonify(error="Database unavailable."), 503
    if _safe_job_dir(job_id) is None:
        return jsonify(error="Unknown job."), 404
    snaps = am.sync_job_analytics(job_id)
    return jsonify({"job_id": job_id, "synced_count": len(snaps), "snapshots": snaps})


# ---------------------------------------------------------------------------
# Production Readiness & Google AI Ecosystem Studio Control Center APIs
# ---------------------------------------------------------------------------

def _get_studio_services():
    db = _db()
    if db is None:
        return None, None, None, None, None, None
    from core.gemini_reviewer import GeminiScientificReviewer
    from core.google_quota import GoogleResourceCenter
    from core.improvement_engine import AutonomousImprovementEngine
    from core.monetization_intelligence import MonetizationRightsEngine
    from core.production_orchestrator import ProductionOrchestrator

    settings = _load_settings()
    rc = GoogleResourceCenter(db, settings=settings, root_dir=ROOT)
    orch = ProductionOrchestrator(db, jobs_dir=JOBS)
    grev = GeminiScientificReviewer(db, resource_center=rc, settings=settings)
    mon = MonetizationRightsEngine(db, jobs_dir=JOBS)
    impr = AutonomousImprovementEngine(db, jobs_dir=JOBS)
    return db, rc, orch, grev, mon, impr


@app.get('/api/studio/overview')
def studio_overview():
    db, rc, orch, _grev, _mon, impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    from core.quality_intelligence import evaluate_six_domain_quality

    board = orch.get_daily_board()
    google = rc.get_dashboard_summary(refresh_local=False)
    baseline = impr.get_active_baseline()
    exps = impr.list_experiments(limit=15)
    active_exps = [e for e in exps if e["status"] in ("PROPOSED", "BENCHMARKING", "CANARY")]

    qa_warnings = 0
    human_review_queue = 0
    final_library_count = 0
    pub_approved_count = 0
    if JOBS.is_dir():
        for folder in JOBS.iterdir():
            if not folder.is_dir():
                continue
            st = _read_status(folder)
            if not st:
                continue
            app_st = _approval_state(folder, st)
            if st.get("status") == "VERIFIED":
                final_library_count += 1
                if app_st.get("publication_approved"):
                    pub_approved_count += 1
                else:
                    human_review_queue += 1
                q6 = evaluate_six_domain_quality(folder)
                if q6["overall_status"] == "WARNING":
                    qa_warnings += 1

    return jsonify({
        "daily_target": board["daily_target"],
        "completed_today": board["completed_today"],
        "active_jobs": board["active_renders"],
        "carryover_count": board["carryover_count"],
        "qa_warnings": qa_warnings,
        "human_review_queue": human_review_queue,
        "final_library_count": final_library_count,
        "publication_approved_count": pub_approved_count,
        "active_baseline": baseline,
        "active_experiments_count": len(active_exps),
        "google_active_notifications": google["active_notification_count"],
        "host_resources": google["host_resources"],
        "daily_board": board,
        "system_health_status": "HEALTHY" if google["host_resources"]["resource_pressure"] != "HIGH" else "PRESSURE",
    })


@app.get('/api/studio/google-resources')
def studio_google_resources():
    db, rc, _orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    from integrations.google_workflows import FlowAssetWorkbench, ModelEvaluationLab, NotebookLMWorkbench

    summary = rc.get_dashboard_summary(refresh_local=False)
    eval_lab = ModelEvaluationLab(db, resource_center=rc, settings=_load_settings())
    flow_wb = FlowAssetWorkbench(db, assets_dir=DELIVERY / "flow_assets")
    nlm_wb = NotebookLMWorkbench(db, dossiers_dir=DELIVERY / "research_dossiers")
    summary["eval_runs"] = eval_lab.list_runs(limit=10)
    summary["flow_assets"] = flow_wb.list_assets(limit=15)
    summary["notebooklm_dossiers"] = nlm_wb.list_dossiers(limit=15)
    return jsonify(summary)


@app.post('/api/studio/google-resources/<provider_id>/refresh')
def studio_google_refresh(provider_id):
    db, rc, _orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    live_probe = bool(payload.get("live_probe", True))
    try:
        updated = rc.refresh_provider(provider_id, live_probe=live_probe)
        return jsonify({"provider": updated})
    except KeyError as exc:
        return jsonify(error=str(exc)), 404


@app.post('/api/studio/google-resources/<provider_id>/budget')
def studio_google_budget(provider_id):
    db, rc, _orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    try:
        updated = rc.configure_budget(
            provider_id,
            user_quota_limit=payload.get("user_quota_limit"),
            quota_unit=payload.get("quota_unit"),
            quota_period=payload.get("quota_period"),
            reset_at_utc=payload.get("reset_at_utc"),
            reset_is_estimate=bool(payload.get("reset_is_estimate", True)),
            reset_basis=payload.get("reset_basis"),
            paid_api_authorized=bool(payload.get("paid_api_authorized", False)),
            monthly_usd_cap=float(payload.get("monthly_usd_cap") or 0.0),
            alert_threshold_pct=float(payload.get("alert_threshold_pct") or 20.0),
        )
        return jsonify({"provider": updated})
    except (KeyError, ValueError) as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/studio/notifications/<notification_id>/ack')
def studio_notification_ack(notification_id):
    db, rc, _orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    ok = rc.acknowledge_notification(notification_id)
    return jsonify({"acknowledged": ok, "notification_id": notification_id})


@app.post('/api/studio/episodes/<job_id>/gemini-review')
def studio_episode_gemini_review(job_id):
    db, _rc, _orch, grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    research = _read_json(folder / "02_research.json") or {}
    fact_check = _read_json(folder / "03_fact_check.json") or {}
    script = _read_json(folder / "04_script.json") or {}
    st = _read_status(folder) or {}
    payload = request.get_json(silent=True) or {}
    result = grev.review_job(
        job_id=job_id,
        topic=str(st.get("topic") or script.get("title") or job_id),
        research=research,
        fact_check=fact_check,
        narration=str(script.get("narration") or ""),
        job_dir=folder,
        force=bool(payload.get("force", False)),
    )
    return jsonify({"review": result})


@app.post('/api/studio/episodes/<job_id>/monetization-audit')
def studio_episode_monetization_audit(job_id):
    db, _rc, _orch, _grev, mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    folder = _safe_job_dir(job_id)
    if folder is None:
        return jsonify(error="Unknown job."), 404
    audit = mon.audit_episode(job_id=job_id, job_dir=folder)
    return jsonify({"audit": audit})


@app.get('/api/studio/quality-center')
def studio_quality_center():
    db, _rc, _orch, grev, mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    from core.quality_intelligence import evaluate_six_domain_quality

    items = []
    if JOBS.is_dir():
        for folder in sorted(JOBS.iterdir(), key=lambda p: p.name, reverse=True)[:20]:
            if not folder.is_dir() or not (folder / "status.json").is_file():
                continue
            st = _read_status(folder) or {}
            g_rev = grev.get_latest_review(folder.name) or _read_json(folder / "gemini_scientific_review.json")
            m_aud = mon.get_latest_audit(folder.name) or _read_json(folder / "monetization_audit.json")
            if m_aud is None and (folder / "film.mp4").is_file():
                m_aud = mon.audit_episode(job_id=folder.name, job_dir=folder)
            q6 = evaluate_six_domain_quality(folder, gemini_review=g_rev, monetization_audit=m_aud)
            items.append({
                "job_id": folder.name,
                "topic": st.get("topic") or folder.name,
                "job_status": st.get("status"),
                "quality": q6,
                "gemini_review": g_rev,
                "monetization": m_aud,
            })
    return jsonify({"episodes": items, "count": len(items)})


@app.get('/api/studio/daily-queue')
def studio_daily_queue():
    db, _rc, orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    qdate = request.args.get("date")
    return jsonify(orch.get_daily_board(queue_date=qdate))


@app.post('/api/studio/daily-queue/enqueue')
def studio_daily_queue_enqueue():
    db, _rc, orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    try:
        item = orch.enqueue_approved_topic(
            topic=str(payload.get("topic") or ""),
            pillar=str(payload.get("pillar") or "science"),
            approved_by=str(payload.get("approved_by") or ""),
            suggestion_id=payload.get("suggestion_id"),
            queue_date=payload.get("queue_date"),
            slot_number=payload.get("slot_number"),
        )
        return jsonify({"item": item, "board": orch.get_daily_board(queue_date=item["queue_date"])}), 201
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/studio/daily-queue/<queue_id>/cancel')
def studio_daily_queue_cancel(queue_id):
    db, _rc, orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    try:
        item = orch.remove_or_cancel_slot(queue_id, reason=str(payload.get("reason") or "Cancelled by operator"))
        return jsonify({"item": item})
    except KeyError as exc:
        return jsonify(error=str(exc)), 404


@app.post('/api/studio/daily-queue/recover')
def studio_daily_queue_recover():
    db, _rc, orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    return jsonify(orch.recover_after_restart())


@app.get('/api/studio/improvement')
def studio_improvement_center():
    db, _rc, _orch, _grev, _mon, impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    return jsonify(impr.get_center_summary())


@app.post('/api/studio/improvement/experiments')
def studio_improvement_propose():
    db, _rc, _orch, _grev, _mon, impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    try:
        exp = impr.propose_experiment(
            domain=str(payload.get("domain") or "storytelling"),
            target_module=str(payload.get("target_module") or "config/settings.json"),
            hypothesis=str(payload.get("hypothesis") or ""),
            candidate_patch=payload.get("candidate_patch") or {},
        )
        return jsonify({"experiment": exp}), 201
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@app.post('/api/studio/improvement/rollback')
def studio_improvement_rollback():
    db, _rc, _orch, _grev, _mon, impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    payload = request.get_json(silent=True) or {}
    try:
        res = impr.rollback_to_baseline(
            str(payload.get("target_version_id") or ""),
            reason=str(payload.get("reason") or "Operator rollback"),
            experiment_id=payload.get("experiment_id"),
        )
        return jsonify(res)
    except KeyError as exc:
        return jsonify(error=str(exc)), 404


@app.post('/api/studio/workbenches/flow-brief')
def studio_workbench_flow_brief():
    db, _rc, _orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    from integrations.google_workflows import FlowAssetWorkbench
    payload = request.get_json(silent=True) or {}
    wb = FlowAssetWorkbench(db, assets_dir=DELIVERY / "flow_assets")
    brief = wb.create_scene_brief(
        episode_job_id=str(payload.get("job_id") or "standalone"),
        scene_number=int(payload.get("scene_number") or 1),
        topic=str(payload.get("topic") or "Educational Scene"),
        narration=str(payload.get("narration") or ""),
        visual_description=str(payload.get("visual_description") or "Illustrated documentary establishing shot"),
        duration_seconds=float(payload.get("duration_seconds") or 5.0),
    )
    return jsonify({"asset": brief}), 201


@app.post('/api/studio/workbenches/notebooklm-export')
def studio_workbench_notebooklm_export():
    db, _rc, _orch, _grev, _mon, _impr = _get_studio_services()
    if db is None:
        return jsonify(error="Database unavailable."), 503
    from integrations.google_workflows import NotebookLMWorkbench
    payload = request.get_json(silent=True) or {}
    job_id = str(payload.get("job_id") or "").strip()
    research = {}
    topic = str(payload.get("topic") or "TerraMind Topic")
    pillar = str(payload.get("pillar") or "science")
    if job_id:
        folder = _safe_job_dir(job_id)
        if folder:
            research = _read_json(folder / "02_research.json") or {}
            st = _read_status(folder) or {}
            topic = str(st.get("topic") or topic)
            pillar = str(st.get("pillar") or pillar)
    wb = NotebookLMWorkbench(db, dossiers_dir=DELIVERY / "research_dossiers")
    dossier = wb.export_source_pack(topic=topic, pillar=pillar, research=research, job_id=job_id or None)
    return jsonify({"dossier": dossier}), 201


@app.post('/api/studio/workbenches/colab-notebook')
def studio_workbench_colab_notebook():
    from integrations.google_workflows import ColabWorkbench
    payload = request.get_json(silent=True) or {}
    wb = ColabWorkbench(work_dir=DELIVERY / "colab_experiments")
    res = wb.generate_experiment_notebook(
        experiment_name=str(payload.get("experiment_name") or "terramind_model_eval"),
        experiment_type=str(payload.get("experiment_type") or "model_benchmark"),
    )
    return jsonify(res), 201


@app.get('/api/studio/system-health')
def studio_system_health():
    db, rc, orch, _grev, _mon, impr = _get_studio_services()
    from core.google_quota import read_local_host_resources
    import sqlite3

    host = read_local_host_resources(ROOT)
    ollama_ok = False
    ollama_models = []
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            ollama_models = [m.get("name") for m in (data.get("models") or []) if isinstance(m, dict)]
            ollama_ok = True
    except Exception:
        ollama_ok = False

    db_integrity = "UNAVAILABLE"
    backups_count = 0
    if db is not None:
        try:
            with sqlite3.connect(db.db_path) as conn:
                db_integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            bdir = Path(db.db_path).parent / "backups"
            if bdir.is_dir():
                backups_count = len(list(bdir.glob("*.db")))
        except Exception as exc:
            from core.provider_manager import redact_secrets as _redact_sec
            db_integrity = f"ERROR: {_redact_sec(str(exc))}"

    from core.provider_manager import get_provider_manager
    pmgr = get_provider_manager()
    pdash = pmgr.get_health_dashboard(probe_local=False)

    active_prod = None
    recoverable_jobs: list[dict] = []
    if JOBS.is_dir():
        for folder in sorted(JOBS.iterdir(), reverse=True)[:40]:
            if not folder.is_dir() or not (folder / "status.json").is_file():
                continue
            st = _read_status(folder)
            if not isinstance(st, dict):
                continue
            js = st.get("status")
            if active_job and folder.name == active_job:
                active_prod = {
                    "job_id": folder.name,
                    "topic": st.get("topic"),
                    "current_stage": st.get("current_stage"),
                    "progress": _compute_empirical_progress(folder, st),
                }
            elif js in ("FAILED", "CANCELLED") or (js == "RUNNING" and not _is_live_job_lock(folder)):
                recoverable_jobs.append({
                    "job_id": folder.name,
                    "topic": st.get("topic"),
                    "status": js,
                    "stopped_at_stage": (st.get("error") or {}).get("stage") or st.get("current_stage"),
                    "resumable": not _is_live_job_lock(folder),
                })

    return jsonify({
        "status": "HEALTHY" if (db_integrity == "ok" and bool(shutil.which("ffmpeg"))) else "DEGRADED",
        "host_resources": host,
        "services": {
            "ollama": {"available": ollama_ok, "models": ollama_models},
            "pocket_tts": {
                "available": bool(
                    shutil.which("pocket-tts")
                    or shutil.which("pocket-tts", path=str(Path(sys.executable).parent))
                )
            },
            "ffmpeg": {"available": bool(shutil.which("ffmpeg"))},
            "ffprobe": {"available": bool(shutil.which("ffprobe"))},
            "sqlite": {"integrity": db_integrity, "backups_count": backups_count},
        },
        "provider_health": {
            "provider_order": pdash.get("provider_order") or [],
            "local_fallback_active": bool(pdash.get("local_fallback_active")),
            "total_failovers": pdash.get("total_failovers") or 0,
            "providers": pdash.get("providers") or [],
        },
        "active_production": active_prod,
        "recoverable_jobs": recoverable_jobs[:15],
        "recoverable_jobs_count": len(recoverable_jobs),
        "active_baseline": impr.get_active_baseline() if impr else None,
        "daily_board_summary": {
            "active_renders": orch.get_daily_board()["active_renders"] if orch else 0,
            "carryover_count": orch.get_daily_board()["carryover_count"] if orch else 0,
        },
        "google_active_notifications": len(rc.list_notifications()) if rc else 0,
    })


DEFAULT_BIND_HOST = "127.0.0.1"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def validate_bind_security(host: str, *, api_token: str = "", allow_unauthenticated_lan: bool = False) -> None:
    """Refuse accidental unauthenticated non-loopback network exposure."""
    h = str(host or DEFAULT_BIND_HOST).strip().lower()
    if h not in LOOPBACK_HOSTS and not str(api_token or "").strip() and not allow_unauthenticated_lan:
        raise ValueError(
            f"Refusing to bind Screening Room to non-loopback interface '{host}' without TERRAMIND_API_TOKEN. "
            "Use --host 127.0.0.1 (default), set TERRAMIND_API_TOKEN, or pass --allow-unauthenticated-lan explicitly."
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description="TerraMind Screening Room — production interface")
    parser.add_argument('--host', default=os.environ.get('HOST', DEFAULT_BIND_HOST),
                        help="bind address (default 127.0.0.1 local-only; non-loopback requires TERRAMIND_API_TOKEN)")
    parser.add_argument('--port', type=int,
                        default=int(os.environ.get('PORT', '8080')),
                        help="TCP port (default 8080)")
    parser.add_argument('--allow-unauthenticated-lan', action='store_true',
                        help="explicitly allow non-loopback bind without TERRAMIND_API_TOKEN (trusted private LAN only)")
    args = parser.parse_args()
    try:
        validate_bind_security(
            args.host,
            api_token=os.environ.get("TERRAMIND_API_TOKEN", ""),
            allow_unauthenticated_lan=bool(args.allow_unauthenticated_lan),
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    JOBS.mkdir(parents=True, exist_ok=True)
    # Start persistent restart-safe scheduled publication poller + recover any interrupted queue items
    _db_inst, _radar_inst, _pub_inst, _am_inst = _get_evolution_managers()
    if _db_inst is not None:
        from core.production_orchestrator import ProductionOrchestrator
        ProductionOrchestrator(_db_inst, jobs_dir=JOBS).recover_after_restart()
    if _pub_inst is not None:
        from publishing.scheduler import PublicationScheduler
        PUB_SCHEDULER = PublicationScheduler(_pub_inst, poll_interval_seconds=15.0)
        PUB_SCHEDULER.start()

    print(f"Screening Room on http://{args.host}:{args.port} "
          f"(jobs: {JOBS})", flush=True)
    app.run(host=args.host, port=args.port)
