"""Official Google Veo 3.1 Video Generation Adapter & Durable Scene Orchestrator.

Implements ONLY officially documented Google Veo API surfaces:
  1. Vertex AI REST (`predictLongRunning` + `fetchPredictOperation`)
     https://{location}-aiplatform.googleapis.com/v1/projects/{project}/locations/{location}/publishers/google/models/{model}:predictLongRunning
  2. Gemini Developer API REST (`predictLongRunning` + `operations/{id}`)
     https://generativelanguage.googleapis.com/v1beta/models/{model}:predictLongRunning

Design guarantees (Section 7 & Section 15):
  - Zero unofficial Flow web-UI scraping, browser automation, or invented REST endpoints.
  - Zero fabricated API responses; live readiness reports exact auth/budget blocks honestly.
  - Explicit budget ceiling (`TERRAMIND_VIDEO_MAX_COST_USD`) & paid billing authorization gate
    checked strictly BEFORE any billable HTTP request is dispatched.
  - Durable 10-state machine persisted atomically to `<job_dir>/scene_generation_state.json`:
      PENDING -> PREPARING_ASSETS -> SUBMITTED -> GENERATING -> DOWNLOADING
      -> VALIDATING -> APPROVED | REJECTED | RETRY_PENDING | FAILED
  - Resumable operations: preserves `operation_name` and already-APPROVED clips so retries
    or process restarts never create accidental duplicate paid generation requests.
  - Fail-closed production rule: when `TERRAMIND_VIDEO_PROVIDER=google_veo` is active and a
    scene fails after bounded retries, preserves diagnostics & completed clips and marks the
    episode incomplete instead of silently falling back to a generic geometric diagram.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

# ---------------------------------------------------------------------------
# Official Veo 3.1 Model Registry, Constraints & Pricing Reference
# ---------------------------------------------------------------------------

VEO_MODELS: dict[str, dict[str, Any]] = {
    "gemini-omni-1.2-flash": {
        "model_id": "gemini-omni-1.2-flash",
        "surface": "gemini_api",
        "tier": "standard_production",
        "supported_durations": (3, 4, 6, 8, 10, 12, 15),
        "reference_image_required_duration": 8,
        "max_reference_images": 3,
        "supports_reference_images": True,
        "supports_last_frame": True,
        "supported_aspect_ratios": ("9:16", "16:9"),
        "supported_resolutions": ("720p", "1080p"),
        "fps": 24,
        "usd_per_second_video_only": 0.10,
        "usd_per_second_with_audio": 0.15,
    },
    "veo-3.1-generate-001": {
        "model_id": "veo-3.1-generate-001",
        "surface": "vertex_ai",
        "tier": "standard_production",
        "supported_durations": (4, 6, 8),
        "reference_image_required_duration": 8,
        "max_reference_images": 3,
        "supports_reference_images": True,
        "supports_last_frame": True,
        "supported_aspect_ratios": ("9:16", "16:9"),
        "supported_resolutions": ("720p", "1080p", "4k"),
        "fps": 24,
        "usd_per_second_video_only": 0.20,
        "usd_per_second_with_audio": 0.40,
    },
    "veo-3.1-fast-generate-001": {
        "model_id": "veo-3.1-fast-generate-001",
        "surface": "vertex_ai",
        "tier": "fast_preview",
        "supported_durations": (4, 6, 8),
        "reference_image_required_duration": 8,
        "max_reference_images": 3,
        "supports_reference_images": True,
        "supports_last_frame": True,
        "supported_aspect_ratios": ("9:16", "16:9"),
        "supported_resolutions": ("720p", "1080p"),
        "fps": 24,
        "usd_per_second_video_only": 0.10,
        "usd_per_second_with_audio": 0.15,
    },
    "veo-3.1-generate-preview": {
        "model_id": "veo-3.1-generate-preview",
        "surface": "gemini_api",
        "tier": "standard_production",
        "supported_durations": (4, 6, 8),
        "reference_image_required_duration": 8,
        "max_reference_images": 3,
        "supports_reference_images": True,
        "supports_last_frame": True,
        "supported_aspect_ratios": ("9:16", "16:9"),
        "supported_resolutions": ("720p", "1080p"),
        "fps": 24,
        "usd_per_second_video_only": 0.20,
        "usd_per_second_with_audio": 0.40,
    },
    "veo-3.1-fast-generate-preview": {
        "model_id": "veo-3.1-fast-generate-preview",
        "surface": "gemini_api",
        "tier": "fast_preview",
        "supported_durations": (4, 6, 8),
        "reference_image_required_duration": 8,
        "max_reference_images": 3,
        "supports_reference_images": True,
        "supports_last_frame": False,
        "supported_aspect_ratios": ("9:16", "16:9"),
        "supported_resolutions": ("720p", "1080p"),
        "fps": 24,
        "usd_per_second_video_only": 0.10,
        "usd_per_second_with_audio": 0.15,
    },
}

SCENE_STATES: tuple[str, ...] = (
    "PENDING",
    "PREPARING_ASSETS",
    "SUBMITTED",
    "GENERATING",
    "DOWNLOADING",
    "VALIDATING",
    "APPROVED",
    "REJECTED",
    "RETRY_PENDING",
    "FAILED",
)

STATE_FILENAME = "scene_generation_state.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_write_json(path: Path, data: dict[str, Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def _mime_for_path(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    return "image/png"


# ---------------------------------------------------------------------------
# Configuration & Cost Calculation
# ---------------------------------------------------------------------------

@dataclass
class VeoConfig:
    provider: str = "atlas_local"
    model: str = "veo-3.1-generate-001"
    preview_model: str = "veo-3.1-fast-generate-001"
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    google_application_credentials: str = ""
    access_token: str = ""
    gemini_api_key: str = ""
    output_bucket: str = ""
    max_cost_usd: float = 0.0
    paid_api_authorized: bool = False
    aspect_ratio: str = "9:16"
    resolution: str = "720p"
    generate_audio: bool = False
    max_retries: int = 3
    base_backoff_seconds: float = 5.0
    poll_interval_seconds: float = 10.0
    max_poll_attempts: int = 60
    timeout_seconds: float = 60.0

    @classmethod
    def from_env(
        cls,
        *,
        settings: dict[str, Any] | None = None,
        resource_center: Any | None = None,
    ) -> "VeoConfig":
        cfg = (settings or {}).get("video_generation") if isinstance(settings, dict) else {}
        cfg = cfg if isinstance(cfg, dict) else {}

        def _env(key: str, default: str = "") -> str:
            val = os.environ.get(key, "").strip()
            if val:
                return val
            if resource_center is not None and hasattr(resource_center, "_get_env_value"):
                try:
                    rv = str(resource_center._get_env_value(key) or "").strip()
                    if rv:
                        return rv
                except Exception:
                    pass
            return default

        paid_ok = _env("TERRAMIND_VEO_PAID_AUTHORIZED", "").lower() in {"1", "true", "yes"}
        if resource_center is not None:
            try:
                for pid in ("flow_veo", "ai_studio"):
                    pstate = resource_center.get_provider(pid)
                    if bool((pstate.get("budget_config") or {}).get("paid_api_authorized")):
                        paid_ok = True
                        break
            except Exception:
                pass

        raw_budget = _env("TERRAMIND_VIDEO_MAX_COST_USD", str(cfg.get("max_cost_usd", 0.0)))
        try:
            max_cost = max(0.0, float(raw_budget))
        except ValueError:
            max_cost = 0.0

        return cls(
            provider=_env("TERRAMIND_VIDEO_PROVIDER", str(cfg.get("provider") or "atlas_local")).lower(),
            model=_env("TERRAMIND_VIDEO_MODEL", str(cfg.get("model") or "veo-3.1-generate-001")),
            preview_model=_env("TERRAMIND_VIDEO_PREVIEW_MODEL", str(cfg.get("preview_model") or "veo-3.1-fast-generate-001")),
            google_cloud_project=_env("GOOGLE_CLOUD_PROJECT", ""),
            google_cloud_location=_env("GOOGLE_CLOUD_LOCATION", "us-central1"),
            google_application_credentials=_env("GOOGLE_APPLICATION_CREDENTIALS", ""),
            access_token=_env("GOOGLE_CLOUD_ACCESS_TOKEN", ""),
            gemini_api_key=_env("GEMINI_API_KEY", _env("GOOGLE_API_KEY", "")),
            output_bucket=_env("TERRAMIND_VIDEO_OUTPUT_BUCKET", ""),
            max_cost_usd=max_cost,
            paid_api_authorized=paid_ok,
            aspect_ratio=str(cfg.get("aspect_ratio") or "9:16"),
            resolution=str(cfg.get("resolution") or "720p"),
        )

    def resolve_surface(self, model_id: str | None = None) -> str:
        """Select Vertex AI when project+credentials exist, else Gemini API when key exists."""
        mid = model_id or self.model
        if self.google_cloud_project and (self.access_token or (self.google_application_credentials and Path(self.google_application_credentials).is_file())):
            return "vertex_ai"
        if mid in VEO_MODELS and VEO_MODELS[mid]["surface"] == "gemini_api" and self.gemini_api_key:
            return "gemini_api"
        if self.gemini_api_key:
            return "gemini_api"
        return "unconfigured"


def resolve_clip_duration(target_seconds: float, *, model_id: str, has_reference_images: bool) -> int:
    """Clamp scene generation request strictly to official Veo 3.1 duration options (4, 6, or 8s)."""
    spec = VEO_MODELS.get(model_id, VEO_MODELS["veo-3.1-generate-001"])
    if has_reference_images:
        return int(spec.get("reference_image_required_duration", 8))
    allowed = tuple(sorted(int(d) for d in spec.get("supported_durations", (4, 6, 8))))
    for d in allowed:
        if target_seconds <= d + 0.5:
            return d
    return allowed[-1]


def estimate_scene_cost_usd(
    duration_seconds: int,
    *,
    model_id: str = "veo-3.1-generate-001",
    generate_audio: bool = False,
) -> float:
    spec = VEO_MODELS.get(model_id, VEO_MODELS["veo-3.1-generate-001"])
    rate = float(spec["usd_per_second_with_audio"] if generate_audio else spec["usd_per_second_video_only"])
    return round(max(1, int(duration_seconds)) * rate, 4)


def classify_veo_error(status_code: int | None, message: str = "") -> dict[str, Any]:
    """Classify Veo provider errors into structured non-retryable vs transient retryable states."""
    low = str(message or "").lower()
    if status_code in (401, 403) or any(k in low for k in ("unauthenticated", "permission_denied", "invalid api key", "credentials")):
        if "billing" in low or "paid" in low:
            return {"error_class": "BILLING_REQUIRED", "retryable": False, "message": message}
        return {"error_class": "AUTH_REQUIRED", "retryable": False, "message": message}
    if "budget_exceeded" in low or "exceeds configured budget" in low:
        return {"error_class": "BUDGET_EXCEEDED", "retryable": False, "message": message}
    if any(k in low for k in ("billing", "payment required", "paid tier")):
        return {"error_class": "BILLING_REQUIRED", "retryable": False, "message": message}
    if any(k in low for k in ("safety", "rai", "blocked", "content policy", "prohibited")):
        return {"error_class": "CONTENT_SAFETY", "retryable": False, "message": message}
    if any(k in low for k in ("quota", "limit: 0", "resource_exhausted")) and status_code == 429:
        if "limit: 0" in low or "quota exceeded for quota metric" in low:
            return {"error_class": "QUOTA_EXHAUSTED", "retryable": False, "message": message}
        return {"error_class": "TRANSIENT", "retryable": True, "message": message}
    if status_code in (429, 500, 502, 503, 504) or any(k in low for k in ("timed out", "timeout", "temporarily unavailable", "connection reset", "service unavailable")):
        return {"error_class": "TRANSIENT", "retryable": True, "message": message}
    if status_code == 400:
        return {"error_class": "BAD_REQUEST", "retryable": False, "message": message}
    return {"error_class": "PROVIDER_ERROR", "retryable": False, "message": message}


# ---------------------------------------------------------------------------
# Official Google Veo 3.1 REST Provider Client
# ---------------------------------------------------------------------------

class GoogleVeoProvider:
    """Official Google Veo 3.1 REST client supporting Vertex AI & Gemini Developer API."""

    def __init__(
        self,
        config: VeoConfig | None = None,
        *,
        http_caller: Callable[[str, str, dict[str, str], dict[str, Any] | None, float], tuple[int, dict[str, Any]]] | None = None,
        downloader: Callable[[str, dict[str, str], Path, float], Path] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        ffprobe_path: str = "ffprobe",
    ) -> None:
        self.config = config or VeoConfig.from_env()
        self._http_caller = http_caller or self._default_http_json
        self._downloader = downloader or self._default_download
        self._sleep = sleep_fn
        self.ffprobe_path = ffprobe_path

    def check_live_readiness(self) -> dict[str, Any]:
        """Honest non-billable preflight check of Google Cloud / Gemini Veo credentials & budget."""
        cfg = self.config
        surface = cfg.resolve_surface()
        creds_path = Path(cfg.google_application_credentials) if cfg.google_application_credentials else None
        creds_exists = bool(creds_path and creds_path.is_file())
        vertex_ready = bool(cfg.google_cloud_project and (cfg.access_token or creds_exists))
        gemini_ready = bool(cfg.gemini_api_key)
        blockers: list[str] = []
        if not vertex_ready and not gemini_ready:
            blockers.append("Neither Vertex AI (GOOGLE_CLOUD_PROJECT + credentials) nor GEMINI_API_KEY is configured.")
        if not vertex_ready:
            blockers.append("Vertex AI enterprise surface not configured (GOOGLE_CLOUD_PROJECT / GOOGLE_APPLICATION_CREDENTIALS missing).")
        if not cfg.paid_api_authorized:
            blockers.append("Paid Veo API billing authorization not explicitly enabled (paid_api_authorized=False / TERRAMIND_VEO_PAID_AUTHORIZED unset).")
        if cfg.max_cost_usd <= 0.0:
            blockers.append("Positive generation budget cap not configured (TERRAMIND_VIDEO_MAX_COST_USD <= 0).")

        ready = (vertex_ready or gemini_ready) and cfg.paid_api_authorized and cfg.max_cost_usd > 0.0
        return {
            "status": "READY" if ready else "BLOCKED",
            "live_api_ready": ready,
            "active_surface": surface,
            "vertex_ai_configured": vertex_ready,
            "gemini_api_key_present": gemini_ready,
            "project": cfg.google_cloud_project or None,
            "location": cfg.google_cloud_location,
            "credentials_file_present": creds_exists,
            "configured_model": cfg.model,
            "preview_model": cfg.preview_model,
            "output_bucket": cfg.output_bucket or None,
            "paid_api_authorized": cfg.paid_api_authorized,
            "max_cost_usd": cfg.max_cost_usd,
            "estimated_80s_episode_cost_usd": {
                "standard_10x8s_video_only": round(10 * estimate_scene_cost_usd(8, model_id="veo-3.1-generate-001", generate_audio=False), 2),
                "fast_10x8s_video_only": round(10 * estimate_scene_cost_usd(8, model_id="veo-3.1-fast-generate-001", generate_audio=False), 2),
            },
            "blockers": blockers,
        }

    def select_model(self, *, preview: bool = False, surface: str | None = None) -> str:
        surf = surface or self.config.resolve_surface()
        base = self.config.preview_model if preview else self.config.model
        if surf == "gemini_api" and base.endswith("-001"):
            return base.replace("-001", "-preview")
        return base

    def _endpoint_urls(self, model_id: str, surface: str) -> tuple[str, str]:
        if surface == "vertex_ai":
            loc = self.config.google_cloud_location or "us-central1"
            proj = self.config.google_cloud_project
            base = f"https://{loc}-aiplatform.googleapis.com/v1/projects/{proj}/locations/{loc}/publishers/google/models/{model_id}"
            return f"{base}:predictLongRunning", f"{base}:fetchPredictOperation"
        base = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}"
        return f"{base}:predictLongRunning", "https://generativelanguage.googleapis.com/v1beta"

    def _auth_headers(self, surface: str) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if surface == "vertex_ai":
            token = self._obtain_vertex_token()
            if not token:
                raise PermissionError("Vertex AI OAuth access token unavailable (configure GOOGLE_APPLICATION_CREDENTIALS or GOOGLE_CLOUD_ACCESS_TOKEN).")
            headers["Authorization"] = f"Bearer {token}"
        else:
            if not self.config.gemini_api_key:
                raise PermissionError("GEMINI_API_KEY is not configured.")
            headers["x-goog-api-key"] = self.config.gemini_api_key
        return headers

    def _obtain_vertex_token(self) -> str:
        if self.config.access_token:
            return self.config.access_token
        try:
            import google.auth  # type: ignore
            from google.auth.transport.requests import Request  # type: ignore

            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            creds.refresh(Request())
            return str(creds.token or "")
        except Exception:
            return ""

    @staticmethod
    def _encode_image_file(path: Path) -> tuple[str, str]:
        raw = Path(path).read_bytes()
        return base64.b64encode(raw).decode("ascii"), _mime_for_path(Path(path))

    def build_predict_payload(
        self,
        *,
        prompt: str,
        model_id: str,
        surface: str,
        duration_seconds: int,
        aspect_ratio: str = "9:16",
        resolution: str = "720p",
        first_frame_path: Path | None = None,
        last_frame_path: Path | None = None,
        reference_image_paths: list[Path] | None = None,
        negative_prompt: str = "",
        storage_uri: str = "",
    ) -> dict[str, Any]:
        """Build exact schema-compliant Vertex AI or Gemini API `predictLongRunning` JSON payload."""
        spec = VEO_MODELS.get(model_id, VEO_MODELS["veo-3.1-generate-001"])
        refs = [Path(p) for p in (reference_image_paths or []) if Path(p).is_file()][: int(spec.get("max_reference_images", 3))]
        eff_dur = resolve_clip_duration(duration_seconds, model_id=model_id, has_reference_images=bool(refs))

        instance: dict[str, Any] = {"prompt": str(prompt).strip()}
        if first_frame_path and Path(first_frame_path).is_file():
            b64, mime = self._encode_image_file(Path(first_frame_path))
            if surface == "vertex_ai":
                instance["image"] = {"bytesBase64Encoded": b64, "mimeType": mime}
            else:
                instance["image"] = {"inlineData": {"mimeType": mime, "data": b64}}

        # Crucial Vertex AI gotcha: lastFrame is a direct object with NO extra `image` wrapper!
        if last_frame_path and Path(last_frame_path).is_file() and spec.get("supports_last_frame", True):
            b64, mime = self._encode_image_file(Path(last_frame_path))
            if surface == "vertex_ai":
                instance["lastFrame"] = {"bytesBase64Encoded": b64, "mimeType": mime}
            else:
                instance["lastFrame"] = {"inlineData": {"mimeType": mime, "data": b64}}

        if refs and spec.get("supports_reference_images", True):
            ref_objs = []
            for rp in refs:
                b64, mime = self._encode_image_file(rp)
                if surface == "vertex_ai":
                    # Vertex AI requires strictly lowercase `referenceType: "asset"`!
                    ref_objs.append({
                        "image": {"bytesBase64Encoded": b64, "mimeType": mime},
                        "referenceType": "asset",
                    })
                else:
                    ref_objs.append({
                        "image": {"inlineData": {"mimeType": mime, "data": b64}},
                        "referenceType": "asset",
                    })
            instance["referenceImages"] = ref_objs

        params: dict[str, Any] = {
            "aspectRatio": aspect_ratio if aspect_ratio in spec["supported_aspect_ratios"] else "9:16",
            "resolution": resolution if resolution in spec["supported_resolutions"] else "720p",
            "durationSeconds": eff_dur,
            "sampleCount": 1,
            "enhancePrompt": True,
        }
        if negative_prompt:
            params["negativePrompt"] = str(negative_prompt).strip()
        if storage_uri and surface == "vertex_ai":
            params["storageUri"] = storage_uri

        return {"instances": [instance], "parameters": params}

    def submit_scene(
        self,
        *,
        prompt: str,
        duration_seconds: float,
        preview: bool = False,
        first_frame_path: Path | None = None,
        last_frame_path: Path | None = None,
        reference_image_paths: list[Path] | None = None,
        negative_prompt: str = "",
        already_spent_usd: float = 0.0,
    ) -> dict[str, Any]:
        """Submit one scene generation long-running operation with strict auth & budget checks."""
        readiness = self.check_live_readiness()
        if not readiness["live_api_ready"]:
            err_code = "BILLING_REQUIRED" if (readiness["vertex_ai_configured"] or readiness["gemini_api_key_present"]) else "AUTH_REQUIRED"
            return {
                "ok": False,
                "error_class": err_code,
                "retryable": False,
                "message": "; ".join(readiness["blockers"]),
                "readiness": readiness,
            }

        surface = readiness["active_surface"]
        model_id = self.select_model(preview=preview, surface=surface)
        refs = [Path(p) for p in (reference_image_paths or []) if Path(p).is_file()]
        clip_dur = resolve_clip_duration(duration_seconds, model_id=model_id, has_reference_images=bool(refs))
        est_cost = estimate_scene_cost_usd(clip_dur, model_id=model_id, generate_audio=self.config.generate_audio)

        if already_spent_usd + est_cost > self.config.max_cost_usd + 1e-6:
            return {
                "ok": False,
                "error_class": "BUDGET_EXCEEDED",
                "retryable": False,
                "estimated_cost_usd": est_cost,
                "message": (
                    f"BUDGET_EXCEEDED: projected spend ${already_spent_usd + est_cost:.2f} "
                    f"exceeds configured budget ${self.config.max_cost_usd:.2f}."
                ),
            }

        payload = self.build_predict_payload(
            prompt=prompt,
            model_id=model_id,
            surface=surface,
            duration_seconds=clip_dur,
            aspect_ratio=self.config.aspect_ratio,
            resolution=self.config.resolution,
            first_frame_path=first_frame_path,
            last_frame_path=last_frame_path,
            reference_image_paths=refs,
            negative_prompt=negative_prompt,
            storage_uri=self.config.output_bucket,
        )
        submit_url, _ = self._endpoint_urls(model_id, surface)
        try:
            headers = self._auth_headers(surface)
            status, body = self._http_caller("POST", submit_url, headers, payload, self.config.timeout_seconds)
        except Exception as exc:
            cls_err = classify_veo_error(None, str(exc))
            return {"ok": False, **cls_err, "estimated_cost_usd": est_cost, "model": model_id, "surface": surface}

        if status >= 400:
            err_msg = str((body.get("error") or {}).get("message") if isinstance(body, dict) else body)
            cls_err = classify_veo_error(status, err_msg or f"HTTP {status}")
            return {"ok": False, "http_status": status, **cls_err, "estimated_cost_usd": est_cost, "model": model_id, "surface": surface}

        op_name = str(body.get("name") or "").strip() if isinstance(body, dict) else ""
        if not op_name:
            return {
                "ok": False,
                "error_class": "PROVIDER_ERROR",
                "retryable": False,
                "message": "Veo predictLongRunning returned no operation name.",
                "raw_response": body,
            }
        return {
            "ok": True,
            "operation_name": op_name,
            "model": model_id,
            "surface": surface,
            "clip_duration_seconds": clip_dur,
            "estimated_cost_usd": est_cost,
            "endpoint": submit_url,
            "submitted_at": _utc_now(),
        }

    def poll_operation(self, operation_name: str, *, model_id: str, surface: str) -> dict[str, Any]:
        """Poll a persisted Veo long-running operation once cleanly."""
        _, poll_base = self._endpoint_urls(model_id, surface)
        try:
            headers = self._auth_headers(surface)
            if surface == "vertex_ai":
                status, body = self._http_caller("POST", poll_base, headers, {"operationName": operation_name}, self.config.timeout_seconds)
            else:
                op_rel = operation_name.lstrip("/")
                url = f"{poll_base}/{op_rel}" if not op_rel.startswith("http") else op_rel
                status, body = self._http_caller("GET", url, headers, None, self.config.timeout_seconds)
        except Exception as exc:
            return {"ok": False, "done": False, **classify_veo_error(None, str(exc))}

        if status >= 400:
            err_msg = str((body.get("error") or {}).get("message") if isinstance(body, dict) else body)
            return {"ok": False, "done": False, "http_status": status, **classify_veo_error(status, err_msg or f"HTTP {status}")}

        done = bool(body.get("done")) if isinstance(body, dict) else False
        if done and isinstance(body, dict) and body.get("error"):
            err = body["error"]
            emsg = str(err.get("message") if isinstance(err, dict) else err)
            ecode = int(err.get("code")) if isinstance(err, dict) and str(err.get("code", "")).isdigit() else None
            return {"ok": False, "done": True, **classify_veo_error(ecode, emsg)}

        return {"ok": True, "done": done, "operation": body}

    def extract_and_save_video(self, operation_body: dict[str, Any], dest_mp4: Path, *, surface: str) -> dict[str, Any]:
        """Extract generated MP4 bytes or URI from completed Veo LRO response and validate via FFprobe."""
        dest_mp4 = Path(dest_mp4)
        dest_mp4.parent.mkdir(parents=True, exist_ok=True)
        resp = operation_body.get("response") if isinstance(operation_body, dict) else {}
        resp = resp if isinstance(resp, dict) else {}

        # Support both Vertex AI (`videos[]`) and Gemini API (`generateVideoResponse.generatedSamples[]`)
        videos = resp.get("videos") or []
        if not videos and isinstance(resp.get("generateVideoResponse"), dict):
            samples = resp["generateVideoResponse"].get("generatedSamples") or []
            videos = [s.get("video") for s in samples if isinstance(s, dict) and isinstance(s.get("video"), dict)]
        if not videos:
            rai_filtered = resp.get("raiMediaFilteredCount") or resp.get("raiMediaFilteredReasons")
            if rai_filtered:
                return {"ok": False, "error_class": "CONTENT_SAFETY", "retryable": False, "message": f"Filtered by safety policy: {rai_filtered}"}
            return {"ok": False, "error_class": "PROVIDER_ERROR", "retryable": False, "message": "Completed Veo operation contained no output videos."}

        v0 = videos[0] if isinstance(videos[0], dict) else {}
        tmp = dest_mp4.with_name(f".{dest_mp4.name}.tmp.{os.getpid()}")
        if v0.get("bytesBase64Encoded"):
            tmp.write_bytes(base64.b64decode(v0["bytesBase64Encoded"]))
            tmp.replace(dest_mp4)
        elif v0.get("uri") and str(v0["uri"]).startswith(("http://", "https://")):
            headers = self._auth_headers(surface)
            self._downloader(str(v0["uri"]), headers, dest_mp4, self.config.timeout_seconds)
        elif v0.get("gcsUri"):
            return {
                "ok": False,
                "error_class": "DOWNLOAD_REQUIRED",
                "retryable": False,
                "gcs_uri": str(v0["gcsUri"]),
                "message": f"Output written to GCS URI {v0['gcsUri']}; configure GCS download credentials to retrieve locally.",
            }
        else:
            return {"ok": False, "error_class": "PROVIDER_ERROR", "retryable": False, "message": "Unsupported Veo video payload structure."}

        return self.validate_clip_file(dest_mp4)

    def validate_clip_file(self, clip_path: Path) -> dict[str, Any]:
        """Verify downloaded MP4 clip with FFprobe (non-empty, valid video stream, duration > 0.5s)."""
        clip_path = Path(clip_path)
        if not clip_path.is_file() or clip_path.stat().st_size == 0:
            return {"ok": False, "error_class": "VALIDATION_FAILED", "retryable": True, "message": f"Clip missing or empty: {clip_path}"}
        try:
            raw = subprocess.check_output(
                [self.ffprobe_path, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(clip_path)],
                timeout=30,
            )
            probe = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return {"ok": False, "error_class": "VALIDATION_FAILED", "retryable": True, "message": f"FFprobe failed: {exc}"}
        vstream = next((s for s in (probe.get("streams") or []) if s.get("codec_type") == "video"), None)
        dur = float((probe.get("format") or {}).get("duration") or 0.0)
        if not vstream or dur < 0.5:
            return {"ok": False, "error_class": "VALIDATION_FAILED", "retryable": True, "message": f"Invalid video stream or duration ({dur}s)."}
        return {
            "ok": True,
            "path": str(clip_path),
            "size_bytes": clip_path.stat().st_size,
            "sha256": hashlib.sha256(clip_path.read_bytes()).hexdigest(),
            "duration_seconds": round(dur, 3),
            "width": int(vstream.get("width") or 0),
            "height": int(vstream.get("height") or 0),
            "codec": str(vstream.get("codec_name") or ""),
        }

    @staticmethod
    def _default_http_json(
        method: str,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any] | None,
        timeout: float,
    ) -> tuple[int, dict[str, Any]]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return int(resp.status), json.loads(body) if body.strip() else {}
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body) if body.strip() else {"error": {"message": str(err)}}
            except ValueError:
                parsed = {"error": {"message": body or str(err)}}
            return int(err.code), parsed

    @staticmethod
    def _default_download(url: str, headers: dict[str, str], dest: Path, timeout: float) -> Path:
        dl_headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}
        req = urllib.request.Request(url, headers=dl_headers, method="GET")
        tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            tmp.write_bytes(resp.read())
        tmp.replace(dest)
        return dest


# ---------------------------------------------------------------------------
# Durable 10-State Scene Generation Orchestrator (Resumable & Fail-Closed)
# ---------------------------------------------------------------------------

class SceneGenerationOrchestrator:
    """Orchestrates per-scene Veo generation with durable state, resume, backoff & cost tracking."""

    def __init__(
        self,
        job_dir: Path,
        provider: GoogleVeoProvider | None = None,
        *,
        job_id: str | None = None,
    ) -> None:
        self.job_dir = Path(job_dir)
        self.job_dir.mkdir(parents=True, exist_ok=True)
        self.clips_dir = self.job_dir / "veo_clips"
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.job_dir / STATE_FILENAME
        self.provider = provider or GoogleVeoProvider()
        self.job_id = job_id or self.job_dir.name

    def load_state(self) -> dict[str, Any]:
        if self.state_path.is_file():
            try:
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "schema_version": "terramind.scene_generation/1.0",
            "job_id": self.job_id,
            "provider": self.provider.config.provider,
            "model": self.provider.config.model,
            "max_cost_usd": self.provider.config.max_cost_usd,
            "total_estimated_cost_usd": 0.0,
            "status": "PENDING",
            "updated_at": _utc_now(),
            "scenes": {},
        }

    def save_state(self, state: dict[str, Any]) -> Path:
        state["updated_at"] = _utc_now()
        return _atomic_write_json(self.state_path, state)

    def _set_scene_state(self, state: dict[str, Any], scene_key: str, new_state: str, **fields: Any) -> None:
        assert new_state in SCENE_STATES, f"Invalid scene state: {new_state}"
        entry = state["scenes"].setdefault(scene_key, {"scene_id": scene_key, "attempts": 0, "history": []})
        entry["state"] = new_state
        entry["updated_at"] = _utc_now()
        entry.update(fields)
        entry["history"].append({"state": new_state, "at": entry["updated_at"], "note": fields.get("note") or fields.get("error") or ""})
        self.save_state(state)

    def record_local_atlas_state(self, episode: dict[str, Any], *, reason: str = "Local Illustrated Atlas renderer active") -> dict[str, Any]:
        """Persist transparent non-Veo state metadata when running local Illustrated Atlas rendering."""
        state = self.load_state()
        state["provider"] = "atlas_local"
        state["status"] = "APPROVED"
        state["live_veo_readiness"] = self.provider.check_live_readiness()
        for idx, sc in enumerate(episode.get("scenes") or [], start=1):
            sk = f"scene_{idx:02d}"
            aspec = sc.get("atlas_scene_spec") or {}
            self._set_scene_state(
                state, sk, "APPROVED",
                render_mode="illustrated_atlas_local",
                hero_subject=aspec.get("hero_subject"),
                environment=aspec.get("environment"),
                estimated_cost_usd=0.0,
                note=reason,
            )
        self.save_state(state)
        return state

    def run_episode(
        self,
        episode: dict[str, Any],
        *,
        preview: bool = False,
        fail_fast: bool = False,
    ) -> dict[str, Any]:
        """Execute resumable per-scene Google Veo generation for all scenes in `episode`.

        Never duplicates already-APPROVED clips or active `operation_name` LROs.
        Never silently substitutes a generic geometric animation on failure.
        """
        state = self.load_state()
        state["provider"] = "google_veo"
        state["status"] = "GENERATING"
        state["live_veo_readiness"] = self.provider.check_live_readiness()
        self.save_state(state)

        scenes = episode.get("scenes") or []
        for idx, sc in enumerate(scenes, start=1):
            sk = f"scene_{idx:02d}"
            cur = state["scenes"].get(sk) or {}
            clip_path = self.clips_dir / f"{sk}.mp4"

            # 1. Resume guard: preserve completed approved clips with zero duplicate spend!
            if cur.get("state") == "APPROVED" and clip_path.is_file() and clip_path.stat().st_size > 0:
                sc["veo_clip_path"] = str(clip_path)
                continue

            aspec = sc.get("atlas_scene_spec") if isinstance(sc.get("atlas_scene_spec"), dict) else {}
            prompt = str(aspec.get("generation_prompt") or sc.get("visual_description") or sc.get("narration") or "").strip()
            neg_prompt = "; ".join(aspec.get("negative_constraints") or [])
            dur_target = float(aspec.get("duration_target_seconds") or sc.get("duration_seconds") or 8.0)

            # Resolve persistent reference images on disk
            self._set_scene_state(state, sk, "PREPARING_ASSETS", note="Resolving persistent hero reference images")
            ref_paths: list[Path] = []
            for r in ((aspec.get("continuity") or {}).get("reference_images") or []):
                rp = Path(str(r))
                if not rp.is_absolute():
                    rp = self.job_dir / rp
                if rp.is_file():
                    ref_paths.append(rp)

            # 2. Bounded retry loop — never re-submits if an active operation_name already exists!
            max_attempts = max(1, int(self.provider.config.max_retries) + 1)
            existing_op = str(cur.get("operation_name") or "").strip()
            existing_model = str(cur.get("model") or "")
            existing_surface = str(cur.get("surface") or "")

            approved = False
            for attempt in range(1, max_attempts + 1):
                op_name = existing_op
                model_id = existing_model
                surface = existing_surface

                if not op_name:
                    sub = self.provider.submit_scene(
                        prompt=prompt,
                        duration_seconds=dur_target,
                        preview=preview,
                        reference_image_paths=ref_paths,
                        negative_prompt=neg_prompt,
                        already_spent_usd=float(state.get("total_estimated_cost_usd") or 0.0),
                    )
                    if not sub.get("ok"):
                        retryable = bool(sub.get("retryable")) and attempt < max_attempts
                        err_cls = str(sub.get("error_class") or "PROVIDER_ERROR")
                        err_msg = str(sub.get("message") or "Veo submit failed")
                        if retryable:
                            backoff = round(self.provider.config.base_backoff_seconds * (2 ** (attempt - 1)), 2)
                            self._set_scene_state(
                                state, sk, "RETRY_PENDING",
                                attempts=attempt, error_class=err_cls, error=err_msg,
                                backoff_seconds=backoff,
                            )
                            self.provider._sleep(backoff)
                            continue
                        self._set_scene_state(
                            state, sk, "FAILED",
                            attempts=attempt, error_class=err_cls, error=err_msg,
                        )
                        break

                    op_name = sub["operation_name"]
                    model_id = sub["model"]
                    surface = sub["surface"]
                    est_cost = float(sub.get("estimated_cost_usd") or 0.0)
                    state["total_estimated_cost_usd"] = round(float(state.get("total_estimated_cost_usd") or 0.0) + est_cost, 4)
                    self._set_scene_state(
                        state, sk, "SUBMITTED",
                        attempts=attempt,
                        operation_name=op_name,
                        model=model_id,
                        surface=surface,
                        clip_duration_seconds=sub.get("clip_duration_seconds"),
                        estimated_cost_usd=est_cost,
                        reference_images=[str(p) for p in ref_paths],
                    )
                else:
                    self._set_scene_state(state, sk, "GENERATING", note=f"Resuming persisted operation {op_name}")

                # 3. Poll existing/new LRO until done
                poll_ok = False
                final_op_body: dict[str, Any] = {}
                self._set_scene_state(state, sk, "GENERATING", operation_name=op_name, model=model_id, surface=surface)
                for _poll_i in range(max(1, int(self.provider.config.max_poll_attempts))):
                    res = self.provider.poll_operation(op_name, model_id=model_id, surface=surface)
                    if not res.get("ok"):
                        err_cls = str(res.get("error_class") or "PROVIDER_ERROR")
                        err_msg = str(res.get("message") or "Poll failed")
                        if res.get("retryable"):
                            self.provider._sleep(self.provider.config.poll_interval_seconds)
                            continue
                        self._set_scene_state(state, sk, "FAILED", attempts=attempt, error_class=err_cls, error=err_msg)
                        existing_op = ""
                        break
                    if res.get("done"):
                        poll_ok = True
                        final_op_body = res.get("operation") or {}
                        break
                    self.provider._sleep(self.provider.config.poll_interval_seconds)

                if not poll_ok:
                    cur_st = (state["scenes"].get(sk) or {}).get("state")
                    if cur_st != "FAILED":
                        self._set_scene_state(state, sk, "FAILED", attempts=attempt, error_class="TIMEOUT", error="Veo operation polling timed out.")
                    break

                # 4. Download & Validate MP4 clip
                self._set_scene_state(state, sk, "DOWNLOADING", operation_name=op_name)
                dl = self.provider.extract_and_save_video(final_op_body, clip_path, surface=surface)
                self._set_scene_state(state, sk, "VALIDATING", operation_name=op_name)
                if dl.get("ok"):
                    self._set_scene_state(
                        state, sk, "APPROVED",
                        attempts=attempt,
                        clip_path=str(clip_path),
                        clip_meta=dl,
                        note="Official Veo clip downloaded and FFprobe-validated",
                    )
                    sc["veo_clip_path"] = str(clip_path)
                    approved = True
                    break

                err_cls = str(dl.get("error_class") or "VALIDATION_FAILED")
                err_msg = str(dl.get("message") or "Downloaded clip validation failed")
                existing_op = ""
                if dl.get("retryable") and attempt < max_attempts:
                    backoff = round(self.provider.config.base_backoff_seconds * (2 ** (attempt - 1)), 2)
                    self._set_scene_state(state, sk, "REJECTED", attempts=attempt, error_class=err_cls, error=err_msg)
                    self._set_scene_state(state, sk, "RETRY_PENDING", attempts=attempt, backoff_seconds=backoff, error=err_msg)
                    self.provider._sleep(backoff)
                    continue
                self._set_scene_state(state, sk, "FAILED", attempts=attempt, error_class=err_cls, error=err_msg)
                break

            if not approved and fail_fast:
                break

        states = [v.get("state") for v in state["scenes"].values()]
        if scenes and all(s == "APPROVED" for s in states) and len(states) == len(scenes):
            state["status"] = "APPROVED"
        else:
            state["status"] = "FAILED_INCOMPLETE"
        self.save_state(state)
        return state
