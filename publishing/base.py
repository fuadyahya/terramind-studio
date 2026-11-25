"""Shared connector interface, HTTP abstraction, and canonical status models."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

ALL_PLATFORMS: tuple[str, ...] = (
    "youtube_shorts",
    "tiktok",
    "facebook_reels",
    "instagram_reels",
    "x",
)

PLATFORM_LABELS: dict[str, str] = {
    "youtube_shorts": "YouTube Shorts",
    "tiktok": "TikTok",
    "facebook_reels": "Facebook Reels",
    "instagram_reels": "Instagram Reels",
    "x": "X",
}

PUB_STATUSES: frozenset[str] = frozenset({
    "NOT_SELECTED",
    "AWAITING_REVIEW",
    "SCHEDULED",
    "UPLOADING",
    "PUBLISHED",
    "FAILED",
    "REQUIRES_MANUAL_ACTION",
    "CANCELLED",
})


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        if not self.body:
            return {}
        try:
            parsed = json.loads(self.body.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {"data": parsed}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {"raw_text": self.body.decode("utf-8", errors="replace")[:400]}

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


HttpClient = Callable[[str, str, dict[str, str] | None, bytes | None, float], HttpResponse]


def default_http_request(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 30.0,
) -> HttpResponse:
    """Stdlib urllib HTTP client returning structured HttpResponse without leaking secrets."""
    req = urllib.request.Request(url=url, data=body, headers=headers or {}, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return HttpResponse(status=int(resp.status), headers=hdrs, body=resp.read())
    except urllib.error.HTTPError as exc:
        err_body = exc.read() if exc.fp else b""
        hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        return HttpResponse(status=int(exc.code), headers=hdrs, body=err_body)
    except urllib.error.URLError as exc:
        return HttpResponse(status=0, headers={}, body=str(exc.reason).encode("utf-8"))


@dataclass
class PublishResult:
    status: str  # PUBLISHED | FAILED | REQUIRES_MANUAL_ACTION
    http_status: int | None = None
    external_post_id: str | None = None
    external_post_url: str | None = None
    response_summary: str = ""
    error_message: str | None = None
    manual_instructions: dict[str, Any] = field(default_factory=dict)
    updated_credentials: dict[str, Any] | None = None


@dataclass
class AnalyticsResult:
    platform: str
    availability_status: str  # AVAILABLE | UNAVAILABLE | NOT_CONNECTED | API_LIMITED
    views: int | None = None
    watch_time_seconds: float | None = None
    average_view_duration: float | None = None
    retention_pct: float | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    notes: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


class PlatformConnector:
    """Base contract implemented by all 5 official platform connectors."""

    platform: str = ""
    display_name: str = ""
    manual_upload_url: str = ""
    required_env_vars: tuple[str, ...] = ()

    def __init__(self, http_client: HttpClient | None = None):
        self.http = http_client or default_http_request

    def is_configured(self) -> bool:
        import os
        return all(bool(os.environ.get(var, "").strip()) for var in self.required_env_vars)

    def missing_env_vars(self) -> list[str]:
        import os
        return [var for var in self.required_env_vars if not os.environ.get(var, "").strip()]

    def capabilities(self) -> dict[str, Any]:
        raise NotImplementedError

    def build_oauth_start(self, redirect_uri: str, state: str, code_challenge: str) -> dict[str, Any]:
        raise NotImplementedError

    def exchange_code(self, code: str, redirect_uri: str, code_verifier: str) -> dict[str, Any]:
        raise NotImplementedError

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def check_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def publish_video(
        self,
        media_path: Path,
        metadata: dict[str, Any],
        credentials: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> PublishResult:
        raise NotImplementedError

    def fetch_analytics(self, external_post_id: str, credentials: dict[str, Any]) -> AnalyticsResult:
        return AnalyticsResult(
            platform=self.platform,
            availability_status="UNAVAILABLE",
            notes="Analytics API not available for this account or post.",
        )

    def build_manual_fallback(
        self,
        media_path: Path,
        metadata: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        title = str(metadata.get("title") or "")
        caption = str(metadata.get("caption") or metadata.get("description") or "")
        hashtags = metadata.get("hashtags") or []
        tag_str = " ".join(h if str(h).startswith("#") else f"#{h}" for h in hashtags)
        copyable = caption.strip()
        if tag_str and tag_str not in copyable:
            copyable = f"{copyable}\n\n{tag_str}".strip()
        return {
            "platform": self.platform,
            "display_name": self.display_name,
            "reason": reason,
            "prepared_video_path": str(media_path),
            "destination_url": self.manual_upload_url,
            "copyable_title": title,
            "copyable_caption": copyable,
            "steps": [
                f"Open {self.display_name} official upload page: {self.manual_upload_url}",
                f"Upload the prepared MP4 file: {media_path.name}",
                "Paste the prepared title/caption and confirm platform disclosures & privacy setting.",
                "Return to TerraMind Publishing Manager and click 'Mark Manually Published' with the live post URL.",
            ],
        }
