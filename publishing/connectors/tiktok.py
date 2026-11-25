"""TikTok official connector — Content Posting API v2 (Inbox Draft / Direct Post) + Manual Fallback."""
from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path
from typing import Any

from publishing.base import AnalyticsResult, PlatformConnector, PublishResult
from publishing.credentials import CredentialVault

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
USER_INFO_URL = "https://open.tiktokapis.com/v2/user/info/"
CREATOR_INFO_URL = "https://open.tiktokapis.com/v2/post/publish/creator_info/query/"
DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
VIDEO_QUERY_URL = "https://open.tiktokapis.com/v2/video/query/"

SCOPES = ("user.info.basic", "video.upload", "video.publish", "video.list")


class TikTokConnector(PlatformConnector):
    platform = "tiktok"
    display_name = "TikTok"
    manual_upload_url = "https://www.tiktok.com/tiktokstudio/upload"
    required_env_vars = ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET")

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "display_name": self.display_name,
            "official_api": "TikTok Content Posting API v2 (Inbox Draft video.upload & Direct Post video.publish)",
            "direct_api_supported": True,
            "direct_post_audit_restricted": True,
            "manual_fallback_supported": True,
            "oauth_configured": self.is_configured(),
            "missing_env_vars": self.missing_env_vars(),
            "scopes": list(SCOPES),
            "requires_watermark_free_export": True,
            "policy_caveat": (
                "Unaudited TikTok apps are locked to SELF_ONLY privacy; TikTok restricts Direct Post audit "
                "approval for internal/personal utility tools. Inbox Draft (video.upload) + guided Manual "
                "Fallback are supported cleanly without watermarks."
            ),
            "manual_upload_url": self.manual_upload_url,
            "cost_model": "Free developer app (subject to TikTok App Review & UX Compliance audit).",
            "analytics_supported": True,
        }

    def build_oauth_start(self, redirect_uri: str, state: str, code_challenge: str) -> dict[str, Any]:
        client_key = os.environ.get("TIKTOK_CLIENT_KEY", "").strip()
        if not client_key:
            return {"configured": False, "missing_env_vars": self.missing_env_vars(), "auth_url": None}
        params = urllib.parse.urlencode({
            "client_key": client_key,
            "scope": ",".join(SCOPES),
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })
        return {"configured": True, "auth_url": f"{AUTH_URL}?{params}", "scopes": list(SCOPES)}

    def exchange_code(self, code: str, redirect_uri: str, code_verifier: str) -> dict[str, Any]:
        body = urllib.parse.urlencode({
            "client_key": os.environ.get("TIKTOK_CLIENT_KEY", "").strip(),
            "client_secret": os.environ.get("TIKTOK_CLIENT_SECRET", "").strip(),
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }).encode("utf-8")
        resp = self.http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"TikTok OAuth exchange failed ({resp.status}): {data.get('error_description') or data.get('error') or resp.text[:200]}")
        return {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token"),
            "open_id": data.get("open_id"),
            "scopes": str(data.get("scope") or "").split(","),
            "expires_at": CredentialVault.compute_expiry_iso(data.get("expires_in", 86400)),
        }

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        rt = credentials.get("refresh_token")
        if not rt:
            raise RuntimeError("No TikTok refresh_token available.")
        body = urllib.parse.urlencode({
            "client_key": os.environ.get("TIKTOK_CLIENT_KEY", "").strip(),
            "client_secret": os.environ.get("TIKTOK_CLIENT_SECRET", "").strip(),
            "grant_type": "refresh_token",
            "refresh_token": rt,
        }).encode("utf-8")
        resp = self.http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body, 25.0)
        data = resp.json()
        if resp.status != 200 or not data.get("access_token"):
            raise RuntimeError(f"TikTok token refresh failed ({resp.status}): {data.get('error_description') or resp.text[:200]}")
        merged = dict(credentials)
        merged["access_token"] = data["access_token"]
        if data.get("refresh_token"):
            merged["refresh_token"] = data["refresh_token"]
        merged["expires_at"] = CredentialVault.compute_expiry_iso(data.get("expires_in", 86400))
        return merged

    def check_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        token = credentials.get("access_token")
        if not token:
            return {"connected": False, "status": "DISCONNECTED", "error": "Missing access token."}
        resp = self.http(
            "POST",
            CREATOR_INFO_URL,
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            b"{}",
            20.0,
        )
        data = resp.json()
        if resp.status == 401:
            return {"connected": False, "status": "EXPIRED", "http_status": 401, "error": "TikTok access token expired."}
        err = data.get("error") or {}
        if resp.status != 200 or (err.get("code") and err.get("code") != "ok"):
            return {"connected": False, "status": "ERROR", "http_status": resp.status, "error": str(err.get("message") or resp.text[:200])}
        cdata = data.get("data") or {}
        return {
            "connected": True,
            "status": "CONNECTED",
            "account_id": str(credentials.get("open_id") or cdata.get("creator_username") or ""),
            "account_handle": str(cdata.get("creator_username") or cdata.get("creator_nickname") or ""),
            "account_type": "tiktok_creator",
            "creator_info": cdata,
        }

    def publish_video(
        self,
        media_path: Path,
        metadata: dict[str, Any],
        credentials: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> PublishResult:
        token = credentials.get("access_token")
        opts = options or {}
        if not token:
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                error_message="TikTok account is not connected; clean watermark-free export prepared for manual upload.",
                manual_instructions=self.build_manual_fallback(
                    media_path, metadata,
                    "TikTok OAuth account not connected (or Direct Post audit unavailable for personal utility apps).",
                ),
            )
        if not media_path.is_file():
            return PublishResult(status="FAILED", error_message=f"Media file missing: {media_path}")

        post_mode = str(opts.get("post_mode") or "inbox_draft").lower()
        privacy_level = str(metadata.get("visibility") or "").strip().upper()
        # TikTok Content Posting UX Guidelines: Direct Post MUST have an explicit user-selected privacy_level!
        if post_mode == "direct_post" and not privacy_level:
            return PublishResult(
                status="FAILED",
                error_message=(
                    "TikTok UX Compliance requires an explicit user-chosen privacy_level "
                    "(PUBLIC_TO_EVERYONE, MUTUAL_FOLLOW_FRIENDS, FOLLOWER_OF_CREATOR, or SELF_ONLY) before Direct Post."
                ),
            )

        # Mandatory pre-publish creator_info query per TikTok Content Posting API specification
        ci_resp = self.http(
            "POST",
            CREATOR_INFO_URL,
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            b"{}",
            20.0,
        )
        ci_data = ci_resp.json()
        if ci_resp.status == 401:
            return PublishResult(status="FAILED", http_status=401, error_message="TikTok access token expired (401).")
        if ci_resp.status == 429:
            return PublishResult(status="FAILED", http_status=429, error_message="TikTok API rate limit reached (429).")
        if ci_resp.status != 200:
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                http_status=ci_resp.status,
                error_message=f"TikTok creator_info/query blocked ({ci_resp.status}); clean export ready for manual upload.",
                manual_instructions=self.build_manual_fallback(media_path, metadata, f"TikTok creator_info/query failed (HTTP {ci_resp.status})."),
            )

        file_bytes = media_path.read_bytes()
        size = len(file_bytes)
        source_info = {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": size,
            "total_chunk_count": 1,
        }
        if post_mode == "direct_post":
            init_url = DIRECT_INIT_URL
            body_obj = {
                "post_info": {
                    "title": str(metadata.get("caption") or metadata.get("title") or "")[:2200],
                    "privacy_level": privacy_level,
                    "disable_comment": not bool(opts.get("allow_comment", False)),
                    "disable_duet": not bool(opts.get("allow_duet", False)),
                    "disable_stitch": not bool(opts.get("allow_stitch", False)),
                    "brand_organic_toggle": bool(opts.get("brand_organic", False)),
                    "brand_content_toggle": bool(opts.get("branded_content", False)),
                    "is_aigc": bool(opts.get("ai_generated_disclosure", True)),
                },
                "source_info": source_info,
            }
        else:
            init_url = INBOX_INIT_URL
            body_obj = {"source_info": source_info}

        init_resp = self.http(
            "POST",
            init_url,
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            json.dumps(body_obj).encode("utf-8"),
            30.0,
        )
        init_data = init_resp.json()
        err_obj = init_data.get("error") or {}
        if init_resp.status in (401, 429):
            return PublishResult(status="FAILED", http_status=init_resp.status, error_message=f"TikTok API returned {init_resp.status}: {err_obj.get('message') or init_resp.text[:200]}")
        if init_resp.status == 403 or err_obj.get("code") in ("unaudited_client_can_only_post_to_private_accounts", "scope_not_authorized", "access_token_invalid"):
            msg = str(err_obj.get("message") or f"TikTok policy/audit gate ({init_resp.status})")
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                http_status=init_resp.status,
                error_message=msg,
                manual_instructions=self.build_manual_fallback(media_path, metadata, msg),
            )
        if init_resp.status != 200 or not (init_data.get("data") or {}).get("upload_url"):
            return PublishResult(status="FAILED", http_status=init_resp.status, error_message=f"TikTok publish init failed ({init_resp.status}): {err_obj.get('message') or init_resp.text[:200]}")

        upload_url = init_data["data"]["upload_url"]
        publish_id = str(init_data["data"].get("publish_id") or "")
        put_resp = self.http(
            "PUT",
            upload_url,
            {
                "Content-Type": "video/mp4",
                "Content-Length": str(size),
                "Content-Range": f"bytes 0-{size - 1}/{size}",
            },
            file_bytes,
            300.0,
        )
        if put_resp.status not in (200, 201, 206):
            return PublishResult(status="FAILED", http_status=put_resp.status, error_message=f"TikTok binary upload failed ({put_resp.status}): {put_resp.text[:200]}")

        if post_mode == "inbox_draft":
            return PublishResult(
                status="REQUIRES_MANUAL_ACTION",
                http_status=put_resp.status,
                external_post_id=publish_id,
                response_summary=f"Uploaded clean watermark-free draft ({publish_id}) to TikTok Creator Inbox.",
                manual_instructions=self.build_manual_fallback(
                    media_path, metadata,
                    "Video uploaded to your TikTok Inbox as a draft; open the TikTok app to review disclosures & finish posting.",
                ),
            )
        return PublishResult(
            status="PUBLISHED",
            http_status=put_resp.status,
            external_post_id=publish_id,
            external_post_url="https://www.tiktok.com/tiktokstudio/content",
            response_summary=f"Published clean watermark-free video via TikTok Direct Post (publish_id={publish_id}, privacy={privacy_level}).",
        )

    def fetch_analytics(self, external_post_id: str, credentials: dict[str, Any]) -> AnalyticsResult:
        token = credentials.get("access_token")
        if not token:
            return AnalyticsResult(platform=self.platform, availability_status="NOT_CONNECTED", notes="TikTok account not connected.")
        if not external_post_id:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="No TikTok video ID recorded.")
        resp = self.http(
            "POST",
            f"{VIDEO_QUERY_URL}?fields=id,view_count,like_count,comment_count,share_count",
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json.dumps({"filters": {"video_ids": [external_post_id]}}).encode("utf-8"),
            20.0,
        )
        if resp.status != 200:
            return AnalyticsResult(
                platform=self.platform,
                availability_status="API_LIMITED" if resp.status in (401, 403, 429) else "UNAVAILABLE",
                notes=f"TikTok Display API video/query returned HTTP {resp.status}.",
            )
        videos = ((resp.json().get("data") or {}).get("videos")) or []
        if not videos:
            return AnalyticsResult(platform=self.platform, availability_status="UNAVAILABLE", notes="TikTok video stats not available for this ID (requires video.list scope & published video_id).")
        v = videos[0]
        return AnalyticsResult(
            platform=self.platform,
            availability_status="AVAILABLE",
            views=v.get("view_count"),
            likes=v.get("like_count"),
            comments=v.get("comment_count"),
            shares=v.get("share_count"),
            notes="Fetched from TikTok Display API v2 video/query.",
            raw=v,
        )
