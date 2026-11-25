"""X (Twitter) official connector — X API v2 OAuth 2.0 PKCE, chunked video upload & pay-per-use cost gate."""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
from pathlib import Path
from typing import Any

from publishing.base import AnalyticsResult, PlatformConnector, PublishResult
from publishing.credentials import CredentialVault

AUTH_URL = "https://x.com/i/oauth2/authorize"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
USERS_ME_URL = "https://api.x.com/2/users/me"
MEDIA_UPLOAD_BASE = "https://api.x.com/2/media/upload"
TWEETS_URL = "https://api.x.com/2/tweets"

SCOPES = ("tweet.read", "tweet.write", "users.read", "media.write", "offline.access")
CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB chunks


class XConnector(PlatformConnector):
    platform = "x"
    display_name = "X"
    manual_upload_url = "https://x.com/compose/post"
    required_env_vars = ("X_CLIENT_ID",)

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "display_name": self.display_name,
            "official_api": "X API v2 (OAuth 2.0 PKCE + Chunked /2/media/upload + POST /2/tweets)",
            "direct_api_supported": True,
            "manual_fallback_supported": True,
            "oauth_configured": self.is_configured(),
            "missing_env_vars": self.missing_env_vars(),
            "scopes": list(SCOPES),
            "requires_cost_acknowledgment": True,
            "cost_model": (
                "PAID API: X API v2 uses pay-per-use prepaid credits (~$0.015 per post; media upload credits apply). "
                "TerraMind requires explicit user cost acknowledgment before every X API post, or use zero-cost Manual Fallback."
            ),
            "manual_upload_url": self.manual_upload_url,
            "analytics_supported": True,
        }

    def build_oauth_start(self, redirect_uri: str, state: str, code_challenge: str) -> dict[str, Any]:
        client_id = os.environ.get("X_CLIENT_ID", "").strip()
        if not client_id:
            return {"configured": False, "missing_env_vars": self.missing_env_vars(), "auth_url": None}
        params = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(SCOPES),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })
        return {"configured": True, "auth_url": f"{AUTH_URL}?{params}", "scopes": list(SCOPES)}

    @staticmethod
    def _token_auth_headers() -> dict[str, str]:
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        cid = os.environ.get("X_CLIENT_ID", "").strip()
        csec = os.environ.get("X_CLIENT_SECRET", "").strip()
        if cid and csec:
            basic = base64.b64encode(f"{cid}:{csec}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {basic}"
        return headers

    def exchange_code(self, code: str, redirect_uri: str, code_verifier: str) -> dict[str, Any]:
        body = urllib.parse.urlencode({
            "code": code,
            "grant_type": "authorization_code",
            "client_id": os.environ.get("X_CLIENT_ID", "").strip(),
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }).encode("utf-8")
        resp = self.http("POST", TOKEN_URL, self._token_auth_headers(), body, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"X OAuth exchange failed ({resp.status}): {data.get('error_description') or data.get('error') or resp.text[:200]}")
        return {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token"),
            "scopes": str(data.get("scope") or " ".join(SCOPES)).split(),
            "expires_at": CredentialVault.compute_expiry_iso(data.get("expires_in", 7200)),
        }

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        rt = credentials.get("refresh_token")
        if not rt:
            raise RuntimeError("No X refresh_token stored (requires offline.access scope).")
        body = urllib.parse.urlencode({
            "refresh_token": rt,
            "grant_type": "refresh_token",
            "client_id": os.environ.get("X_CLIENT_ID", "").strip(),
        }).encode("utf-8")
        resp = self.http("POST", TOKEN_URL, self._token_auth_headers(), body, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"X token refresh failed ({resp.status}): {data.get('error_description') or resp.text[:200]}")
        merged = dict(credentials)
        merged["access_token"] = data["access_token"]
        if data.get("refresh_token"):
            merged["refresh_token"] = data["refresh_token"]
        merged["expires_at"] = CredentialVault.compute_expiry_iso(data.get("expires_in", 7200))
        return merged

    def check_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("access_token")
        if not token:
            return {"connected": False, "status": "DISCONNECTED", "error": "Missing X access token."}
        resp = self.http("GET", USERS_ME_URL, {"Authorization": f"Bearer {token}"}, None, 20.0)
        data = resp.json()
        if resp.status == 401:
            return {"connected": False, "status": "EXPIRED", "http_status": 401, "error": "X access token expired (tokens last ~2h)."}
        if resp.status != 200 or not (data.get("data") or {}).get("id"):
            return {"connected": False, "status": "ERROR", "http_status": resp.status, "error": str(data.get("detail") or resp.text[:200])}
        user = data["data"]
        return {
            "connected": True,
            "status": "CONNECTED",
            "account_id": str(user["id"]),
            "account_handle": f"@{user.get('username', '')}",
            "account_type": "x_account",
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
        if not token:
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message="X account is not connected; zero-cost Manual Fallback package ready.",
                manual_instructions=self.build_manual_fallback(media_path, metadata, "X OAuth account not connected."),
            )
        if not bool(opts.get("cost_acknowledged")):
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message=(
                    "X API v2 uses pay-per-use prepaid credits. Explicit cost acknowledgment is required before "
                    "calling X API, or post manually at zero API cost."
                ),
                manual_instructions=self.build_manual_fallback(
                    media_path, metadata,
                    "X pay-per-use API cost not acknowledged — zero-cost manual post package prepared.",
                ),
            )
        if not media_path.is_file():
            return PublishResult(status="FAILED", error_message=f"Media file missing: {media_path}")

        text = str(metadata.get("caption") or metadata.get("description") or metadata.get("title") or "").strip()
        if len(text) > 280:
            return PublishResult(status="FAILED", error_message=f"X post text length ({len(text)}) exceeds 280 characters.")

        file_bytes = media_path.read_bytes()
        auth_h = {"Authorization": f"Bearer {token}"}

        # 1. Initialize chunked video upload
        r_init = self.http(
            "POST",
            f"{MEDIA_UPLOAD_BASE}/initialize",
            {**auth_h, "Content-Type": "application/json"},
            json.dumps({
                "media_type": "video/mp4",
                "total_bytes": len(file_bytes),
                "media_category": "tweet_video",
            }).encode("utf-8"),
            30.0,
        )
        d_init = r_init.json()
        if r_init.status in (401, 402, 429):
            return PublishResult(status="FAILED", http_status=r_init.status, error_message=f"X media initialize rejected ({r_init.status}): {d_init.get('detail') or r_init.text[:200]}")
        media_id = str((d_init.get("data") or {}).get("id") or d_init.get("media_id_string") or "")
        if r_init.status not in (200, 201, 202) or not media_id:
            return PublishResult(status="FAILED", http_status=r_init.status, error_message=f"X media initialize failed ({r_init.status}): {r_init.text[:200]}")

        # 2. Append chunks
        seg_idx = 0
        for offset in range(0, max(1, len(file_bytes)), CHUNK_SIZE):
            chunk = file_bytes[offset: offset + CHUNK_SIZE]
            r_app = self.http(
                "POST",
                f"{MEDIA_UPLOAD_BASE}/{media_id}/append",
                {**auth_h, "Content-Type": "application/json"},
                json.dumps({
                    "segment_index": seg_idx,
                    "media": base64.b64encode(chunk).decode("ascii"),
                }).encode("utf-8"),
                60.0,
            )
            if r_app.status not in (200, 201, 202, 204):
                return PublishResult(status="FAILED", http_status=r_app.status, error_message=f"X media append chunk {seg_idx} failed ({r_app.status}): {r_app.text[:200]}")
            seg_idx += 1

        # 3. Finalize
        r_fin = self.http("POST", f"{MEDIA_UPLOAD_BASE}/{media_id}/finalize", auth_h, b"", 30.0)
        d_fin = r_fin.json()
        if r_fin.status not in (200, 201, 202):
            return PublishResult(status="FAILED", http_status=r_fin.status, error_message=f"X media finalize failed ({r_fin.status}): {r_fin.text[:200]}")

        proc = (d_fin.get("data") or {}).get("processing_info") or d_fin.get("processing_info")
        if isinstance(proc, dict) and proc.get("state") in ("pending", "in_progress"):
            for _ in range(int(opts.get("max_status_polls", 3))):
                r_st = self.http("GET", f"{MEDIA_UPLOAD_BASE}?command=STATUS&media_id={urllib.parse.quote(media_id)}", auth_h, None, 20.0)
                st_info = (r_st.json().get("data") or {}).get("processing_info") or r_st.json().get("processing_info") or {}
                if st_info.get("state") == "succeeded":
                    break
                if st_info.get("state") == "failed":
                    return PublishResult(status="FAILED", http_status=r_st.status, error_message=f"X video processing failed: {st_info}")

        # 4. Create Post (/2/tweets)
        r_tw = self.http(
            "POST",
            TWEETS_URL,
            {**auth_h, "Content-Type": "application/json"},
            json.dumps({"text": text, "media": {"media_ids": [media_id]}}).encode("utf-8"),
            30.0,
        )
        d_tw = r_tw.json()
        tw_id = str((d_tw.get("data") or {}).get("id") or "")
        if r_tw.status not in (200, 201) or not tw_id:
            return PublishResult(status="FAILED", http_status=r_tw.status, error_message=f"X post creation failed ({r_tw.status}): {d_tw.get('detail') or r_tw.text[:200]}")

        return PublishResult(
            status="PUBLISHED",
            http_status=r_tw.status,
            external_post_id=tw_id,
            external_post_url=f"https://x.com/i/status/{tw_id}",
            response_summary=f"Published X video post {tw_id} via X API v2.",
        )

    def fetch_analytics(self, external_post_id: str, credentials: dict[str, Any]) -> AnalyticsResult:
        token = credentials.get("access_token")
        if not token:
            return AnalyticsResult(platform=self.platform, availability_status="NOT_CONNECTED", notes="X account not connected.")
        if not external_post_id:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="No X post ID recorded.")
        resp = self.http(
            "GET",
            f"{TWEETS_URL}/{urllib.parse.quote(external_post_id)}?tweet.fields=public_metrics",
            {"Authorization": f"Bearer {token}"},
            None,
            20.0,
        )
        if resp.status != 200:
            return AnalyticsResult(
                platform=self.platform,
                availability_status="API_LIMITED" if resp.status in (401, 402, 403, 429) else "UNAVAILABLE",
                notes=f"X API v2 tweet metrics returned HTTP {resp.status}.",
            )
        pm = ((resp.json().get("data") or {}).get("public_metrics")) or {}
        if not pm:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="No public_metrics returned.")
        return AnalyticsResult(
            platform=self.platform,
            availability_status="AVAILABLE",
            views=pm.get("impression_count"),
            likes=pm.get("like_count"),
            comments=pm.get("reply_count"),
            shares=pm.get("retweet_count"),
            saves=pm.get("bookmark_count"),
            notes="Fetched from X API v2 public_metrics.",
            raw=pm,
        )
