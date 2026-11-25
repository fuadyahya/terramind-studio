"""Core Multi-Platform Publishing Manager enforcing mandatory human approval & per-platform independence."""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from database import DatabaseManager
from publishing.base import ALL_PLATFORMS, HttpClient, PLATFORM_LABELS, PlatformConnector, PublishResult
from publishing.connectors import CONNECTOR_CLASSES
from publishing.credentials import CredentialVault, OAuthPKCE, create_pkce_pair
from publishing.export_profiles import prepare_export_for_platform, validate_media_for_platform
from publishing.metadata import generate_platform_metadata


class PublishingError(RuntimeError):
    """Base error for publishing operations."""


class ApprovalRequiredError(PublishingError):
    """Raised when an episode lacks explicit human publication approval."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_local_schedule_to_utc(scheduled_local_iso: str, tz_name: str | None = None) -> tuple[str, str, str]:
    """Convert a local ISO timestamp to `(utc_iso, local_iso, timezone_label)`."""
    raw = str(scheduled_local_iso or "").strip()
    if not raw:
        raise PublishingError("Scheduled publication requires a valid local date/time.")
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PublishingError(f"Invalid ISO datetime '{raw}': {exc}") from exc

    local_tz = datetime.now().astimezone().tzinfo
    tz_label = tz_name or (str(local_tz) if local_tz else "UTC")
    if dt.tzinfo is None:
        if tz_name:
            try:
                from zoneinfo import ZoneInfo
                dt = dt.replace(tzinfo=ZoneInfo(tz_name))
                tz_label = tz_name
            except Exception:
                dt = dt.replace(tzinfo=local_tz or timezone.utc)
        else:
            dt = dt.replace(tzinfo=local_tz or timezone.utc)
    else:
        tz_label = tz_name or str(dt.tzinfo)

    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.isoformat(), dt.isoformat(), tz_label


class PublishingManager:
    """Orchestrates account connections, validation, scheduling, dispatch, retries, and manual fallback."""

    AUTO_PUBLISH_ALLOWED = False  # Non-negotiable policy invariant

    def __init__(
        self,
        db: DatabaseManager,
        jobs_dir: Path,
        *,
        vault: CredentialVault | None = None,
        http_client: HttpClient | None = None,
        connectors: dict[str, PlatformConnector] | None = None,
    ):
        self.db = db
        self.jobs_dir = Path(jobs_dir)
        self.vault = vault or CredentialVault(self.db.db_path.parent / ".terramind_vault.key")
        self.connectors: dict[str, PlatformConnector] = {}
        for plat, cls in CONNECTOR_CLASSES.items():
            if connectors and plat in connectors:
                self.connectors[plat] = connectors[plat]
            else:
                self.connectors[plat] = cls(http_client=http_client)
        self._oauth_states: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def get_connector(self, platform: str) -> PlatformConnector:
        plat = str(platform or "").lower().strip()
        if plat not in self.connectors:
            raise PublishingError(f"Unsupported platform '{platform}'. Expected one of {', '.join(ALL_PLATFORMS)}.")
        return self.connectors[plat]

    # ------------------------------------------------------------------
    # Platform Capabilities & Account Connection Management
    # ------------------------------------------------------------------

    def list_platforms_overview(self) -> list[dict[str, Any]]:
        """Return safe non-secret status + official API capabilities for all 5 platforms."""
        accounts = {a["platform"]: a for a in self.db.list_platform_accounts(include_secrets=False)}
        out: list[dict[str, Any]] = []
        for plat in ALL_PLATFORMS:
            conn = self.connectors[plat]
            caps = conn.capabilities()
            acc = accounts.get(plat) or {
                "platform": plat,
                "display_name": PLATFORM_LABELS[plat],
                "connection_status": "DISCONNECTED",
                "has_credentials": False,
                "scopes": [],
            }
            out.append({
                "platform": plat,
                "display_name": PLATFORM_LABELS[plat],
                "account": acc,
                "capabilities": caps,
            })
        return out

    def start_oauth(self, platform: str, redirect_uri: str) -> dict[str, Any]:
        conn = self.get_connector(platform)
        pkce: OAuthPKCE = create_pkce_pair()
        start = conn.build_oauth_start(redirect_uri=redirect_uri, state=pkce.state, code_challenge=pkce.code_challenge)
        if not start.get("configured"):
            return {
                "platform": conn.platform,
                "configured": False,
                "missing_env_vars": start.get("missing_env_vars") or conn.missing_env_vars(),
                "auth_url": None,
                "message": (
                    f"{conn.display_name} OAuth client credentials are not configured in .env. "
                    f"Set {', '.join(conn.missing_env_vars())} or use Manual Fallback."
                ),
            }
        with self._lock:
            self._oauth_states[pkce.state] = {
                "platform": conn.platform,
                "redirect_uri": redirect_uri,
                "code_verifier": pkce.code_verifier,
                "created_at": _utc_now(),
            }
        return {
            "platform": conn.platform,
            "configured": True,
            "state": pkce.state,
            "auth_url": start["auth_url"],
            "scopes": start.get("scopes") or [],
        }

    def complete_oauth_callback(self, platform: str, *, code: str, state: str) -> dict[str, Any]:
        conn = self.get_connector(platform)
        with self._lock:
            session = self._oauth_states.pop(str(state or ""), None)
        if not session or session.get("platform") != conn.platform:
            raise PublishingError("Invalid or expired OAuth state parameter.")
        creds = conn.exchange_code(
            code=code,
            redirect_uri=session["redirect_uri"],
            code_verifier=session["code_verifier"],
        )
        return self._store_and_verify_credentials(conn, creds)

    def store_connected_credentials(self, platform: str, creds: dict[str, Any]) -> dict[str, Any]:
        """Encrypt and persist verified credentials server-side (used after OAuth or in tests)."""
        conn = self.get_connector(platform)
        return self._store_and_verify_credentials(conn, creds)

    def _store_and_verify_credentials(self, conn: PlatformConnector, creds: dict[str, Any]) -> dict[str, Any]:
        check = conn.check_connection(creds)
        enc = self.vault.encrypt_dict(creds)
        acc = self.db.upsert_platform_account(
            conn.platform,
            display_name=conn.display_name,
            account_id=check.get("account_id"),
            account_handle=check.get("account_handle"),
            account_type=check.get("account_type"),
            connection_status=check.get("status") or ("CONNECTED" if check.get("connected") else "ERROR"),
            scopes=list(creds.get("scopes") or []),
            token_expires_at=creds.get("expires_at"),
            encrypted_credentials=enc,
            capabilities=conn.capabilities(),
            policy_notes=check.get("error"),
        )
        return {"account": acc, "check": check}

    def _load_decrypted_credentials(self, platform: str) -> dict[str, Any]:
        acc = self.db.get_platform_account(platform, include_secrets=True)
        if not acc or not acc.get("encrypted_credentials"):
            return {}
        try:
            return self.vault.decrypt_dict(acc["encrypted_credentials"])
        except Exception:
            return {}

    def _ensure_fresh_credentials(self, conn: PlatformConnector, creds: dict[str, Any]) -> dict[str, Any]:
        if not creds:
            return {}
        if self.vault.is_expired(creds.get("expires_at")) and creds.get("refresh_token"):
            refreshed = conn.refresh_token(creds)
            enc = self.vault.encrypt_dict(refreshed)
            self.db.upsert_platform_account(
                conn.platform,
                display_name=conn.display_name,
                connection_status="CONNECTED",
                token_expires_at=refreshed.get("expires_at"),
                encrypted_credentials=enc,
            )
            return refreshed
        return creds

    def check_account(self, platform: str) -> dict[str, Any]:
        conn = self.get_connector(platform)
        creds = self._load_decrypted_credentials(conn.platform)
        if not creds:
            acc = self.db.get_platform_account(conn.platform, include_secrets=False)
            return {
                "platform": conn.platform,
                "connected": False,
                "status": "DISCONNECTED",
                "account": acc,
                "capabilities": conn.capabilities(),
            }
        try:
            creds = self._ensure_fresh_credentials(conn, creds)
        except Exception as exc:
            self.db.upsert_platform_account(conn.platform, connection_status="EXPIRED", policy_notes=str(exc))
            return {
                "platform": conn.platform,
                "connected": False,
                "status": "EXPIRED",
                "error": str(exc),
                "account": self.db.get_platform_account(conn.platform, include_secrets=False),
            }
        res = conn.check_connection(creds)
        if res.get("status") == "EXPIRED" and creds.get("refresh_token"):
            try:
                creds = conn.refresh_token(creds)
                self.db.upsert_platform_account(
                    conn.platform,
                    token_expires_at=creds.get("expires_at"),
                    encrypted_credentials=self.vault.encrypt_dict(creds),
                )
                res = conn.check_connection(creds)
            except Exception as exc:
                res = {"connected": False, "status": "EXPIRED", "error": str(exc)}

        acc = self.db.upsert_platform_account(
            conn.platform,
            display_name=conn.display_name,
            account_id=res.get("account_id"),
            account_handle=res.get("account_handle"),
            account_type=res.get("account_type"),
            connection_status=res.get("status") or ("CONNECTED" if res.get("connected") else "ERROR"),
            policy_notes=res.get("error"),
        )
        return {"platform": conn.platform, "connected": bool(res.get("connected")), "check": res, "account": acc}

    def disconnect_account(self, platform: str) -> dict[str, Any]:
        conn = self.get_connector(platform)
        return self.db.disconnect_platform_account(conn.platform)

    # ------------------------------------------------------------------
    # Human Approval Gate Verification (Mandatory — Zero Auto-Publish)
    # ------------------------------------------------------------------

    FORBIDDEN_AUTOMATED_REVIEWERS: frozenset[str] = frozenset({
        "system", "auto", "automated", "bot", "scheduler", "cron",
        "terramind", "ai", "agent", "pipeline", "unknown", "none", "null",
    })

    def get_publication_approval(self, job_id: str) -> dict[str, Any] | None:
        """Return latest human publication approval decision iff APPROVED (None otherwise)."""
        approvals = self.db.get_approvals(job_id)
        pub_decisions = [a for a in approvals if a.get("gate") == "publication"]
        if not pub_decisions:
            return None
        latest = pub_decisions[-1]
        if latest.get("decision") != "APPROVED":
            return None
        rev_name = str(latest.get("reviewer") or "").strip().lower()
        if not rev_name or rev_name in self.FORBIDDEN_AUTOMATED_REVIEWERS:
            return None
        return latest

    def require_human_publication_approval(self, job_id: str, reviewer: str | None = None) -> dict[str, Any]:
        """Enforce latest human publication approval before any distribution action.

        Note on Reviewer Identity (Section 14): On single-operator localhost deployments,
        the reviewer name is an operational audit identifier (rejecting blank and known
        automated placeholder tokens), NOT cryptographic multi-user authentication.
        """
        approval = self.get_publication_approval(job_id)
        if not approval:
            raise ApprovalRequiredError(
                f"Episode '{job_id}' does not have an APPROVED human publication gate decision. "
                "Automatic publishing is disabled; approve the episode in the Screening Room first."
            )
        if reviewer is not None:
            cleaned = str(reviewer).strip()
            if not cleaned or cleaned.lower() in self.FORBIDDEN_AUTOMATED_REVIEWERS:
                raise ApprovalRequiredError(
                    "Explicit human reviewer confirmation name is required to dispatch publishing "
                    "(automated/placeholder identities are rejected)."
                )
        return approval

    def _verify_release_qc_and_fingerprint(self, job_id: str, job_dir: Path, master_mp4: Path) -> None:
        """Verify QC gates, <=90s duration cap, DB/file approval agreement, and MP4 SHA-256."""
        from core.duration_policy import MAX_VIDEO_DURATION_SECONDS, check_hard_duration_limit

        current_sha = hashlib.sha256(master_mp4.read_bytes()).hexdigest()

        # 1. File-based approval consistency & output fingerprint binding (if approval.json exists)
        appr_file = job_dir / "approval.json"
        if appr_file.is_file():
            try:
                fappr = json.loads(appr_file.read_text(encoding="utf-8"))
            except Exception as exc:
                raise ApprovalRequiredError(f"Unreadable approval.json for '{job_id}': {exc}") from exc
            if isinstance(fappr, dict):
                f_status = str(fappr.get("decision") or fappr.get("status") or "").upper().strip()
                if f_status and f_status not in ("APPROVED", "APPROVED_FOR_PUBLICATION"):
                    raise ApprovalRequiredError(
                        f"DB/file approval state conflict for '{job_id}': approval.json status is '{f_status}'. "
                        "Re-approve in the Screening Room before dispatching."
                    )
                approved_sha = str(fappr.get("film_sha256") or "").strip().lower()
                if approved_sha and approved_sha != current_sha:
                    raise ApprovalRequiredError(
                        f"Approval fingerprint mismatch for '{job_id}': film.mp4 changed after approval. "
                        "Old publication approval cannot be reused for a new render."
                    )

        # 2. Technical Media QA gate & strict 90.00s hard duration ceiling (when technical_qa.json exists)
        tech_file = job_dir / "technical_qa.json"
        if tech_file.is_file():
            try:
                tech = json.loads(tech_file.read_text(encoding="utf-8"))
            except Exception as exc:
                raise PublishingError(f"Corrupted technical_qa.json for '{job_id}': {exc}") from exc
            if isinstance(tech, dict):
                t_status = str(tech.get("status") or "").upper().strip()
                if t_status != "PASSED":
                    raise ApprovalRequiredError(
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
                        raise ApprovalRequiredError(
                            f"Publication blocked for '{job_id}': {d_res['reason']}"
                        )

        # 3. Production report QC & MP4 integrity match (when production_report.json exists)
        rep_file = job_dir / "production_report.json"
        if rep_file.is_file():
            try:
                rep = json.loads(rep_file.read_text(encoding="utf-8"))
            except Exception as exc:
                raise PublishingError(f"Corrupted production_report.json for '{job_id}': {exc}") from exc
            if isinstance(rep, dict):
                if str(rep.get("technical_qa_status") or "").upper() == "FAILED":
                    raise ApprovalRequiredError(f"Publication blocked for '{job_id}': production_report technical_qa_status=FAILED.")
                if str(rep.get("creative_qa_status") or "").upper() == "FAILED":
                    raise ApprovalRequiredError(f"Publication blocked for '{job_id}': production_report creative_qa_status=FAILED.")
                r_dur = rep.get("duration_seconds")
                if r_dur is not None:
                    d_res = check_hard_duration_limit(r_dur, hard_limit_seconds=MAX_VIDEO_DURATION_SECONDS)
                    if not d_res["passed"]:
                        raise ApprovalRequiredError(f"Publication blocked for '{job_id}': {d_res['reason']}")
                rep_sha = str(rep.get("film_sha256") or "").strip().lower()
                if rep_sha and rep_sha != current_sha:
                    raise ApprovalRequiredError(
                        f"Publication blocked for '{job_id}': film.mp4 SHA-256 does not match verified production_report.json."
                    )

    # ------------------------------------------------------------------
    # Prepare Episode Publishing Workspace (Read-Only Preview + Validation)
    # ------------------------------------------------------------------

    def _load_job_artifacts(self, job_id: str) -> tuple[Path, dict[str, Any], dict[str, Any], dict[str, Any]]:
        job_dir = self.jobs_dir / job_id
        if not job_dir.is_dir():
            raise PublishingError(f"Job directory not found for '{job_id}'.")

        def _rj(name: str) -> dict[str, Any]:
            fp = job_dir / name
            if fp.is_file():
                try:
                    return json.loads(fp.read_text(encoding="utf-8"))
                except Exception:
                    return {}
            return {}

        return job_dir, _rj("episode.json"), _rj("04_script.json"), _rj("02_research.json")

    def prepare_episode(self, job_id: str) -> dict[str, Any]:
        """Build complete pre-publish review payload for all 5 platforms without uploading anything."""
        job_dir, ep, script, research = self._load_job_artifacts(job_id)
        master_mp4 = job_dir / "film.mp4"
        topic = str(ep.get("topic") or script.get("title") or job_id)
        pillar = str(ep.get("pillar") or "science")

        drafts = generate_platform_metadata(
            topic=topic, pillar=pillar, episode=ep, script=script, research=research,
        )
        approval = self.get_publication_approval(job_id)
        accounts = {a["platform"]: a for a in self.db.list_platform_accounts(include_secrets=False)}
        existing_jobs = self.db.list_publication_jobs(job_id=job_id, limit=100)
        latest_by_plat: dict[str, dict[str, Any]] = {}
        for pj in existing_jobs:
            if pj["platform"] not in latest_by_plat:
                latest_by_plat[pj["platform"]] = pj

        platforms_payload: dict[str, Any] = {}
        for plat in ALL_PLATFORMS:
            conn = self.connectors[plat]
            meta = drafts[plat]
            validation = validate_media_for_platform(plat, master_mp4, meta)
            platforms_payload[plat] = {
                "platform": plat,
                "display_name": PLATFORM_LABELS[plat],
                "account": accounts.get(plat),
                "capabilities": conn.capabilities(),
                "metadata": meta,
                "validation": validation,
                "latest_publication": latest_by_plat.get(plat),
                "manual_fallback_preview": conn.build_manual_fallback(master_mp4, meta, "Optional manual publishing package."),
            }

        local_now = datetime.now().astimezone()
        return {
            "job_id": job_id,
            "topic": topic,
            "pillar": pillar,
            "master_video_exists": master_mp4.is_file(),
            "master_video_path": str(master_mp4),
            "human_publication_approved": approval is not None,
            "approval": approval,
            "auto_publish_allowed": False,
            "local_timezone": str(local_now.tzinfo or "UTC"),
            "local_time_now": local_now.isoformat(timespec="minutes"),
            "platforms": platforms_payload,
            "history": existing_jobs,
        }

    # ------------------------------------------------------------------
    # Dispatch: Publish Now / Schedule / Prepare Manual (Multi-Platform)
    # ------------------------------------------------------------------

    def dispatch_publications(
        self,
        *,
        job_id: str,
        reviewer: str,
        mode: str = "NOW",  # NOW | SCHEDULED | MANUAL
        platforms: list[str],
        metadata_by_platform: dict[str, dict[str, Any]] | None = None,
        scheduled_for_local: str | None = None,
        local_timezone: str | None = None,
        cost_acknowledged_platforms: list[str] | None = None,
        request_idempotency_token: str | None = None,
    ) -> dict[str, Any]:
        """Queue and optionally execute per-platform publishing after verifying human approval."""
        reviewer_clean = str(reviewer or "").strip()
        if not reviewer_clean:
            raise ApprovalRequiredError("A human reviewer confirmation name is required.")
        approval = self.require_human_publication_approval(job_id, reviewer=reviewer_clean)

        mode_u = str(mode or "NOW").upper().strip()
        if mode_u not in ("NOW", "SCHEDULED", "MANUAL"):
            raise PublishingError(f"Invalid dispatch mode '{mode}'; expected NOW, SCHEDULED, or MANUAL.")

        selected = [str(p).lower().strip() for p in (platforms or []) if str(p).lower().strip() in self.connectors]
        if not selected:
            raise PublishingError("Select at least one valid target platform.")

        sched_utc, sched_local, tz_lbl = (None, None, None)
        if mode_u == "SCHEDULED":
            sched_utc, sched_local, tz_lbl = _parse_local_schedule_to_utc(scheduled_for_local or "", local_timezone)

        job_dir, ep, script, research = self._load_job_artifacts(job_id)
        master_mp4 = job_dir / "film.mp4"
        if not master_mp4.is_file():
            raise PublishingError(f"Master video missing for job '{job_id}': {master_mp4}")
        self._verify_release_qc_and_fingerprint(job_id, job_dir, master_mp4)

        default_meta = generate_platform_metadata(
            topic=str(ep.get("topic") or job_id),
            pillar=str(ep.get("pillar") or "science"),
            episode=ep, script=script, research=research,
        )
        cost_ack_set = {str(p).lower().strip() for p in (cost_acknowledged_platforms or [])}
        overrides = metadata_by_platform or {}

        results: dict[str, dict[str, Any]] = {}
        for plat in selected:
            meta = dict(default_meta[plat])
            if isinstance(overrides.get(plat), dict):
                ov = overrides[plat]
                for field in ("title", "caption", "description", "hashtags", "visibility"):
                    if field in ov and ov[field] is not None:
                        meta[field] = ov[field]
                if isinstance(ov.get("platform_options"), dict):
                    merged_opts = dict(meta.get("platform_options") or {})
                    merged_opts.update(ov["platform_options"])
                    meta["platform_options"] = merged_opts

            # Idempotency & duplicate-dispatch protection (prevents double-click duplicates
            # even when the caller omits request_idempotency_token)
            if not request_idempotency_token:
                prior_jobs = self.db.list_publication_jobs(job_id=job_id, platform=plat, limit=10)
                active_dup = next(
                    (
                        pj for pj in prior_jobs
                        if (mode_u == "NOW" and pj.get("status") in ("UPLOADING", "PUBLISHED"))
                        or (
                            mode_u == "SCHEDULED"
                            and pj.get("status") == "SCHEDULED"
                            and pj.get("scheduled_for_utc") == sched_utc
                        )
                    ),
                    None,
                )
                if active_dup is not None:
                    results[plat] = active_dup
                    continue
                # 5-second deterministic bucket + payload fingerprint prevents rapid
                # double-click duplicate creation without blocking distinct retries/modes.
                bucket = int(datetime.now(timezone.utc).timestamp() // 5)
                payload_fp = hashlib.sha256(
                    json.dumps(
                        {
                            "visibility": meta.get("visibility"),
                            "platform_options": meta.get("platform_options"),
                            "cost_ack": plat in cost_ack_set,
                        },
                        sort_keys=True,
                        default=str,
                    ).encode("utf-8")
                ).hexdigest()[:12]
                token_basis = f"{mode_u}:{sched_utc or 'now'}:{payload_fp}:b{bucket}"
            else:
                token_basis = str(request_idempotency_token)
            idem_key = hashlib.sha256(f"{job_id}:{plat}:{token_basis}".encode("utf-8")).hexdigest()[:32]
            existing_idem = self.db.get_publication_job_by_idempotency(idem_key)
            if existing_idem:
                results[plat] = existing_idem
                continue

            export_path, export_profile = prepare_export_for_platform(plat, master_mp4)
            pub_job_id = f"pub_{plat[:3]}_{secrets.token_hex(6)}"
            cost_ack = (plat in cost_ack_set) or bool((meta.get("platform_options") or {}).get("cost_acknowledged"))

            initial_status = "SCHEDULED" if mode_u == "SCHEDULED" else (
                "REQUIRES_MANUAL_ACTION" if mode_u == "MANUAL" else "AWAITING_REVIEW"
            )
            manual_instr = (
                self.connectors[plat].build_manual_fallback(export_path, meta, "Prepared for manual publishing by user.")
                if mode_u == "MANUAL" else {}
            )

            rec = self.db.create_publication_job({
                "pub_job_id": pub_job_id,
                "job_id": job_id,
                "episode_id": ep.get("episode_id"),
                "platform": plat,
                "idempotency_key": idem_key,
                "status": initial_status,
                "mode": mode_u,
                "human_approved_by": reviewer_clean,
                "approval_id": approval.get("id"),
                "scheduled_for_utc": sched_utc,
                "scheduled_for_local": sched_local,
                "local_timezone": tz_lbl,
                "title": meta.get("title"),
                "caption": meta.get("caption"),
                "description": meta.get("description"),
                "hashtags": meta.get("hashtags") or [],
                "visibility": meta.get("visibility") or "",
                "platform_options": meta.get("platform_options") or {},
                "export_file_path": str(export_path),
                "export_profile": export_profile,
                "manual_instructions": manual_instr,
                "cost_acknowledged": cost_ack,
            })

            if mode_u == "NOW":
                rec = self.execute_publication_job(pub_job_id)
            elif mode_u == "MANUAL":
                self.db.record_publication_attempt(
                    pub_job_id,
                    status="REQUIRES_MANUAL_ACTION",
                    response_summary=f"Manual publishing package prepared ({export_profile}).",
                )
            elif mode_u == "SCHEDULED":
                self.db.record_publication_attempt(
                    pub_job_id,
                    status="SCHEDULED",
                    response_summary=f"Scheduled for {sched_local} ({tz_lbl}) -> UTC {sched_utc}.",
                )
            results[plat] = rec

        return {
            "job_id": job_id,
            "mode": mode_u,
            "human_approved_by": reviewer_clean,
            "results": results,
        }

    def execute_publication_job(self, pub_job_id: str) -> dict[str, Any]:
        """Execute ONE platform publication job independently with auto token refresh & audit logging."""
        pj = self.db.get_publication_job(pub_job_id)
        if not pj:
            raise PublishingError(f"Publication job '{pub_job_id}' not found.")
        if pj["status"] == "PUBLISHED":
            return pj
        if pj["status"] == "CANCELLED":
            return pj

        # Re-verify human approval gate, QC status, <=90s cap & MP4 integrity on every execution
        self.require_human_publication_approval(pj["job_id"])
        job_dir = self.jobs_dir / pj["job_id"]
        master_mp4 = job_dir / "film.mp4"
        if master_mp4.is_file():
            self._verify_release_qc_and_fingerprint(pj["job_id"], job_dir, master_mp4)

        plat = pj["platform"]
        conn = self.get_connector(plat)
        media_path = Path(pj["export_file_path"]) if pj.get("export_file_path") else (self.jobs_dir / pj["job_id"] / "film.mp4")

        metadata = {
            "title": pj.get("title") or "",
            "caption": pj.get("caption") or "",
            "description": pj.get("description") or "",
            "hashtags": pj.get("hashtags") or [],
            "visibility": pj.get("visibility") or "",
        }
        options = dict(pj.get("platform_options") or {})
        options["cost_acknowledged"] = bool(pj.get("cost_acknowledged"))

        # Validate media & metadata constraints first
        val = validate_media_for_platform(plat, media_path, metadata)
        if not val["valid"]:
            err_msg = "; ".join(val["errors"])
            self.db.update_publication_job(pub_job_id, status="FAILED", error_message=err_msg)
            self.db.record_publication_attempt(pub_job_id, status="FAILED", error_message=err_msg)
            return self.db.get_publication_job(pub_job_id)  # type: ignore[return-value]

        self.db.update_publication_job(pub_job_id, status="UPLOADING", error_message=None)

        creds = self._load_decrypted_credentials(plat)
        if creds:
            try:
                creds = self._ensure_fresh_credentials(conn, creds)
            except Exception as exc:
                self.db.update_publication_job(pub_job_id, status="FAILED", error_message=f"Token refresh failed: {exc}")
                self.db.record_publication_attempt(pub_job_id, status="FAILED", error_message=str(exc))
                return self.db.get_publication_job(pub_job_id)  # type: ignore[return-value]

        try:
            res: PublishResult = conn.publish_video(media_path, metadata, creds, options)
            # Transparent 1x automatic refresh-and-retry if connector hit 401 with a refresh_token available
            if res.status == "FAILED" and res.http_status == 401 and creds.get("refresh_token"):
                try:
                    creds = conn.refresh_token(creds)
                    self.db.upsert_platform_account(
                        plat,
                        token_expires_at=creds.get("expires_at"),
                        encrypted_credentials=self.vault.encrypt_dict(creds),
                        connection_status="CONNECTED",
                    )
                    res = conn.publish_video(media_path, metadata, creds, options)
                except Exception as exc:
                    res = PublishResult(status="FAILED", http_status=401, error_message=f"Token expired and refresh failed: {exc}")
        except Exception as exc:
            res = PublishResult(status="FAILED", error_message=f"Unexpected connector error: {exc}")

        now = _utc_now()
        update_fields: dict[str, Any] = {
            "status": res.status,
            "external_post_id": res.external_post_id or pj.get("external_post_id"),
            "external_post_url": res.external_post_url or pj.get("external_post_url"),
            "error_message": res.error_message,
            "manual_instructions": res.manual_instructions or pj.get("manual_instructions") or {},
        }
        if res.status == "PUBLISHED":
            update_fields["published_at"] = now
            update_fields["error_message"] = None

        updated = self.db.update_publication_job(pub_job_id, **update_fields)
        self.db.record_publication_attempt(
            pub_job_id,
            status=res.status,
            http_status=res.http_status,
            response_summary=res.response_summary,
            error_message=res.error_message,
        )
        return updated  # type: ignore[return-value]

    def cancel_scheduled_job(self, pub_job_id: str) -> dict[str, Any]:
        pj = self.db.get_publication_job(pub_job_id)
        if not pj:
            raise PublishingError(f"Publication job '{pub_job_id}' not found.")
        if pj["status"] not in ("SCHEDULED", "AWAITING_REVIEW", "FAILED", "REQUIRES_MANUAL_ACTION"):
            raise PublishingError(f"Cannot cancel publication job in status '{pj['status']}'.")
        updated = self.db.update_publication_job(pub_job_id, status="CANCELLED")
        self.db.record_publication_attempt(pub_job_id, status="CANCELLED", response_summary="Cancelled by user.")
        return updated  # type: ignore[return-value]

    def retry_publication_job(self, pub_job_id: str) -> dict[str, Any]:
        pj = self.db.get_publication_job(pub_job_id)
        if not pj:
            raise PublishingError(f"Publication job '{pub_job_id}' not found.")
        if pj["status"] == "PUBLISHED":
            return pj
        if pj["status"] not in ("FAILED", "REQUIRES_MANUAL_ACTION", "CANCELLED"):
            raise PublishingError(f"Only FAILED, REQUIRES_MANUAL_ACTION, or CANCELLED jobs can be retried (got '{pj['status']}').")
        self.db.update_publication_job(pub_job_id, status="AWAITING_REVIEW", error_message=None)
        return self.execute_publication_job(pub_job_id)

    def mark_manual_published(
        self,
        pub_job_id: str,
        *,
        external_post_url: str | None = None,
        external_post_id: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        pj = self.db.get_publication_job(pub_job_id)
        if not pj:
            raise PublishingError(f"Publication job '{pub_job_id}' not found.")
        now = _utc_now()
        updated = self.db.update_publication_job(
            pub_job_id,
            status="PUBLISHED",
            external_post_url=(external_post_url or "").strip() or pj.get("external_post_url"),
            external_post_id=(external_post_id or "").strip() or pj.get("external_post_id"),
            error_message=None,
            published_at=now,
        )
        self.db.record_publication_attempt(
            pub_job_id,
            status="PUBLISHED",
            response_summary=f"Confirmed manually published by user. {notes or ''}".strip(),
        )
        return updated  # type: ignore[return-value]
