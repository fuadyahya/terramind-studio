"""Unified Google Resource Center: Provider Capability Registry, Quota & Reset Monitor,
Persistent Notifications, Capability-Aware Fallback, and Local Resource Budget Manager.

Strict honesty guarantees:
  1. Never fabricates remaining credit balances or reset timestamps.
  2. Distinguishes AUTH_REQUIRED, CONFIGURATION_REQUIRED, BILLING_REQUIRED,
     EXHAUSTED, LIMITED, DEGRADED, UNAVAILABLE, AVAILABLE, RESET_PENDING, UNKNOWN.
  3. Never conflates authentication failure with quota exhaustion.
  4. Displays timestamps in configured local timezone (default Asia/Jakarta) with
     monotonic countdown ONLY when a valid reset_at_utc timestamp is known;
     otherwise returns 'Reset time unavailable from provider.'
  5. Paid API usage requires explicit user-defined authorization & spending cap;
     never automatically purchases credits or activates paid billing.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from database import DatabaseManager

DEFAULT_TIMEZONE = "Asia/Jakarta"

PROVIDER_STATES: frozenset[str] = frozenset({
    "AVAILABLE",
    "LIMITED",
    "EXHAUSTED",
    "RESET_PENDING",
    "AUTH_REQUIRED",
    "CONFIGURATION_REQUIRED",
    "BILLING_REQUIRED",
    "DEGRADED",
    "UNAVAILABLE",
    "UNKNOWN",
})

INTEGRATION_TYPES: frozenset[str] = frozenset({
    "Official API",
    "Official SDK",
    "Official OAuth integration",
    "Supported import/export workflow",
    "User-assisted workflow",
    "Experimental adapter",
    "Unavailable",
})

QUOTA_DATA_SOURCES: tuple[str, ...] = (
    "OFFICIAL_QUOTA_API",
    "OFFICIAL_BILLING_API",
    "OFFICIAL_RATE_LIMIT_HEADERS",
    "PROVIDER_RESPONSE_RESET",
    "LOCAL_MEASURED",
    "USER_CONFIGURED",
    "UNKNOWN",
)

# Canonical capability catalog for all 6 Google AI Ecosystem services
GOOGLE_PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "gemini": {
        "provider_id": "gemini",
        "product_name": "Google Gemini (Scientific Review & Reasoning)",
        "official_url": "https://aistudio.google.com/apikey",
        "integration_type": "Official API",
        "auth_requirements": "GEMINI_API_KEY in .env or environment (Gemini Developer API v1beta). Note: Google AI Pro consumer plan does NOT automatically grant unlimited Developer API quota.",
        "capabilities": [
            "independent_scientific_review",
            "claim_evidence_verification",
            "contradiction_detection",
            "structured_json_output",
        ],
        "quota_unit": "requests",
        "quota_period": "daily",
        "commercial_notes": "Gemini Developer API Free Tier has documented RPM/TPM/RPD limits and specific data-use terms; paid tier requires explicit user billing authorization.",
        "limitations": [
            "Free tier does not provide a dedicated real-time remaining-credit REST endpoint; local usage tracking + HTTP 429/header inspection are used honestly.",
            "Mandatory scientific review gate pauses affected jobs (WAITING_FOR_GEMINI_REVIEW) when unavailable; never silently bypassed.",
        ],
        "fallback_behavior": "Pause mandatory scientific approval for affected jobs (WAITING_FOR_GEMINI_REVIEW); independent local tasks (discovery, rendering of already-reviewed jobs) may continue.",
    },
    "ai_studio": {
        "provider_id": "ai_studio",
        "product_name": "Google AI Studio / Gemini Developer API (Model Evaluation Lab)",
        "official_url": "https://aistudio.google.com/",
        "integration_type": "Official API",
        "auth_requirements": "GEMINI_API_KEY for programmatic model listing & benchmark evaluation via generativelanguage.googleapis.com/v1beta.",
        "capabilities": [
            "model_listing",
            "scientific_reasoning_benchmark",
            "storytelling_benchmark",
            "structured_output_reliability_eval",
            "model_assignment_recommendation",
        ],
        "quota_unit": "tokens",
        "quota_period": "daily",
        "commercial_notes": "AI Studio web interface is distinct from programmatic API entitlement. Paid API evaluation requires explicit user budget authorization.",
        "limitations": [
            "Web AI Studio playground sessions are not programmatically accessible; TerraMind evaluates models via official Gemini Developer API and compares against local Ollama.",
        ],
        "fallback_behavior": "Run local Ollama benchmark suites cleanly while marking Gemini candidate comparisons AUTH_REQUIRED until GEMINI_API_KEY is set.",
    },
    "flow_veo": {
        "provider_id": "flow_veo",
        "product_name": "Google Flow / Veo (Hybrid Visual Asset Production)",
        "official_url": "https://labs.google/fx/tools/flow",
        "integration_type": "User-assisted workflow",
        "auth_requirements": "Consumer Google Flow uses user-assisted web generation + TerraMind Flow Asset Workbench import. Programmatic Veo API via Gemini API requires GEMINI_API_KEY AND Paid Tier billing (never enabled automatically).",
        "capabilities": [
            "visual_provider_routing",
            "flow_scene_brief_generation",
            "flow_prompt_authoring",
            "exported_clip_ffprobe_validation",
            "asset_rights_registration",
            "timeline_manifest_integration",
        ],
        "quota_unit": "credits",
        "quota_period": "monthly",
        "commercial_notes": "Google Flow consumer AI Pro credits have no official public quota API; imported assets require rights & AI-disclosure review before monetization.",
        "limitations": [
            "Consumer Google Flow has no official public automation API; direct generation stays user-assisted through the official Flow UI.",
            "Official Gemini Developer API Veo generation is Paid Tier Only (BILLING_REQUIRED unless user explicitly enables paid billing).",
        ],
        "fallback_behavior": "Water 4.0 Cinematic 2D remains the primary local rendering engine whenever Flow/Veo assets are unavailable or unapproved.",
    },
    "notebooklm": {
        "provider_id": "notebooklm",
        "product_name": "Google NotebookLM (Research Dossier Integration)",
        "official_url": "https://notebooklm.google.com/",
        "integration_type": "Supported import/export workflow",
        "auth_requirements": "Consumer NotebookLM has NO official public API or CLI (Gemini Notebook Enterprise requires a Google Cloud Enterprise license). TerraMind uses a compliant Research Dossier import/export workflow.",
        "capabilities": [
            "scholarly_source_pack_export",
            "notebooklm_dossier_import",
            "primary_source_provenance_preservation",
            "topic_dossier_organization",
        ],
        "quota_unit": "notebooks",
        "quota_period": "monthly",
        "commercial_notes": "NotebookLM summaries are research organization aids only and NEVER replace primary scholarly evidence or independent fact-checking.",
        "limitations": [
            "Consumer NotebookLM exposes no official public API; TerraMind never uses unofficial cookie extraction or browser scraping.",
        ],
        "fallback_behavior": "Use TerraMind's built-in OpenAlex/Crossref Researcher and local Evidence Database seamlessly.",
    },
    "jules": {
        "provider_id": "jules",
        "product_name": "Google Jules (Independent Engineering Intelligence)",
        "official_url": "https://jules.google.com/settings",
        "integration_type": "Official API",
        "auth_requirements": "JULES_API_KEY in .env or environment (official REST API https://jules.googleapis.com/v1alpha via x-goog-api-key header, or official @google/jules CLI).",
        "capabilities": [
            "independent_code_review",
            "bug_investigation",
            "regression_analysis",
            "test_generation_proposals",
        ],
        "quota_unit": "sessions",
        "quota_period": "daily",
        "commercial_notes": "Jules contributes strictly to engineering quality (proposals/reviews), never to individual video rendering and never bypassing protected repository invariants.",
        "limitations": [
            "Requires JULES_API_KEY generated from jules.google.com/settings and a GitHub-connected repository for remote sessions.",
        ],
        "fallback_behavior": "Retain full local pytest regression suite, static checks, and local Autonomous Improvement Engine.",
    },
    "colab": {
        "provider_id": "colab",
        "product_name": "Google Colab (Experimental Compute)",
        "official_url": "https://colab.research.google.com/",
        "integration_type": "Supported import/export workflow",
        "auth_requirements": "User Google account in official Colab UI; TerraMind exports valid .ipynb experiment notebooks and imports structured JSON evaluation artifacts.",
        "capabilities": [
            "benchmark_notebook_export",
            "multimodal_eval_notebook_export",
            "audio_experiment_notebook_export",
            "experiment_artifact_import",
        ],
        "quota_unit": "compute_units",
        "quota_period": "monthly",
        "commercial_notes": "Colab runtimes and GPU allocations are ephemeral and non-guaranteed; local production never depends on Colab.",
        "limitations": [
            "No persistent runtime or guaranteed GPU; compute-unit balance is not exposed via an official public REST API.",
        ],
        "fallback_behavior": "Defer heavy offline experiments or run lightweight CPU-bounded evaluations locally without blocking production.",
    },
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def format_reset_display(
    reset_at_utc: str | None,
    *,
    tz_name: str = DEFAULT_TIMEZONE,
    reset_is_estimate: bool = False,
    reset_basis: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Convert an optional UTC reset timestamp into local timezone + monotonic countdown.

    Never fabricates a reset timestamp: if unknown, returns
    'Reset time unavailable from provider.'
    """
    if not reset_at_utc or not str(reset_at_utc).strip():
        return {
            "reset_known": False,
            "reset_at_utc": None,
            "reset_at_local": "Reset time unavailable from provider.",
            "timezone": tz_name,
            "seconds_until_reset": None,
            "human_countdown": "Reset time unavailable from provider.",
            "reset_is_estimate": False,
            "reset_basis": None,
            "reset_expired": False,
        }

    try:
        parsed = datetime.fromisoformat(str(reset_at_utc).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return {
            "reset_known": False,
            "reset_at_utc": None,
            "reset_at_local": "Reset time unavailable from provider.",
            "timezone": tz_name,
            "seconds_until_reset": None,
            "human_countdown": "Reset time unavailable from provider.",
            "reset_is_estimate": False,
            "reset_basis": "Invalid timestamp rejected.",
            "reset_expired": False,
        }

    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo(DEFAULT_TIMEZONE)
        tz_name = DEFAULT_TIMEZONE

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    delta_s = int((parsed - ref_now).total_seconds())
    local_str = parsed.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z")
    if reset_is_estimate:
        local_str += " (estimated)"

    if delta_s <= 0:
        return {
            "reset_known": True,
            "reset_at_utc": parsed.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "reset_at_local": local_str,
            "timezone": tz_name,
            "seconds_until_reset": 0,
            "human_countdown": "Reset window reached — refresh status to verify restoration",
            "reset_is_estimate": bool(reset_is_estimate),
            "reset_basis": reset_basis,
            "reset_expired": True,
        }

    hours, rem = divmod(delta_s, 3600)
    mins, secs = divmod(rem, 60)
    if hours >= 24:
        days, hours = divmod(hours, 24)
        countdown = f"{days}d {hours}h {mins}m"
    elif hours > 0:
        countdown = f"{hours}h {mins}m {secs}s"
    else:
        countdown = f"{mins}m {secs}s"
    if reset_is_estimate:
        countdown += " (est.)"

    return {
        "reset_known": True,
        "reset_at_utc": parsed.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "reset_at_local": local_str,
        "timezone": tz_name,
        "seconds_until_reset": delta_s,
        "human_countdown": countdown,
        "reset_is_estimate": bool(reset_is_estimate),
        "reset_basis": reset_basis,
        "reset_expired": False,
    }


def _sample_cpu_utilization_pct() -> float | None:
    """Measure real Linux CPU utilization from /proc/stat jiffies (20ms delta), never fabricated."""
    stat_path = Path("/proc/stat")
    if not stat_path.is_file():
        return None
    try:
        import time as _time

        def _read_cpu_times() -> tuple[int, int] | None:
            first = stat_path.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
            parts = first.split()
            if len(parts) < 5 or parts[0] != "cpu":
                return None
            nums = [int(x) for x in parts[1:]]
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            return sum(nums), idle

        t1 = _read_cpu_times()
        if t1 is None:
            return None
        _time.sleep(0.02)
        t2 = _read_cpu_times()
        if t2 is None:
            return None
        total_d = t2[0] - t1[0]
        idle_d = t2[1] - t1[1]
        if total_d <= 0:
            return 0.0
        return round(max(0.0, min(100.0, (1.0 - (idle_d / total_d)) * 100.0)), 1)
    except Exception:
        return None


def read_local_host_resources(root_path: Path | str = "/home/fuadyahya") -> dict[str, Any]:
    """Read real local CPU, RAM, and disk metrics using stdlib only (no psutil required)."""
    cpu_count = os.cpu_count() or 1
    load_1m = None
    try:
        load_1m = round(os.getloadavg()[0], 2)
    except OSError:
        load_1m = None
    cpu_util_pct = _sample_cpu_utilization_pct()
    if cpu_util_pct is None and load_1m is not None and cpu_count > 0:
        cpu_util_pct = round(min(100.0, max(0.0, (load_1m / cpu_count) * 100.0)), 1)

    mem_total_mb = None
    mem_avail_mb = None
    mem_used_pct = None
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        vals: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split(":")
            if len(parts) == 2:
                toks = parts[1].strip().split()
                if toks and toks[0].isdigit():
                    vals[parts[0].strip()] = int(toks[0])
        if "MemTotal" in vals:
            mem_total_mb = round(vals["MemTotal"] / 1024.0, 1)
            avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
            mem_avail_mb = round(avail_kb / 1024.0, 1)
            if vals["MemTotal"] > 0:
                mem_used_pct = round((1.0 - avail_kb / vals["MemTotal"]) * 100.0, 1)

    disk_free_gb = None
    disk_total_gb = None
    disk_used_gb = None
    disk_used_pct = None
    try:
        st = os.statvfs(str(root_path))
        disk_total_gb = round((st.f_blocks * st.f_frsize) / (1024 ** 3), 2)
        disk_free_gb = round((st.f_bavail * st.f_frsize) / (1024 ** 3), 2)
        if disk_total_gb and disk_total_gb > 0 and disk_free_gb is not None:
            disk_used_gb = round(max(0.0, disk_total_gb - disk_free_gb), 2)
            disk_used_pct = round(max(0.0, min(100.0, (disk_used_gb / disk_total_gb) * 100.0)), 1)
    except OSError:
        pass

    pressure = "NORMAL"
    if (mem_avail_mb is not None and mem_avail_mb < 1200.0) or (disk_free_gb is not None and disk_free_gb < 5.0):
        pressure = "HIGH"
    elif (mem_avail_mb is not None and mem_avail_mb < 2200.0) or (load_1m is not None and load_1m > cpu_count * 0.85):
        pressure = "ELEVATED"

    return {
        "cpu_cores": cpu_count,
        "load_avg_1m": load_1m,
        "cpu_utilization_pct": cpu_util_pct,
        "ram_total_mb": mem_total_mb,
        "ram_available_mb": mem_avail_mb,
        "ram_used_pct": mem_used_pct,
        "disk_total_gb": disk_total_gb,
        "disk_used_gb": disk_used_gb,
        "disk_free_gb": disk_free_gb,
        "disk_used_pct": disk_used_pct,
        "resource_pressure": pressure,
        "max_active_renders": 1,
        "recommended_ollama_concurrency": 1 if (mem_avail_mb is not None and mem_avail_mb < 4500.0) else 2,
        "suspend_nonessential_experiments": pressure in ("ELEVATED", "HIGH"),
        "checked_at": utc_now_iso(),
    }


class GoogleResourceCenter:
    """Persistent Provider Capability Registry, Quota/Reset Monitor, Notifications & Budget Manager."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        timezone_name: str = DEFAULT_TIMEZONE,
        settings: dict[str, Any] | None = None,
        root_dir: Path | None = None,
    ) -> None:
        self.db = db
        self.timezone_name = timezone_name or DEFAULT_TIMEZONE
        self.settings = settings if isinstance(settings, dict) else {}
        if root_dir is not None:
            self.root_dir = Path(root_dir)
        else:
            db_parent = Path(db.db_path).resolve().parent
            self.root_dir = db_parent.parent if db_parent.name in ("database", "delivery") else db_parent
        self.ensure_registry_seeded()

    def _env_key_present(self, env_name: str) -> bool:
        if os.environ.get(env_name, "").strip():
            return True
        env_file = self.root_dir / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s and not s.startswith("#") and "=" in s:
                    k, v = s.split("=", 1)
                    if k.strip() == env_name and v.strip():
                        return True
        return False

    def _get_env_value(self, env_name: str) -> str:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
        env_file = self.root_dir / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if s and not s.startswith("#") and "=" in s:
                    k, v = s.split("=", 1)
                    if k.strip() == env_name:
                        return v.strip().strip('"').strip("'")
        return ""

    def ensure_registry_seeded(self) -> None:
        """Seed all 6 Google AI providers truthfully without fabricating live availability."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            for pid, meta in GOOGLE_PROVIDER_CATALOG.items():
                existing = conn.execute(
                    "SELECT provider_id FROM google_provider_state WHERE provider_id = ?;",
                    (pid,),
                ).fetchone()
                if existing:
                    continue
                conn_state, avail, billing, q_source = self._initial_honest_state(pid)
                conn.execute(
                    """
                    INSERT INTO google_provider_state (
                        provider_id, product_name, integration_type, connection_status,
                        availability, quota_state, quota_source, usage_count, usage_tokens,
                        quota_limit, remaining_quota, quota_unit, quota_period,
                        reset_at_utc, reset_is_estimate, reset_basis,
                        rate_limit_status, billing_status, estimated_cost_usd,
                        budget_config_json, capabilities_json, models_json,
                        commercial_notes, limitations_json, fallback_behavior,
                        last_verified_at, last_refresh_at, last_error, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, NULL, NULL, ?, ?, NULL, 0, NULL,
                              'UNKNOWN', ?, 0.0, ?, ?, '[]', ?, ?, ?, NULL, ?, NULL, ?);
                    """,
                    (
                        pid,
                        meta["product_name"],
                        meta["integration_type"],
                        conn_state,
                        avail,
                        "UNKNOWN",
                        q_source,
                        meta["quota_unit"],
                        meta["quota_period"],
                        billing,
                        json.dumps({
                            "paid_api_authorized": False,
                            "monthly_usd_cap": 0.0,
                            "daily_request_cap": None,
                            "alert_threshold_pct": 20.0,
                            "auto_purchase_credits": False,
                        }),
                        json.dumps(meta["capabilities"]),
                        meta["commercial_notes"],
                        json.dumps(meta["limitations"]),
                        meta["fallback_behavior"],
                        now,
                        now,
                    ),
                )

    def _initial_honest_state(self, provider_id: str) -> tuple[str, str, str, str]:
        if provider_id in ("gemini", "ai_studio"):
            has_key = self._env_key_present("GEMINI_API_KEY") or self._env_key_present("GOOGLE_API_KEY")
            if has_key:
                return ("LIMITED", "LIMITED", "FREE_TIER_ASSUMED", "LOCAL_MEASURED")
            return ("AUTH_REQUIRED", "UNAVAILABLE", "UNKNOWN", "UNKNOWN")
        if provider_id == "jules":
            has_key = self._env_key_present("JULES_API_KEY")
            if has_key:
                return ("LIMITED", "LIMITED", "UNKNOWN", "LOCAL_MEASURED")
            return ("AUTH_REQUIRED", "UNAVAILABLE", "UNKNOWN", "UNKNOWN")
        if provider_id == "flow_veo":
            return ("AVAILABLE", "LIMITED", "BILLING_REQUIRED_FOR_VEO_API", "UNKNOWN")
        if provider_id in ("notebooklm", "colab"):
            return ("AVAILABLE", "LIMITED", "CONSUMER_WEB_ONLY", "UNKNOWN")
        return ("UNKNOWN", "UNKNOWN", "UNKNOWN", "UNKNOWN")

    def refresh_provider(self, provider_id: str, *, live_probe: bool = True) -> dict[str, Any]:
        """Refresh a provider's real status, credentials check, and live endpoint probe when authorized."""
        if provider_id not in GOOGLE_PROVIDER_CATALOG:
            raise KeyError(f"Unknown Google provider: {provider_id}")
        now = utc_now_iso()

        if provider_id in ("gemini", "ai_studio"):
            api_key = self._get_env_value("GEMINI_API_KEY") or self._get_env_value("GOOGLE_API_KEY")
            if not api_key:
                self._update_state(
                    provider_id,
                    connection_status="AUTH_REQUIRED",
                    availability="UNAVAILABLE",
                    quota_state="UNKNOWN",
                    last_refresh_at=now,
                    last_error="GEMINI_API_KEY is not configured in .env or environment.",
                )
                self.emit_notification(
                    provider_id=provider_id,
                    capability="scientific_review" if provider_id == "gemini" else "model_evaluation",
                    notification_type="AUTH_REQUIRED",
                    severity="warning",
                    reason="GEMINI_API_KEY is missing. Official Gemini Developer API cannot be reached.",
                    recommended_action="Set GEMINI_API_KEY in .env (from https://aistudio.google.com/apikey) and click Refresh Status.",
                )
                return self.get_provider(provider_id)

            if live_probe:
                base_url = (
                    os.environ.get("GEMINI_BASE_URL", "").strip()
                    or ((self.settings.get("llm") or {}).get("gemini") or {}).get(
                        "base_url", "https://generativelanguage.googleapis.com/v1beta"
                    )
                )
                url = f"{base_url.rstrip('/')}/models"
                req = urllib.request.Request(
                    url,
                    headers={"x-goog-api-key": api_key, "Accept": "application/json"},
                )
                try:
                    with urllib.request.urlopen(req, timeout=10.0) as resp:
                        body = json.loads(resp.read().decode("utf-8"))
                        models = [
                            str(m.get("name", "")).replace("models/", "")
                            for m in (body.get("models") or [])
                            if isinstance(m, dict) and m.get("name")
                        ]
                        self._update_state(
                            provider_id,
                            connection_status="AVAILABLE",
                            availability="AVAILABLE",
                            quota_state="AVAILABLE",
                            quota_source="LOCAL_MEASURED",
                            rate_limit_status="OK",
                            models_json=json.dumps(models[:30]),
                            last_verified_at=now,
                            last_refresh_at=now,
                            last_error=None,
                        )
                        self.resolve_notifications(provider_id, notification_types=("AUTH_REQUIRED", "PROVIDER_UNAVAILABLE", "QUOTA_EXHAUSTED"))
                except urllib.error.HTTPError as exc:
                    self._handle_http_error(provider_id, exc.code, str(exc.reason or exc), now)
                except Exception as exc:
                    self._update_state(
                        provider_id,
                        connection_status="DEGRADED",
                        availability="UNAVAILABLE",
                        last_refresh_at=now,
                        last_error=f"Network probe failed: {str(exc)[:240]}",
                    )
                    self.emit_notification(
                        provider_id=provider_id,
                        capability="scientific_review",
                        notification_type="PROVIDER_UNAVAILABLE",
                        severity="warning",
                        reason=f"Could not reach Gemini API: {str(exc)[:200]}",
                        recommended_action="Check internet connectivity and retry Refresh Status.",
                    )
            return self.get_provider(provider_id)

        if provider_id == "jules":
            jules_key = self._get_env_value("JULES_API_KEY")
            cli_path = shutil.which("jules")
            if not jules_key:
                self._update_state(
                    provider_id,
                    connection_status="AUTH_REQUIRED",
                    availability="UNAVAILABLE",
                    last_refresh_at=now,
                    last_error=(
                        "JULES_API_KEY is not configured in .env or environment."
                        + (f" (CLI found at {cli_path})" if cli_path else " (Official CLI @google/jules not installed)")
                    ),
                )
                return self.get_provider(provider_id)
            if live_probe:
                req = urllib.request.Request(
                    "https://jules.googleapis.com/v1alpha/sessions",
                    headers={"x-goog-api-key": jules_key, "Accept": "application/json"},
                )
                try:
                    with urllib.request.urlopen(req, timeout=10.0) as resp:
                        _ = resp.read()
                        self._update_state(
                            provider_id,
                            connection_status="AVAILABLE",
                            availability="AVAILABLE",
                            quota_state="AVAILABLE",
                            quota_source="LOCAL_MEASURED",
                            last_verified_at=now,
                            last_refresh_at=now,
                            last_error=None,
                        )
                        self.resolve_notifications(provider_id, notification_types=("AUTH_REQUIRED", "PROVIDER_UNAVAILABLE"))
                except urllib.error.HTTPError as exc:
                    self._handle_http_error(provider_id, exc.code, str(exc.reason or exc), now)
                except Exception as exc:
                    self._update_state(
                        provider_id,
                        connection_status="DEGRADED",
                        availability="UNAVAILABLE",
                        last_refresh_at=now,
                        last_error=f"Jules API probe failed: {str(exc)[:240]}",
                    )
            return self.get_provider(provider_id)

        # User-assisted / import-export providers (Flow/Veo, NotebookLM, Colab)
        if provider_id == "flow_veo":
            cur = self.get_provider(provider_id)
            budget = cur.get("budget_config") or {}
            paid_ok = bool(budget.get("paid_api_authorized")) and (
                self._env_key_present("GEMINI_API_KEY") or self._env_key_present("GOOGLE_API_KEY")
            )
            self._update_state(
                provider_id,
                connection_status="AVAILABLE",
                availability="AVAILABLE" if paid_ok else "LIMITED",
                billing_status="PAID_AUTHORIZED" if paid_ok else "BILLING_REQUIRED_FOR_VEO_API",
                last_refresh_at=now,
                last_error=None,
            )
            return self.get_provider(provider_id)

        # NotebookLM and Colab supported import/export workbenches
        self._update_state(
            provider_id,
            connection_status="AVAILABLE",
            availability="LIMITED",
            last_refresh_at=now,
            last_error=None,
        )
        return self.get_provider(provider_id)

    def _handle_http_error(
        self,
        provider_id: str,
        http_code: int,
        message: str,
        now: str,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        """Strictly separate AUTH_REQUIRED (401/403), BILLING_REQUIRED (402/403 billing),
        and EXHAUSTED/LIMITED (429) — never conflate auth failure with quota exhaustion."""
        low = message.lower()
        if http_code == 401 or (http_code == 403 and "billing" not in low and "quota" not in low):
            self._update_state(
                provider_id,
                connection_status="AUTH_REQUIRED",
                availability="UNAVAILABLE",
                quota_state="AUTH_REQUIRED",
                rate_limit_status="AUTH_ERROR",
                last_refresh_at=now,
                last_error=f"HTTP {http_code}: Authentication failed ({message[:200]})",
            )
            self.emit_notification(
                provider_id=provider_id,
                capability="api_access",
                notification_type="AUTH_EXPIRED",
                severity="error",
                reason=f"Provider returned HTTP {http_code} authentication error.",
                recommended_action="Verify or regenerate your official API key and update .env.",
            )
        elif http_code == 402 or "billing" in low:
            self._update_state(
                provider_id,
                connection_status="BILLING_REQUIRED",
                availability="UNAVAILABLE",
                quota_state="BILLING_REQUIRED",
                billing_status="BILLING_REQUIRED",
                last_refresh_at=now,
                last_error=f"HTTP {http_code}: Paid API billing required ({message[:200]})",
            )
            self.emit_notification(
                provider_id=provider_id,
                capability="api_access",
                notification_type="BILLING_REQUIRED",
                severity="warning",
                reason=f"Provider requires paid API billing ({message[:160]}).",
                recommended_action="TerraMind will never activate paid billing automatically. Explicitly authorize a budget or use local fallback.",
            )
        elif http_code == 429 or "quota" in low or "rate limit" in low or "resource_exhausted" in low:
            reset_utc = None
            is_est = False
            basis = None
            if retry_after_seconds and retry_after_seconds > 0:
                reset_utc = (datetime.now(timezone.utc) + timedelta(seconds=retry_after_seconds)).isoformat(timespec="seconds")
                is_est = False
                basis = "Provider Retry-After header"
            self._update_state(
                provider_id,
                connection_status="EXHAUSTED",
                availability="UNAVAILABLE",
                quota_state="EXHAUSTED",
                remaining_quota=0.0,
                rate_limit_status="RATE_LIMITED",
                reset_at_utc=reset_utc,
                reset_is_estimate=1 if is_est else 0,
                reset_basis=basis,
                last_refresh_at=now,
                last_error=f"HTTP {http_code}: Quota or rate limit exhausted ({message[:200]})",
            )
            self.emit_notification(
                provider_id=provider_id,
                capability="api_access",
                notification_type="QUOTA_EXHAUSTED",
                severity="error",
                reason=f"Quota or rate limit exhausted (HTTP {http_code}).",
                expected_reset_utc=reset_utc,
                recommended_action=(
                    "Wait until reset window and refresh status, or configure an authorized paid budget."
                ),
            )
        else:
            self._update_state(
                provider_id,
                connection_status="DEGRADED",
                availability="DEGRADED",
                quota_state="DEGRADED",
                last_refresh_at=now,
                last_error=f"HTTP {http_code}: {message[:200]}",
            )
            self.emit_notification(
                provider_id=provider_id,
                capability="api_access",
                notification_type="PROVIDER_DEGRADED",
                severity="warning",
                reason=f"Provider returned HTTP {http_code}.",
                recommended_action="Retry after transient outage; independent local workflows continue.",
            )

    def record_usage(
        self,
        provider_id: str,
        *,
        requests_delta: float = 1.0,
        tokens_delta: int = 0,
        estimated_cost_usd_delta: float = 0.0,
        provider_reported_remaining: float | None = None,
        provider_reported_limit: float | None = None,
        reset_at_utc: str | None = None,
        reset_is_estimate: bool = False,
        reset_basis: str | None = None,
        quota_source: str = "LOCAL_MEASURED",
        affected_jobs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Record real local usage or provider-reported quota headers and evaluate alert thresholds."""
        if provider_id not in GOOGLE_PROVIDER_CATALOG:
            raise KeyError(f"Unknown provider: {provider_id}")
        cur = self.get_provider(provider_id)
        now = utc_now_iso()

        new_usage = round(float(cur["usage_count"] or 0.0) + float(requests_delta), 4)
        new_tokens = int(cur["usage_tokens"] or 0) + int(tokens_delta)
        new_cost = round(float(cur["estimated_cost_usd"] or 0.0) + float(estimated_cost_usd_delta), 6)

        limit = provider_reported_limit if provider_reported_limit is not None else cur.get("quota_limit")
        if provider_reported_remaining is not None:
            remaining = max(0.0, float(provider_reported_remaining))
            eff_source = quota_source if quota_source in QUOTA_DATA_SOURCES else "OFFICIAL_RATE_LIMIT_HEADERS"
        elif limit is not None:
            remaining = max(0.0, round(float(limit) - new_usage, 4))
            eff_source = cur.get("quota_source") or "LOCAL_MEASURED"
            if eff_source == "UNKNOWN":
                eff_source = "LOCAL_MEASURED"
        else:
            remaining = None
            eff_source = quota_source if quota_source in QUOTA_DATA_SOURCES else "LOCAL_MEASURED"

        q_state = "AVAILABLE"
        conn_status = cur["connection_status"]
        avail = cur["availability"]
        budget = cur.get("budget_config") or {}
        threshold_pct = float(budget.get("alert_threshold_pct") or 20.0)

        if remaining is not None and limit and float(limit) > 0:
            pct_left = (remaining / float(limit)) * 100.0
            if remaining <= 0:
                q_state = "EXHAUSTED"
                conn_status = "EXHAUSTED"
                avail = "UNAVAILABLE"
                self.emit_notification(
                    provider_id=provider_id,
                    capability="quota",
                    notification_type="QUOTA_EXHAUSTED",
                    severity="error",
                    reason=f"Remaining quota reached 0 of {limit} {cur['quota_unit']}.",
                    expected_reset_utc=reset_at_utc or cur.get("reset_at_utc"),
                    recommended_action="Wait for quota reset or adjust authorized budget.",
                    affected_jobs=affected_jobs,
                )
            elif pct_left <= threshold_pct:
                q_state = "LIMITED"
                self.emit_notification(
                    provider_id=provider_id,
                    capability="quota",
                    notification_type="QUOTA_LOW",
                    severity="warning",
                    reason=f"Remaining quota is low ({remaining:.1f}/{limit} {cur['quota_unit']}, {pct_left:.1f}% left).",
                    expected_reset_utc=reset_at_utc or cur.get("reset_at_utc"),
                    recommended_action="Prioritize mandatory scientific reviews over optional benchmarks.",
                    affected_jobs=affected_jobs,
                )
            else:
                if cur.get("quota_state") in ("EXHAUSTED", "RESET_PENDING"):
                    self.resolve_notifications(provider_id, notification_types=("QUOTA_EXHAUSTED", "QUOTA_LOW"))
                    self.emit_notification(
                        provider_id=provider_id,
                        capability="quota",
                        notification_type="QUOTA_RESTORED",
                        severity="info",
                        reason=f"Quota verified restored ({remaining:.1f}/{limit} {cur['quota_unit']}).",
                        recommended_action="Paused jobs awaiting this provider can now resume.",
                        affected_jobs=affected_jobs,
                    )

        updates: dict[str, Any] = {
            "usage_count": new_usage,
            "usage_tokens": new_tokens,
            "estimated_cost_usd": new_cost,
            "quota_limit": limit,
            "remaining_quota": remaining,
            "quota_state": q_state,
            "quota_source": eff_source,
            "connection_status": conn_status,
            "availability": avail,
            "last_refresh_at": now,
        }
        if reset_at_utc is not None:
            updates["reset_at_utc"] = reset_at_utc
            updates["reset_is_estimate"] = 1 if reset_is_estimate else 0
            updates["reset_basis"] = reset_basis
        self._update_state(provider_id, **updates)
        return self.get_provider(provider_id)

    def configure_budget(
        self,
        provider_id: str,
        *,
        user_quota_limit: float | None = None,
        quota_unit: str | None = None,
        quota_period: str | None = None,
        reset_at_utc: str | None = None,
        reset_is_estimate: bool = True,
        reset_basis: str | None = None,
        paid_api_authorized: bool = False,
        monthly_usd_cap: float = 0.0,
        alert_threshold_pct: float = 20.0,
    ) -> dict[str, Any]:
        """Allow explicit user-configured limits/budgets with transparent USER_CONFIGURED labeling."""
        if provider_id not in GOOGLE_PROVIDER_CATALOG:
            raise KeyError(f"Unknown provider: {provider_id}")
        cur = self.get_provider(provider_id)
        if monthly_usd_cap < 0:
            raise ValueError("monthly_usd_cap must be >= 0.")
        if paid_api_authorized and monthly_usd_cap <= 0:
            raise ValueError("Paid API authorization requires an explicit monthly_usd_cap > 0.")

        budget = {
            "paid_api_authorized": bool(paid_api_authorized),
            "monthly_usd_cap": round(float(monthly_usd_cap), 2),
            "alert_threshold_pct": max(1.0, min(90.0, float(alert_threshold_pct))),
            "auto_purchase_credits": False,  # Hard invariant: NEVER automatic
        }
        updates: dict[str, Any] = {
            "budget_config_json": json.dumps(budget),
            "last_refresh_at": utc_now_iso(),
        }
        if user_quota_limit is not None:
            if user_quota_limit <= 0:
                raise ValueError("user_quota_limit must be > 0.")
            updates["quota_limit"] = float(user_quota_limit)
            updates["remaining_quota"] = max(0.0, round(float(user_quota_limit) - float(cur["usage_count"] or 0.0), 4))
            updates["quota_source"] = "USER_CONFIGURED"
        if quota_unit:
            updates["quota_unit"] = str(quota_unit).strip()
        if quota_period:
            updates["quota_period"] = str(quota_period).strip()
        if reset_at_utc is not None:
            updates["reset_at_utc"] = reset_at_utc
            updates["reset_is_estimate"] = 1 if reset_is_estimate else 0
            updates["reset_basis"] = reset_basis or "User-configured quota reset schedule"
        self._update_state(provider_id, **updates)
        return self.get_provider(provider_id)

    def record_error_status(
        self,
        provider_id: str,
        *,
        http_code: int | None = None,
        error_message: str = "",
        retry_after_seconds: int | None = None,
        affected_jobs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update provider state & emit persistent notification after a real API call failure."""
        now = utc_now_iso()
        if http_code is not None:
            self._handle_http_error(
                provider_id, http_code, error_message, now, retry_after_seconds=retry_after_seconds
            )
            if affected_jobs:
                self._attach_jobs_to_latest_notification(provider_id, affected_jobs)
        else:
            self._update_state(
                provider_id,
                connection_status="DEGRADED",
                availability="DEGRADED",
                quota_state="DEGRADED",
                last_refresh_at=now,
                last_error=error_message[:240],
            )
            self.emit_notification(
                provider_id=provider_id,
                capability="api_access",
                notification_type="PROVIDER_DEGRADED",
                severity="warning",
                reason=error_message[:200] or "Transient provider failure.",
                recommended_action="Bounded retry scheduled; verify connectivity if error persists.",
                affected_jobs=affected_jobs,
            )
        return self.get_provider(provider_id)

    def _attach_jobs_to_latest_notification(self, provider_id: str, jobs: list[str]) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT notification_id, affected_jobs_json FROM provider_notifications "
                "WHERE provider_id = ? AND status = 'ACTIVE' ORDER BY detected_at DESC LIMIT 1;",
                (provider_id,),
            ).fetchone()
            if row:
                existing = json.loads(row["affected_jobs_json"] or "[]")
                merged = sorted(set(existing) | set(str(j) for j in jobs if j))
                conn.execute(
                    "UPDATE provider_notifications SET affected_jobs_json = ? WHERE notification_id = ?;",
                    (json.dumps(merged), row["notification_id"]),
                )

    _ALLOWED_PROVIDER_STATE_COLS: frozenset[str] = frozenset({
        "product_name", "integration_type", "connection_status", "availability",
        "quota_state", "quota_source", "usage_count", "usage_tokens",
        "quota_limit", "remaining_quota", "quota_unit", "quota_period",
        "reset_at_utc", "reset_is_estimate", "reset_basis", "rate_limit_status",
        "billing_status", "estimated_cost_usd", "budget_config_json",
        "capabilities_json", "models_json", "commercial_notes",
        "limitations_json", "fallback_behavior", "last_verified_at",
        "last_refresh_at", "last_error", "updated_at",
    })

    def _update_state(self, provider_id: str, **fields: Any) -> None:
        fields["updated_at"] = utc_now_iso()
        invalid = set(fields) - self._ALLOWED_PROVIDER_STATE_COLS
        if invalid:
            raise ValueError(f"Invalid google_provider_state column(s): {sorted(invalid)}")
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [provider_id]
        with self.db.transaction() as conn:
            conn.execute(f"UPDATE google_provider_state SET {cols} WHERE provider_id = ?;", vals)

    def get_provider(self, provider_id: str, *, now_utc: datetime | None = None) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM google_provider_state WHERE provider_id = ?;",
                (provider_id,),
            ).fetchone()
        if not row:
            raise KeyError(f"Unknown provider: {provider_id}")
        d = dict(row)
        meta = GOOGLE_PROVIDER_CATALOG.get(provider_id, {})
        reset_info = format_reset_display(
            d.get("reset_at_utc"),
            tz_name=self.timezone_name,
            reset_is_estimate=bool(d.get("reset_is_estimate")),
            reset_basis=d.get("reset_basis"),
            now_utc=now_utc,
        )
        # If an EXHAUSTED provider's known reset window has elapsed, honestly transition display to RESET_PENDING
        eff_state = d["connection_status"]
        if eff_state == "EXHAUSTED" and reset_info["reset_expired"]:
            eff_state = "RESET_PENDING"

        return {
            "provider_id": d["provider_id"],
            "product_name": d["product_name"],
            "official_url": meta.get("official_url"),
            "integration_type": d["integration_type"],
            "auth_requirements": meta.get("auth_requirements"),
            "connection_status": eff_state,
            "availability": d["availability"],
            "quota_state": "RESET_PENDING" if (d["quota_state"] == "EXHAUSTED" and reset_info["reset_expired"]) else d["quota_state"],
            "quota_source": d["quota_source"],
            "usage_count": d["usage_count"],
            "usage_tokens": d["usage_tokens"],
            "quota_limit": d["quota_limit"],
            "remaining_quota": d["remaining_quota"],
            "quota_unit": d["quota_unit"],
            "quota_period": d["quota_period"],
            "reset": reset_info,
            "rate_limit_status": d["rate_limit_status"],
            "billing_status": d["billing_status"],
            "estimated_cost_usd": d["estimated_cost_usd"],
            "budget_config": json.loads(d.get("budget_config_json") or "{}"),
            "capabilities": json.loads(d.get("capabilities_json") or "[]"),
            "models": json.loads(d.get("models_json") or "[]"),
            "commercial_notes": d.get("commercial_notes"),
            "limitations": json.loads(d.get("limitations_json") or "[]"),
            "fallback_behavior": d.get("fallback_behavior"),
            "last_verified_at": d.get("last_verified_at"),
            "last_refresh_at": d.get("last_refresh_at"),
            "last_error": d.get("last_error"),
            "data_freshness": "LIVE_VERIFIED" if d.get("last_verified_at") else "LOCAL_STATE_ONLY",
        }

    def list_providers(self, *, now_utc: datetime | None = None) -> list[dict[str, Any]]:
        order = ("gemini", "ai_studio", "flow_veo", "notebooklm", "jules", "colab")
        return [self.get_provider(pid, now_utc=now_utc) for pid in order]

    def evaluate_fallback(self, capability: str) -> dict[str, Any]:
        """Capability-aware fallback resolution (NEVER silently bypasses mandatory Gemini review)."""
        cap = str(capability or "").strip().lower()
        if cap in ("scientific_review", "gemini_review", "gemini"):
            p = self.get_provider("gemini")
            if p["connection_status"] in ("AVAILABLE", "LIMITED"):
                return {"capability": cap, "provider": "gemini", "action": "USE_PRIMARY", "bypass_allowed": False}
            return {
                "capability": cap,
                "provider": "gemini",
                "action": "PAUSE_WAITING_FOR_GEMINI_REVIEW",
                "bypass_allowed": False,
                "reason": f"Mandatory Gemini scientific review unavailable ({p['connection_status']}). Never silently bypassed.",
            }
        if cap in ("visual_generation", "flow_veo"):
            return {
                "capability": cap,
                "provider": "water_4_0",
                "action": "FALLBACK_WATER_4_0",
                "bypass_allowed": True,
                "reason": "Water 4.0 Cinematic 2D is the primary deterministic visual renderer; Flow/Veo is optional.",
            }
        if cap in ("research_dossier", "notebooklm"):
            return {
                "capability": cap,
                "provider": "local_researcher",
                "action": "FALLBACK_LOCAL_RESEARCHER",
                "bypass_allowed": True,
                "reason": "Built-in OpenAlex/Crossref Researcher and local Evidence DB remain fully operational.",
            }
        if cap in ("engineering_review", "jules"):
            p = self.get_provider("jules")
            if p["connection_status"] == "AVAILABLE":
                return {"capability": cap, "provider": "jules", "action": "USE_PRIMARY", "bypass_allowed": True}
            return {
                "capability": cap,
                "provider": "local_pytest_suite",
                "action": "FALLBACK_LOCAL_TESTS",
                "bypass_allowed": True,
                "reason": "Local pytest regression and protected-invariant checks remain active.",
            }
        if cap in ("experimental_compute", "colab"):
            return {
                "capability": cap,
                "provider": "local_deferred",
                "action": "DEFER_OR_LOCAL_CPU",
                "bypass_allowed": True,
                "reason": "Colab is optional experimental compute; local production never depends on Colab.",
            }
        return {"capability": cap, "provider": "unknown", "action": "REVIEW_REQUIRED", "bypass_allowed": False}

    # --- Persistent Notifications ---

    def emit_notification(
        self,
        *,
        provider_id: str,
        capability: str,
        notification_type: str,
        severity: str,
        reason: str,
        recommended_action: str,
        expected_reset_utc: str | None = None,
        affected_jobs: list[str] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        digest = hashlib.sha1(f"{provider_id}:{notification_type}:{capability}".encode("utf-8")).hexdigest()[:12]
        nid = f"ntf_{digest}"
        jobs = sorted(set(str(j) for j in (affected_jobs or []) if j))
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT notification_id, affected_jobs_json FROM provider_notifications WHERE notification_id = ?;",
                (nid,),
            ).fetchone()
            if existing:
                old_jobs = json.loads(existing["affected_jobs_json"] or "[]")
                merged = sorted(set(old_jobs) | set(jobs))
                conn.execute(
                    """
                    UPDATE provider_notifications
                    SET status = 'ACTIVE', severity = ?, reason = ?, detected_at = ?,
                        expected_reset_utc = ?, recommended_action = ?, affected_jobs_json = ?,
                        resolved_at = NULL
                    WHERE notification_id = ?;
                    """,
                    (severity, reason, now, expected_reset_utc, recommended_action, json.dumps(merged), nid),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO provider_notifications (
                        notification_id, provider_id, capability, notification_type, severity,
                        status, reason, detected_at, expected_reset_utc, recommended_action,
                        affected_jobs_json
                    ) VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?);
                    """,
                    (nid, provider_id, capability, notification_type, severity, reason, now, expected_reset_utc, recommended_action, json.dumps(jobs)),
                )
        return self.list_notifications(provider_id=provider_id, include_resolved=True)[0]

    def acknowledge_notification(self, notification_id: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE provider_notifications SET status = 'ACKNOWLEDGED', acknowledged_at = ? WHERE notification_id = ?;",
                (utc_now_iso(), notification_id),
            )
            return cur.rowcount > 0

    def resolve_notifications(
        self,
        provider_id: str,
        *,
        notification_types: tuple[str, ...] | None = None,
    ) -> int:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            if notification_types:
                placeholders = ",".join("?" for _ in notification_types)
                cur = conn.execute(
                    f"UPDATE provider_notifications SET status = 'RESOLVED', resolved_at = ? "
                    f"WHERE provider_id = ? AND status != 'RESOLVED' AND notification_type IN ({placeholders});",
                    [now, provider_id, *notification_types],
                )
            else:
                cur = conn.execute(
                    "UPDATE provider_notifications SET status = 'RESOLVED', resolved_at = ? "
                    "WHERE provider_id = ? AND status != 'RESOLVED';",
                    (now, provider_id),
                )
            return cur.rowcount

    def list_notifications(
        self,
        *,
        provider_id: str | None = None,
        include_resolved: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if provider_id:
            clauses.append("provider_id = ?")
            params.append(provider_id)
        if not include_resolved:
            clauses.append("status != 'RESOLVED'")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"SELECT * FROM provider_notifications {where} ORDER BY detected_at DESC LIMIT ?;",
                params,
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["affected_jobs"] = json.loads(d.pop("affected_jobs_json", "[]") or "[]")
            d["expected_reset"] = format_reset_display(d.get("expected_reset_utc"), tz_name=self.timezone_name)
            out.append(d)
        return out

    def get_dashboard_summary(self, *, refresh_local: bool = False) -> dict[str, Any]:
        if refresh_local:
            for pid in GOOGLE_PROVIDER_CATALOG:
                self.refresh_provider(pid, live_probe=False)
        providers = self.list_providers()
        notifications = self.list_notifications(include_resolved=False)
        host = read_local_host_resources(self.root_dir)
        return {
            "timezone": self.timezone_name,
            "providers": providers,
            "notifications": notifications,
            "active_notification_count": len(notifications),
            "host_resources": host,
            "policy": {
                "auto_purchase_credits": False,
                "auto_enable_paid_billing": False,
                "mandatory_gemini_review_bypass_allowed": False,
            },
            "refreshed_at": utc_now_iso(),
        }
