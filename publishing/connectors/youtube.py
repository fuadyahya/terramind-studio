"""YouTube Shorts official connector — YouTube Data API v3 resumable upload & OAuth 2.0."""
from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path
from typing import Any

from publishing.base import AnalyticsResult, PlatformConnector, PublishResult
from publishing.credentials import CredentialVault

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"

SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)


class YouTubeShortsConnector(PlatformConnector):
    platform = "youtube_shorts"
    display_name = "YouTube Shorts"
    manual_upload_url = "https://studio.youtube.com/"
    required_env_vars = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET")

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "display_name": self.display_name,
            "official_api": "YouTube Data API v3 (Resumable videos.insert)",
            "direct_api_supported": True,
            "manual_fallback_supported": True,
            "oauth_configured": self.is_configured(),
            "missing_env_vars": self.missing_env_vars(),
            "scopes": list(SCOPES),
            "daily_quota_note": "10,000 default units/day; videos.insert costs 1,600 units (~6 uploads/day).",
            "visibility_caveat": "Unverified Google OAuth apps lock API uploads to 'private' until Google audit approval.",
            "manual_upload_url": self.manual_upload_url,
            "cost_model": "Free API quota (subject to Google Cloud OAuth verification for public uploads).",
            "analytics_supported": True,
        }

    def build_oauth_start(self, redirect_uri: str, state: str, code_challenge: str) -> dict[str, Any]:
        client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
        if not client_id:
            return {"configured": False, "missing_env_vars": self.missing_env_vars(), "auth_url": None}
        params = urllib.parse.urlencode({
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })
        return {"configured": True, "auth_url": f"{AUTH_URL}?{params}", "scopes": list(SCOPES)}

    def exchange_code(self, code: str, redirect_uri: str, code_verifier: str) -> dict[str, Any]:
        body = urllib.parse.urlencode({
            "client_id": os.environ.get("YOUTUBE_CLIENT_ID", "").strip(),
            "client_secret": os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip(),
            "code": code,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }).encode("utf-8")
        resp = self.http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"YouTube OAuth token exchange failed ({resp.status}): {data.get('error_description') or data.get('error') or resp.text[:200]}")
        return {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token"),
            "token_type": data.get("token_type", "Bearer"),
            "scopes": str(data.get("scope") or " ".join(SCOPES)).split(),
            "expires_at": CredentialVault.compute_expiry_iso(data.get("expires_in", 3600)),
        }

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        rt = credentials.get("refresh_token")
        if not rt:
            raise RuntimeError("No YouTube refresh_token stored; user must reconnect OAuth account.")
        body = urllib.parse.urlencode({
            "client_id": os.environ.get("YOUTUBE_CLIENT_ID", "").strip(),
            "client_secret": os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip(),
            "refresh_token": rt,
            "grant_type": "refresh_token",
        }).encode("utf-8")
        resp = self.http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"YouTube token refresh failed ({resp.status}): {data.get('error_description') or data.get('error') or resp.text[:200]}")
        merged = dict(credentials)
        merged["access_token"] = data["access_token"]
        merged["expires_at"] = CredentialVault.compute_expiry_iso(data.get("expires_in", 3600))
        return merged

    def check_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("access_token")
        if not token:
            return {"connected": False, "status": "DISCONNECTED", "error": "Missing access token."}
        resp = self.http(
            "GET",
            f"{CHANNELS_URL}?part=snippet,status&mine=true",
            {"Authorization": f"Bearer {token}"},
            None,
            20.0,
        )
        data = resp.json()
        if resp.status == 401:
            return {"connected": False, "status": "EXPIRED", "http_status": 401, "error": "Access token expired or revoked."}
        if resp.status != 200:
            return {"connected": False, "status": "ERROR", "http_status": resp.status, "error": str(data.get("error") or resp.text[:200])}
        items = data.get("items") or []
        if not items:
            return {"connected": False, "status": "ERROR", "error": "Authenticated Google account has no YouTube channel."}
        ch = items[0]
        snip = ch.get("snippet") or {}
        return {
            "connected": True,
            "status": "CONNECTED",
            "account_id": str(ch.get("id") or ""),
            "account_handle": str(snip.get("customUrl") or snip.get("title") or ""),
            "account_type": "youtube_channel",
        }

    def publish_video(
        self,
        media_path: Path,
        metadata: dict[str, Any],
        credentials: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> PublishResult:
        token = credentials.get("access_token")
        if not token:
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message="YouTube account is not connected.",
                manual_instructions=self.build_manual_fallback(media_path, metadata, "YouTube OAuth account not connected."),
            )
        if not media_path.is_file():
            return PublishResult(status="FAILED", error_message=f"Media file missing: {media_path}")

        opts = options or {}
        title = str(metadata.get("title") or "TerraMind Short")[:100]
        desc = str(metadata.get("description") or metadata.get("caption") or "")[:5000]
        hashtags = [str(h).lstrip("#") for h in (metadata.get("hashtags") or []) if str(h).strip()]
        if "Shorts" not in hashtags:
            hashtags.insert(0, "Shorts")
        visibility = str(metadata.get("visibility") or "private").lower()
        if visibility not in ("private", "unlisted", "public"):
            visibility = "private"

        payload = {
            "snippet": {
                "title": title,
                "description": desc,
                "tags": hashtags[:15],
                "categoryId": str(opts.get("category_id") or "27"),
            },
            "status": {
                "privacyStatus": visibility,
                "selfDeclaredMadeForKids": bool(opts.get("made_for_kids", False)),
            },
        }
        file_bytes = media_path.read_bytes()
        init_headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(len(file_bytes)),
            "X-Upload-Content-Type": "video/mp4",
        }
        init_url = f"{UPLOAD_URL}?uploadType=resumable&part=snippet,status"
        init_resp = self.http("POST", init_url, init_headers, json.dumps(payload).encode("utf-8"), 30.0)
        if init_resp.status == 401:
            return PublishResult(status="FAILED", http_status=401, error_message="YouTube OAuth token unauthorized (401); refresh or reconnect required.")
        if init_resp.status in (403, 429):
            err = str(init_resp.json().get("error") or init_resp.text[:220])
            return PublishResult(status="FAILED", http_status=init_resp.status, error_message=f"YouTube API quota/permission limit ({init_resp.status}): {err}")
        if init_resp.status not in (200, 201):
            return PublishResult(status="FAILED", http_status=init_resp.status, error_message=f"YouTube upload session init failed ({init_resp.status}): {init_resp.text[:220]}")

        upload_session_url = init_resp.headers.get("location")
        if not upload_session_url:
            return PublishResult(status="FAILED", http_status=init_resp.status, error_message="YouTube resumable upload did not return a Location header.")

        put_resp = self.http(
            "PUT",
            upload_session_url,
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": "video/mp4",
                "Content-Length": str(len(file_bytes)),
            },
            file_bytes,
            300.0,
        )
        put_data = put_resp.json()
        if put_resp.status not in (200, 201) or not put_data.get("id"):
            return PublishResult(
                status="FAILED",
                http_status=put_resp.status,
                error_message=f"YouTube binary upload failed ({put_resp.status}): {put_data.get('error') or put_resp.text[:220]}",
            )
        vid_id = str(put_data["id"])
        return PublishResult(
            status="PUBLISHED",
            http_status=put_resp.status,
            external_post_id=vid_id,
            external_post_url=f"https://www.youtube.com/shorts/{vid_id}",
            response_summary=f"Uploaded video {vid_id} ({visibility}) via YouTube Data API v3.",
        )

    def fetch_analytics(self, external_post_id: str, credentials: dict[str, Any]) -> AnalyticsResult:
        token = credentials.get("access_token")
        if not token:
            return AnalyticsResult(platform=self.platform, availability_status="NOT_CONNECTED", notes="YouTube account not connected.")
        if not external_post_id:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="No YouTube video ID recorded.")
        resp = self.http(
            "GET",
            f"{VIDEOS_URL}?part=statistics&id={urllib.parse.quote(external_post_id)}",
            {"Authorization": f"Bearer {token}"},
            None,
            20.0,
        )
        if resp.status != 200:
            return AnalyticsResult(
                platform=self.platform,
                availability_status="API_LIMITED" if resp.status in (401, 403, 429) else "UNAVAILABLE",
                notes=f"YouTube statistics API returned HTTP {resp.status}.",
            )
        items = resp.json().get("items") or []
        if not items:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="Video not found via YouTube Data API.")
        stats = items[0].get("statistics") or {}
        return AnalyticsResult(
            platform=self.platform,
            availability_status="AVAILABLE",
            views=int(stats["viewCount"]) if "viewCount" in stats else None,
            likes=int(stats["likeCount"]) if "likeCount" in stats else None,
            comments=int(stats["commentCount"]) if "commentCount" in stats else None,
            notes="Views/likes/comments fetched from YouTube Data API v3 (watch-time & retention require YouTube Analytics OAuth scope yt-analytics.readonly).",
            raw=stats,
        )
