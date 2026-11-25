"""Instagram Reels official connector — Meta Graph API 3-step container flow + opt-in staging / Manual Fallback."""
from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any

from publishing.base import AnalyticsResult, PlatformConnector, PublishResult
from publishing.credentials import CredentialVault

GRAPH_VERSION = "v22.0"
AUTH_URL = f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth"
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"

SCOPES = (
    "instagram_basic",
    "instagram_content_publish",
    "instagram_manage_insights",
    "pages_show_list",
    "pages_read_engagement",
)


class InstagramReelsConnector(PlatformConnector):
    platform = "instagram_reels"
    display_name = "Instagram Reels"
    manual_upload_url = "https://www.instagram.com/"
    required_env_vars = ("META_APP_ID", "META_APP_SECRET")

    @staticmethod
    def staging_base_url() -> str:
        """Explicit opt-in public HTTPS staging base URL (disabled by default!)."""
        return os.environ.get("TERRAMIND_MEDIA_STAGING_URL", "").strip().rstrip("/")

    def capabilities(self) -> dict[str, Any]:
        staging = self.staging_base_url()
        return {
            "platform": self.platform,
            "display_name": self.display_name,
            "official_api": f"Meta Instagram Graph API {GRAPH_VERSION} (3-step: /media -> poll status_code -> /media_publish)",
            "direct_api_supported": bool(staging),
            "staging_configured": bool(staging),
            "staging_env_var": "TERRAMIND_MEDIA_STAGING_URL",
            "manual_fallback_supported": True,
            "oauth_configured": self.is_configured(),
            "missing_env_vars": self.missing_env_vars(),
            "scopes": list(SCOPES),
            "account_requirement": "Requires an Instagram Professional (Business or Creator) account linked to a Facebook Page.",
            "staging_caveat": (
                "Instagram Content Publishing API fetches video bytes from a public HTTPS video_url. "
                "Local WSL2 files are not publicly reachable, so external HTTPS staging is disabled by default "
                "(opt in via TERRAMIND_MEDIA_STAGING_URL) and guided Manual Fallback is always ready."
            ),
            "manual_upload_url": self.manual_upload_url,
            "cost_model": "Free Meta API (requires Meta App Review + optional user-configured HTTPS staging host).",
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
            raise RuntimeError(f"Instagram/Meta OAuth exchange failed ({resp.status}): {data.get('error') or resp.text[:200]}")
        token = data["access_token"]
        # Discover linked Instagram Business/Creator account through Facebook Pages
        pages_resp = self.http(
            "GET",
            f"{GRAPH_BASE}/me/accounts?fields=id,name,instagram_business_account{{id,username}}&access_token={urllib.parse.quote(token)}",
            {},
            None,
            20.0,
        )
        ig_id, ig_user = "", ""
        if pages_resp.status == 200:
            for p in (pages_resp.json().get("data") or []):
                ig = p.get("instagram_business_account") or {}
                if ig.get("id"):
                    ig_id = str(ig["id"])
                    ig_user = str(ig.get("username") or "")
                    break
        return {
            "access_token": token,
            "ig_user_id": ig_id,
            "ig_username": ig_user,
            "scopes": list(SCOPES),
            "expires_at": CredentialVault.compute_expiry_iso(data.get("expires_in", 5_184_000)),
        }

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("access_token")
        if not token:
            raise RuntimeError("No Instagram/Meta token stored.")
        params = urllib.parse.urlencode({
            "grant_type": "fb_exchange_token",
            "client_id": os.environ.get("META_APP_ID", "").strip(),
            "client_secret": os.environ.get("META_APP_SECRET", "").strip(),
            "fb_exchange_token": token,
        })
        resp = self.http("GET", f"{GRAPH_BASE}/oauth/access_token?{params}", {}, None, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"Instagram token refresh failed ({resp.status}): {data.get('error') or resp.text[:200]}")
        merged = dict(credentials)
        merged["access_token"] = data["access_token"]
        merged["expires_at"] = CredentialVault.compute_expiry_iso(data.get("expires_in", 5_184_000))
        return merged

    def check_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("access_token")
        ig_id = credentials.get("ig_user_id")
        if not token:
            return {"connected": False, "status": "DISCONNECTED", "error": "Missing Instagram access token."}
        if not ig_id:
            return {"connected": False, "status": "ERROR", "error": "No Instagram Professional (Business/Creator) account linked to Facebook Page."}
        resp = self.http(
            "GET",
            f"{GRAPH_BASE}/{urllib.parse.quote(str(ig_id))}?fields=id,username,account_type&access_token={urllib.parse.quote(token)}",
            {},
            None,
            20.0,
        )
        data = resp.json()
        if resp.status == 401:
            return {"connected": False, "status": "EXPIRED", "http_status": 401, "error": "Instagram access token expired."}
        if resp.status != 200 or not data.get("id"):
            return {"connected": False, "status": "ERROR", "http_status": resp.status, "error": str(data.get("error") or resp.text[:200])}
        return {
            "connected": True,
            "status": "CONNECTED",
            "account_id": str(data["id"]),
            "account_handle": str(data.get("username") or ""),
            "account_type": str(data.get("account_type") or "instagram_professional"),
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
        ig_id = str(opts.get("ig_user_id") or credentials.get("ig_user_id") or "").strip()
        if not token or not ig_id:
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message="Instagram Professional account not connected.",
                manual_instructions=self.build_manual_fallback(
                    media_path, metadata,
                    "Connect an Instagram Professional account linked to a Facebook Page, or upload manually.",
                ),
            )

        staged_url = str(opts.get("staged_video_url") or "").strip()
        if not staged_url:
            base = self.staging_base_url()
            if base:
                staged_url = f"{base}/{urllib.parse.quote(media_path.name)}"

        if not staged_url or not staged_url.startswith("https://"):
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message=(
                    "Instagram Reels API requires a public HTTPS video_url (external staging is opt-in and "
                    "disabled by default via TERRAMIND_MEDIA_STAGING_URL)."
                ),
                manual_instructions=self.build_manual_fallback(
                    media_path, metadata,
                    "No opt-in public HTTPS media staging URL configured; upload prepared MP4 manually to Instagram Reels.",
                ),
            )

        # Step 1: Create Reels media container
        c_params = urllib.parse.urlencode({
            "media_type": "REELS",
            "video_url": staged_url,
            "caption": str(metadata.get("caption") or metadata.get("description") or "")[:2200],
            "share_to_feed": "true" if opts.get("share_to_feed", True) else "false",
            "access_token": token,
        }).encode("utf-8")
        r1 = self.http("POST", f"{GRAPH_BASE}/{ig_id}/media", {"Content-Type": "application/x-www-form-urlencoded"}, c_params, 30.0)
        d1 = r1.json()
        if r1.status in (401, 429):
            return PublishResult(status="FAILED", http_status=r1.status, error_message=f"Instagram container creation failed ({r1.status}): {d1.get('error') or r1.text[:200]}")
        if r1.status != 200 or not d1.get("id"):
            return PublishResult(status="FAILED", http_status=r1.status, error_message=f"Instagram container creation failed ({r1.status}): {d1.get('error') or r1.text[:200]}")

        creation_id = str(d1["id"])

        # Step 2: Poll container processing status (bounded polling; no infinite loop)
        max_polls = int(opts.get("max_status_polls", 4))
        status_code = "IN_PROGRESS"
        for _ in range(max(1, max_polls)):
            r2 = self.http(
                "GET",
                f"{GRAPH_BASE}/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(token)}",
                {},
                None,
                20.0,
            )
            d2 = r2.json()
            status_code = str(d2.get("status_code") or "").upper()
            if status_code == "FINISHED":
                break
            if status_code in ("ERROR", "EXPIRED"):
                return PublishResult(status="FAILED", http_status=r2.status, error_message=f"Instagram media container processing failed: {d2}")

        if status_code != "FINISHED":
            return PublishResult(status="FAILED", error_message=f"Instagram container {creation_id} not finished (status={status_code}); retry publish.")

        # Step 3: Publish finished container
        pub_params = urllib.parse.urlencode({"creation_id": creation_id, "access_token": token}).encode("utf-8")
        r3 = self.http("POST", f"{GRAPH_BASE}/{ig_id}/media_publish", {"Content-Type": "application/x-www-form-urlencoded"}, pub_params, 30.0)
        d3 = r3.json()
        if r3.status != 200 or not d3.get("id"):
            return PublishResult(status="FAILED", http_status=r3.status, error_message=f"Instagram media_publish failed ({r3.status}): {d3.get('error') or r3.text[:200]}")

        media_id = str(d3["id"])
        return PublishResult(
            status="PUBLISHED",
            http_status=r3.status,
            external_post_id=media_id,
            external_post_url=f"https://www.instagram.com/reel/{media_id}/",
            response_summary=f"Published Instagram Reel {media_id} via 3-step Graph API container flow.",
        )

    def fetch_analytics(self, external_post_id: str, credentials: dict[str, Any]) -> AnalyticsResult:
        token = credentials.get("access_token")
        if not token:
            return AnalyticsResult(platform=self.platform, availability_status="NOT_CONNECTED", notes="Instagram account not connected.")
        if not external_post_id:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="No Instagram media ID recorded.")
        resp = self.http(
            "GET",
            f"{GRAPH_BASE}/{urllib.parse.quote(external_post_id)}/insights?metric=views,likes,comments,shares,saved&access_token={urllib.parse.quote(token)}",
            {},
            None,
            20.0,
        )
        if resp.status != 200:
            return AnalyticsResult(
                platform=self.platform,
                availability_status="API_LIMITED" if resp.status in (401, 403, 429) else "UNAVAILABLE",
                notes=f"Instagram Insights API returned HTTP {resp.status}.",
            )
        metrics: dict[str, Any] = {}
        for item in (resp.json().get("data") or []):
            name = item.get("name")
            vals = item.get("values") or []
            if name and vals:
                metrics[name] = vals[0].get("value")
        return AnalyticsResult(
            platform=self.platform,
            availability_status="AVAILABLE" if metrics else "UNAVAILABLE",
            views=metrics.get("views"),
            likes=metrics.get("likes"),
            comments=metrics.get("comments"),
            shares=metrics.get("shares"),
            saves=metrics.get("saved"),
            notes="Fetched from Instagram Graph API media insights.",
            raw=metrics,
        )
