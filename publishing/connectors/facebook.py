"""Facebook Reels official connector — Meta Graph API Page Reels 3-phase upload."""
from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path
from typing import Any

from publishing.base import AnalyticsResult, PlatformConnector, PublishResult
from publishing.credentials import CredentialVault

GRAPH_VERSION = "v22.0"
AUTH_URL = f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth"
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"
RUPLOAD_BASE = f"https://rupload.facebook.com/video-upload/{GRAPH_VERSION}"

SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")


class FacebookReelsConnector(PlatformConnector):
    platform = "facebook_reels"
    display_name = "Facebook Reels"
    manual_upload_url = "https://business.facebook.com/latest/reels_composer"
    required_env_vars = ("META_APP_ID", "META_APP_SECRET")

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "display_name": self.display_name,
            "official_api": f"Meta Graph API {GRAPH_VERSION} Page Reels (3-phase: start -> rupload -> finish)",
            "direct_api_supported": True,
            "manual_fallback_supported": True,
            "oauth_configured": self.is_configured(),
            "missing_env_vars": self.missing_env_vars(),
            "scopes": list(SCOPES),
            "account_requirement": "Requires a Facebook Page (personal profiles are NOT supported by the Reels API).",
            "duration_note": "Meta Page Reels API targets 3–90s vertical videos (max 30 Reels/24h).",
            "manual_upload_url": self.manual_upload_url,
            "cost_model": "Free Meta Developer App (requires Meta App Review for live public Page publishing).",
            "analytics_supported": True,
        }

    def build_oauth_start(self, redirect_uri: str, state: str, code_challenge: str) -> dict[str, Any]:
        app_id = os.environ.get("META_APP_ID", "").strip()
        if not app_id:
            return {"configured": False, "missing_env_vars": self.missing_env_vars(), "auth_url": None}
        params = urllib.parse.urlencode({
            "client_id": app_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": ",".join(SCOPES),
            "response_type": "code",
        })
        return {"configured": True, "auth_url": f"{AUTH_URL}?{params}", "scopes": list(SCOPES)}

    def exchange_code(self, code: str, redirect_uri: str, code_verifier: str) -> dict[str, Any]:
        params = urllib.parse.urlencode({
            "client_id": os.environ.get("META_APP_ID", "").strip(),
            "client_secret": os.environ.get("META_APP_SECRET", "").strip(),
            "redirect_uri": redirect_uri,
            "code": code,
        })
        resp = self.http("GET", f"{GRAPH_BASE}/oauth/access_token?{params}", {}, None, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"Meta OAuth exchange failed ({resp.status}): {data.get('error') or resp.text[:200]}")
        user_token = data["access_token"]
        # Resolve managed Facebook Pages so we store the Page ID + Page Access Token
        pages_resp = self.http("GET", f"{GRAPH_BASE}/me/accounts?access_token={urllib.parse.quote(user_token)}", {}, None, 20.0)
        pages = (pages_resp.json().get("data") or []) if pages_resp.status == 200 else []
        page = pages[0] if pages else {}
        return {
            "user_access_token": user_token,
            "access_token": page.get("access_token") or user_token,
            "page_id": str(page.get("id") or ""),
            "page_name": str(page.get("name") or ""),
            "scopes": list(SCOPES),
            "expires_at": CredentialVault.compute_expiry_iso(data.get("expires_in", 5_184_000)),
        }

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("user_access_token") or credentials.get("access_token")
        if not token:
            raise RuntimeError("No Meta token to exchange.")
        params = urllib.parse.urlencode({
            "grant_type": "fb_exchange_token",
            "client_id": os.environ.get("META_APP_ID", "").strip(),
            "client_secret": os.environ.get("META_APP_SECRET", "").strip(),
            "fb_exchange_token": token,
        })
        resp = self.http("GET", f"{GRAPH_BASE}/oauth/access_token?{params}", {}, None, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"Meta token refresh failed ({resp.status}): {data.get('error') or resp.text[:200]}")
        merged = dict(credentials)
        merged["user_access_token"] = data["access_token"]
        if not merged.get("page_id"):
            merged["access_token"] = data["access_token"]
        merged["expires_at"] = CredentialVault.compute_expiry_iso(data.get("expires_in", 5_184_000))
        return merged

    def check_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("access_token")
        page_id = credentials.get("page_id")
        if not token:
            return {"connected": False, "status": "DISCONNECTED", "error": "Missing Meta access token."}
        if not page_id:
            return {"connected": False, "status": "ERROR", "error": "No Facebook Page linked; Reels API requires a Facebook Page (personal profiles unsupported)."}
        resp = self.http(
            "GET",
            f"{GRAPH_BASE}/{urllib.parse.quote(str(page_id))}?fields=id,name,username&access_token={urllib.parse.quote(token)}",
            {},
            None,
            20.0,
        )
        data = resp.json()
        if resp.status == 401:
            return {"connected": False, "status": "EXPIRED", "http_status": 401, "error": "Facebook Page token expired."}
        if resp.status != 200 or not data.get("id"):
            return {"connected": False, "status": "ERROR", "http_status": resp.status, "error": str(data.get("error") or resp.text[:200])}
        return {
            "connected": True,
            "status": "CONNECTED",
            "account_id": str(data["id"]),
            "account_handle": str(data.get("username") or data.get("name") or ""),
            "account_type": "facebook_page",
        }

    def publish_video(
        self,
        media_path: Path,
        metadata: dict[str, Any],
        credentials: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> PublishResult:
        opts = options or {}
        token = credentials.get("access_token")
        page_id = str(opts.get("page_id") or credentials.get("page_id") or "").strip()
        if not token or not page_id:
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message="Facebook Page account not connected (Reels API requires a Facebook Page).",
                manual_instructions=self.build_manual_fallback(media_path, metadata, "Connect a Facebook Page via Meta OAuth or upload via Meta Business Suite."),
            )
        if not media_path.is_file():
            return PublishResult(status="FAILED", error_message=f"Media file missing: {media_path}")

        # Phase 1: Start upload session
        start_body = json.dumps({"upload_phase": "start", "access_token": token}).encode("utf-8")
        r1 = self.http("POST", f"{GRAPH_BASE}/{page_id}/video_reels", {"Content-Type": "application/json"}, start_body, 30.0)
        d1 = r1.json()
        if r1.status in (401, 429):
            return PublishResult(status="FAILED", http_status=r1.status, error_message=f"Facebook Reels start failed ({r1.status}): {d1.get('error') or r1.text[:200]}")
        if r1.status != 200 or not d1.get("video_id"):
            return PublishResult(status="FAILED", http_status=r1.status, error_message=f"Facebook Reels session start failed ({r1.status}): {d1.get('error') or r1.text[:200]}")

        video_id = str(d1["video_id"])
        upload_url = str(d1.get("upload_url") or f"{RUPLOAD_BASE}/{video_id}")
        file_bytes = media_path.read_bytes()

        # Phase 2: Binary upload to rupload.facebook.com
        r2 = self.http(
            "POST",
            upload_url,
            {
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(len(file_bytes)),
                "Content-Type": "application/octet-stream",
            },
            file_bytes,
            300.0,
        )
        d2 = r2.json()
        if r2.status != 200 or d2.get("success") is False:
            return PublishResult(status="FAILED", http_status=r2.status, error_message=f"Facebook Reels binary upload failed ({r2.status}): {d2.get('error') or r2.text[:200]}")

        # Phase 3: Finish & publish Reel
        vis = str(metadata.get("visibility") or "PUBLISHED").upper()
        if vis not in ("PUBLISHED", "DRAFT"):
            vis = "PUBLISHED"
        finish_params = urllib.parse.urlencode({
            "access_token": token,
            "video_id": video_id,
            "upload_phase": "finish",
            "video_state": vis,
            "title": str(metadata.get("title") or "")[:255],
            "description": str(metadata.get("description") or metadata.get("caption") or "")[:2200],
        }).encode("utf-8")
        r3 = self.http(
            "POST",
            f"{GRAPH_BASE}/{page_id}/video_reels",
            {"Content-Type": "application/x-www-form-urlencoded"},
            finish_params,
            30.0,
        )
        d3 = r3.json()
        if r3.status != 200 or d3.get("success") is False:
            return PublishResult(status="FAILED", http_status=r3.status, error_message=f"Facebook Reels finish failed ({r3.status}): {d3.get('error') or r3.text[:200]}")

        post_id = str(d3.get("post_id") or video_id)
        return PublishResult(
            status="PUBLISHED",
            http_status=r3.status,
            external_post_id=post_id,
            external_post_url=f"https://www.facebook.com/reel/{video_id}",
            response_summary=f"Published Facebook Page Reel {video_id} ({vis}).",
        )

    def fetch_analytics(self, external_post_id: str, credentials: dict[str, Any]) -> AnalyticsResult:
        token = credentials.get("access_token")
        if not token:
            return AnalyticsResult(platform=self.platform, availability_status="NOT_CONNECTED", notes="Facebook Page not connected.")
        if not external_post_id:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="No Facebook Reel ID recorded.")
        resp = self.http(
            "GET",
            f"{GRAPH_BASE}/{urllib.parse.quote(external_post_id)}/video_insights?metric=total_video_views,total_video_avg_time_watched,post_video_likes_by_reaction_type&access_token={urllib.parse.quote(token)}",
            {},
            None,
            20.0,
        )
        if resp.status != 200:
            return AnalyticsResult(
                platform=self.platform,
                availability_status="API_LIMITED" if resp.status in (401, 403, 429) else "UNAVAILABLE",
                notes=f"Facebook video_insights returned HTTP {resp.status}.",
            )
        metrics: dict[str, Any] = {}
        for item in (resp.json().get("data") or []):
            name = item.get("name")
            vals = item.get("values") or []
            if name and vals:
                metrics[name] = vals[0].get("value")
        avg_ms = metrics.get("total_video_avg_time_watched")
        return AnalyticsResult(
            platform=self.platform,
            availability_status="AVAILABLE" if metrics else "UNAVAILABLE",
            views=int(metrics["total_video_views"]) if isinstance(metrics.get("total_video_views"), (int, float)) else None,
            average_view_duration=round(float(avg_ms) / 1000.0, 2) if isinstance(avg_ms, (int, float)) else None,
            notes="Fetched from Meta Graph API video_insights.",
            raw=metrics,
        )
