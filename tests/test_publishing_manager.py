"""Comprehensive mocked-API tests for TerraMind Multi-Platform Publishing Manager & Analytics (Part 11.4)."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from database import DatabaseManager
from publishing.analytics import AnalyticsManager
from publishing.base import HttpResponse
from publishing.credentials import CredentialVault
from publishing.manager import ApprovalRequiredError, PublishingManager
from publishing.scheduler import PublicationScheduler


class MockRouter:
    """Deterministic programmable HTTP router for all 5 official platform APIs (zero live network calls)."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.fail_x_rate_limit = False
        self.yt_expire_once = False
        self._yt_401_fired = False

    def __call__(self, method: str, url: str, headers=None, body=None, timeout=30.0) -> HttpResponse:
        self.calls.append((method, url))
        # --- YouTube ---
        if "oauth2.googleapis.com/token" in url:
            return HttpResponse(200, {}, json.dumps({
                "access_token": "yt_fresh_tok",
                "refresh_token": "yt_ref_tok",
                "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/youtube.upload",
            }).encode())
        if "googleapis.com/youtube/v3/channels" in url:
            return HttpResponse(200, {}, json.dumps({
                "items": [{"id": "UC_TERRA_01", "snippet": {"title": "TerraMind", "customUrl": "@terramind"}}]
            }).encode())
        if "upload/youtube/v3/videos" in url:
            if self.yt_expire_once and not self._yt_401_fired:
                self._yt_401_fired = True
                return HttpResponse(401, {}, json.dumps({"error": "token expired"}).encode())
            return HttpResponse(200, {"location": "https://upload.example/yt_session_1"}, b"")
        if "upload.example/yt_session_1" in url:
            return HttpResponse(200, {}, json.dumps({"id": "ytVid123"}).encode())
        if "googleapis.com/youtube/v3/videos?part=statistics" in url:
            return HttpResponse(200, {}, json.dumps({
                "items": [{"id": "ytVid123", "statistics": {"viewCount": "1420", "likeCount": "98", "commentCount": "11"}}]
            }).encode())

        # --- TikTok ---
        if "open.tiktokapis.com/v2/post/publish/creator_info/query/" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": {"creator_username": "terramind_edu", "privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]},
                "error": {"code": "ok", "message": ""},
            }).encode())
        if "open.tiktokapis.com/v2/post/publish/inbox/video/init/" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": {"publish_id": "tt_inbox_01", "upload_url": "https://upload.example/tt_bin"},
                "error": {"code": "ok"},
            }).encode())
        if "open.tiktokapis.com/v2/post/publish/video/init/" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": {"publish_id": "tt_direct_02", "upload_url": "https://upload.example/tt_bin"},
                "error": {"code": "ok"},
            }).encode())
        if "upload.example/tt_bin" in url:
            return HttpResponse(201, {}, b"")
        if "open.tiktokapis.com/v2/video/query/" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": {"videos": [{"id": "tt_direct_02", "view_count": 3200, "like_count": 210, "comment_count": 19, "share_count": 42}]}
            }).encode())

        # --- Facebook Page Reels ---
        if "graph.facebook.com" in url and "/video_reels" in url:
            txt = (body or b"").decode("utf-8", errors="ignore")
            if '"start"' in txt:
                return HttpResponse(200, {}, json.dumps({"video_id": "fb_reel_99", "upload_url": "https://rupload.facebook.com/v22/fb_reel_99"}).encode())
            return HttpResponse(200, {}, json.dumps({"success": True, "post_id": "fb_post_99"}).encode())
        if "rupload.facebook.com" in url:
            return HttpResponse(200, {}, json.dumps({"success": True}).encode())
        if "graph.facebook.com" in url and "/video_insights" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": [
                    {"name": "total_video_views", "values": [{"value": 850}]},
                    {"name": "total_video_avg_time_watched", "values": [{"value": 42500}]},
                ]
            }).encode())
        if "graph.facebook.com" in url and "fields=id,name,username" in url:
            return HttpResponse(200, {}, json.dumps({"id": "PAGE_01", "name": "TerraMind Page", "username": "terramindpage"}).encode())

        # --- Instagram Reels ---
        if "graph.facebook.com" in url and "fields=id,username,account_type" in url:
            return HttpResponse(200, {}, json.dumps({"id": "IG_BIZ_01", "username": "terramind_ig", "account_type": "BUSINESS"}).encode())
        if "graph.facebook.com" in url and "/media_publish" in url:
            return HttpResponse(200, {}, json.dumps({"id": "ig_media_77"}).encode())
        if "graph.facebook.com" in url and "/media" in url and method == "POST":
            return HttpResponse(200, {}, json.dumps({"id": "ig_container_77"}).encode())
        if "graph.facebook.com" in url and "fields=status_code,status" in url:
            return HttpResponse(200, {}, json.dumps({"status_code": "FINISHED"}).encode())
        if "graph.facebook.com" in url and "/insights?" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": [
                    {"name": "views", "values": [{"value": 1900}]},
                    {"name": "likes", "values": [{"value": 140}]},
                    {"name": "saved", "values": [{"value": 33}]},
                ]
            }).encode())

        # --- X API v2 ---
        if "api.x.com/2/users/me" in url:
            return HttpResponse(200, {}, json.dumps({"data": {"id": "X_USR_1", "username": "terramind_x"}}).encode())
        if "api.x.com/2/media/upload/initialize" in url:
            if self.fail_x_rate_limit:
                return HttpResponse(429, {}, json.dumps({"detail": "Too Many Requests"}).encode())
            return HttpResponse(200, {}, json.dumps({"data": {"id": "x_med_55"}}).encode())
        if "api.x.com/2/media/upload/x_med_55/append" in url:
            return HttpResponse(204, {}, b"")
        if "api.x.com/2/media/upload/x_med_55/finalize" in url:
            return HttpResponse(200, {}, json.dumps({"data": {"id": "x_med_55", "processing_info": {"state": "succeeded"}}}).encode())
        if url == "https://api.x.com/2/tweets":
            return HttpResponse(201, {}, json.dumps({"data": {"id": "18899001122"}}).encode())
        if "api.x.com/2/tweets/18899001122" in url:
            return HttpResponse(200, {}, json.dumps({
                "data": {"id": "18899001122", "public_metrics": {"impression_count": 640, "like_count": 29, "reply_count": 4, "retweet_count": 7, "bookmark_count": 12}}
            }).encode())

        return HttpResponse(404, {}, f"Unmocked URL: {method} {url}".encode())


class TestPublishingManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = DatabaseManager(self.root / "terramind.db")
        self.jobs_dir = self.root / "jobs"
        self.job_id = "20261123T010000Z_why-do-volcanoes-erupt"
        self.jdir = self.jobs_dir / self.job_id
        self.jdir.mkdir(parents=True, exist_ok=True)
        # Synthetic master MP4 bytes (preserved untouched!)
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"TERRAMIND_MASTER_VIDEO_DATA" * 64
        (self.jdir / "film.mp4").write_bytes(mp4_bytes)
        mp4_sha = hashlib.sha256(mp4_bytes).hexdigest()
        (self.jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 78.0}))
        (self.jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
        (self.jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}))
        (self.jdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_status": "PASSED_VERIFIED", "evidence_gate_passed": True}))
        (self.jdir / "production_report.json").write_text(json.dumps({
            "job_id": self.job_id, "technical_qa_status": "PASSED", "creative_qa_status": "PASSED",
            "duration_seconds": 78.0, "film_sha256": mp4_sha,
        }))
        (self.jdir / "episode.json").write_text(json.dumps({
            "topic": "Why Do Volcanoes Erupt?",
            "pillar": "science",
            "source": "USGS Volcano Hazards Program",
            "scenes": [{"title": "Opening", "narration": "Why can a silent snow-capped peak suddenly explode with molten magma?"}],
        }), encoding="utf-8")
        self.db.start_job(
            job_id=self.job_id,
            topic="Why Do Volcanoes Erupt?",
            pillar="science",
            run_mode="live",
            job_directory=str(self.jdir),
        )
        self.router = MockRouter()
        self.pm = PublishingManager(self.db, self.jobs_dir, http_client=self.router)

    def tearDown(self):
        self.tmp.cleanup()

    def _approve_job(self, reviewer: str = "Fuad"):
        from core.approval_integrity import build_approval_entry, write_canonical_approvals

        self.db.record_approval(self.job_id, "creative_review", "APPROVED", reviewer, notes="Looks sharp")
        e1 = build_approval_entry(
            job_id=self.job_id, gate="creative_review", decision="APPROVED", reviewer=reviewer,
            notes="Looks sharp", job_dir=self.jdir, job_status="VERIFIED",
            creative_report={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8},
        )
        e2 = build_approval_entry(
            job_id=self.job_id, gate="publication", decision="APPROVED", reviewer=reviewer,
            notes="Approved for distribution", job_dir=self.jdir, job_status="VERIFIED",
            creative_report={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8},
        )
        self.db.record_approval(
            self.job_id, "publication", "APPROVED", reviewer, notes="Approved for distribution",
            evidence={"approval_id": e2["approval_id"], "film_sha256": e2["film_sha256"], "production_report_sha256": e2["production_report_sha256"]},
        )
        write_canonical_approvals(self.jdir, self.job_id, [e1, e2])

    def _connect_all_platforms(self):
        self.pm.store_connected_credentials("youtube_shorts", {"access_token": "yt_tok", "refresh_token": "yt_ref", "scopes": ["youtube.upload"]})
        self.pm.store_connected_credentials("tiktok", {"access_token": "tt_tok", "open_id": "tt_open", "scopes": ["video.upload", "video.publish"]})
        self.pm.store_connected_credentials("facebook_reels", {"access_token": "fb_page_tok", "page_id": "PAGE_01", "scopes": ["pages_manage_posts"]})
        self.pm.store_connected_credentials("instagram_reels", {"access_token": "ig_tok", "ig_user_id": "IG_BIZ_01", "scopes": ["instagram_content_publish"]})
        self.pm.store_connected_credentials("x", {"access_token": "x_tok", "refresh_token": "x_ref", "scopes": ["tweet.write", "media.write"]})

    def test_encrypted_vault_security_and_never_exposes_tokens(self):
        vault = CredentialVault(self.root / ".test_vault.key")
        secret = {"access_token": "super_secret_token_abc", "refresh_token": "ref_xyz"}
        enc = vault.encrypt_dict(secret)
        self.assertNotIn("super_secret_token_abc", enc)
        self.assertEqual(vault.decrypt_dict(enc), secret)
        # Tampering must raise ValueError
        tampered = enc[:-4] + ("AAAA" if not enc.endswith("AAAA") else "BBBB")
        with self.assertRaises(ValueError):
            vault.decrypt_dict(tampered)

        # Stored credentials must NEVER appear in API-safe overview responses
        self._connect_all_platforms()
        overview = json.dumps(self.pm.list_platforms_overview())
        for tok in ("yt_tok", "tt_tok", "fb_page_tok", "ig_tok", "x_tok", "encrypted_credentials"):
            self.assertNotIn(tok, overview)

    def test_mandatory_human_approval_blocks_unapproved_publish_and_schedule(self):
        self._connect_all_platforms()
        # No approval -> MUST raise ApprovalRequiredError
        with self.assertRaises(ApprovalRequiredError):
            self.pm.dispatch_publications(
                job_id=self.job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"],
            )
        # Rejected publication gate -> MUST still block!
        self.db.record_approval(self.job_id, "publication", "REJECTED", "Fuad", notes="Not ready")
        with self.assertRaises(ApprovalRequiredError):
            self.pm.dispatch_publications(
                job_id=self.job_id, reviewer="Fuad", mode="SCHEDULED",
                platforms=["youtube_shorts"],
                scheduled_for_local=(datetime.now().astimezone() + timedelta(hours=1)).isoformat(),
            )
        # Zero HTTP upload calls made!
        self.assertFalse(any("upload" in url for _, url in self.router.calls))

    def test_oauth_pkce_flow_and_token_refresh_on_401(self):
        with mock.patch.dict(os.environ, {"YOUTUBE_CLIENT_ID": "cid_test", "YOUTUBE_CLIENT_SECRET": "csec_test"}):
            start = self.pm.start_oauth("youtube_shorts", "http://127.0.0.1:8080/api/distribution/oauth/youtube_shorts/callback")
            self.assertTrue(start["configured"])
            self.assertIn("accounts.google.com/o/oauth2/v2/auth", start["auth_url"])
            self.assertIn("code_challenge=", start["auth_url"])

            cb = self.pm.complete_oauth_callback("youtube_shorts", code="auth_code_1", state=start["state"])
            self.assertEqual(cb["account"]["connection_status"], "CONNECTED")
            self.assertEqual(cb["account"]["account_handle"], "@terramind")

            # Now simulate expired access token returning 401 -> automatic refresh & successful retry!
            self._approve_job()
            self.router.yt_expire_once = True
            res = self.pm.dispatch_publications(
                job_id=self.job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"],
            )
            yt = res["results"]["youtube_shorts"]
            self.assertEqual(yt["status"], "PUBLISHED")
            self.assertEqual(yt["external_post_id"], "ytVid123")
            self.assertIn("youtube.com/shorts/ytVid123", yt["external_post_url"])

    def test_all_5_platforms_policies_tiktok_clean_export_instagram_staging_x_cost_gate(self):
        self._approve_job()
        self._connect_all_platforms()
        master_sha_before = hashlib.sha256((self.jdir / "film.mp4").read_bytes()).hexdigest()

        # 1. X without cost_acknowledged -> honest REQUIRES_MANUAL_ACTION (zero API post!)
        # 2. Instagram without TERRAMIND_MEDIA_STAGING_URL -> honest REQUIRES_MANUAL_ACTION!
        # 3. TikTok inbox_draft -> clean export copy + REQUIRES_MANUAL_ACTION (draft in inbox)
        # 4. Facebook Reels -> PUBLISHED via 3-phase flow
        # 5. YouTube Shorts -> PUBLISHED via resumable flow
        res = self.pm.dispatch_publications(
            job_id=self.job_id,
            reviewer="Fuad",
            mode="NOW",
            platforms=["youtube_shorts", "tiktok", "facebook_reels", "instagram_reels", "x"],
        )
        r = res["results"]
        self.assertEqual(r["youtube_shorts"]["status"], "PUBLISHED")
        self.assertEqual(r["facebook_reels"]["status"], "PUBLISHED")
        self.assertEqual(r["tiktok"]["status"], "REQUIRES_MANUAL_ACTION")
        self.assertNotEqual(Path(r["tiktok"]["export_file_path"]).resolve(), (self.jdir / "film.mp4").resolve())
        self.assertEqual(r["instagram_reels"]["status"], "REQUIRES_MANUAL_ACTION")
        self.assertIn("TERRAMIND_MEDIA_STAGING_URL", r["instagram_reels"]["error_message"])
        self.assertEqual(r["x"]["status"], "REQUIRES_MANUAL_ACTION")
        self.assertIn("pay-per-use", r["x"]["error_message"].lower())

        # Master film.mp4 MUST remain byte-for-byte untouched!
        master_sha_after = hashlib.sha256((self.jdir / "film.mp4").read_bytes()).hexdigest()
        self.assertEqual(master_sha_before, master_sha_after)

        # Now test TikTok Direct Post without privacy_level (must fail UX check) vs WITH explicit privacy_level!
        tt_no_priv = self.pm.dispatch_publications(
            job_id=self.job_id, reviewer="Fuad", mode="NOW", platforms=["tiktok"],
            metadata_by_platform={"tiktok": {"visibility": "", "platform_options": {"post_mode": "direct_post"}}},
        )["results"]["tiktok"]
        self.assertEqual(tt_no_priv["status"], "FAILED")
        self.assertIn("privacy_level", tt_no_priv["error_message"])

        tt_ok = self.pm.dispatch_publications(
            job_id=self.job_id, reviewer="Fuad", mode="NOW", platforms=["tiktok"],
            metadata_by_platform={"tiktok": {"visibility": "PUBLIC_TO_EVERYONE", "platform_options": {"post_mode": "direct_post"}}},
        )["results"]["tiktok"]
        self.assertEqual(tt_ok["status"], "PUBLISHED")

        # Now test Instagram WITH opt-in HTTPS staged_video_url AND X WITH cost_acknowledged=True!
        res_opt = self.pm.dispatch_publications(
            job_id=self.job_id,
            reviewer="Fuad",
            mode="NOW",
            platforms=["instagram_reels", "x"],
            metadata_by_platform={
                "instagram_reels": {"platform_options": {"staged_video_url": "https://cdn.example.com/staged/film.mp4"}},
            },
            cost_acknowledged_platforms=["x"],
        )["results"]
        self.assertEqual(res_opt["instagram_reels"]["status"], "PUBLISHED")
        self.assertEqual(res_opt["instagram_reels"]["external_post_id"], "ig_media_77")
        self.assertEqual(res_opt["x"]["status"], "PUBLISHED")
        self.assertEqual(res_opt["x"]["external_post_id"], "18899001122")

    def test_partial_failure_independent_retry_and_idempotency(self):
        self._approve_job()
        self._connect_all_platforms()
        self.router.fail_x_rate_limit = True

        # Dispatch YouTube + X together with explicit idempotency token
        first = self.pm.dispatch_publications(
            job_id=self.job_id,
            reviewer="Fuad",
            mode="NOW",
            platforms=["youtube_shorts", "x"],
            cost_acknowledged_platforms=["x"],
            request_idempotency_token="click_001",
        )["results"]
        self.assertEqual(first["youtube_shorts"]["status"], "PUBLISHED")
        self.assertEqual(first["x"]["status"], "FAILED")
        self.assertIn("429", first["x"]["error_message"])

        # Duplicate click with same idempotency token MUST NOT create a second YouTube upload!
        yt_calls_before = sum(1 for _, u in self.router.calls if "upload.example/yt_session_1" in u)
        dup = self.pm.dispatch_publications(
            job_id=self.job_id,
            reviewer="Fuad",
            mode="NOW",
            platforms=["youtube_shorts"],
            request_idempotency_token="click_001",
        )["results"]
        self.assertEqual(dup["youtube_shorts"]["pub_job_id"], first["youtube_shorts"]["pub_job_id"])
        yt_calls_after = sum(1 for _, u in self.router.calls if "upload.example/yt_session_1" in u)
        self.assertEqual(yt_calls_before, yt_calls_after)

        # Clear X rate limit and retry ONLY X -> X succeeds while YouTube stays untouched!
        self.router.fail_x_rate_limit = False
        retried_x = self.pm.retry_publication_job(first["x"]["pub_job_id"])
        self.assertEqual(retried_x["status"], "PUBLISHED")
        self.assertEqual(len(self.db.list_publication_attempts(first["x"]["pub_job_id"])), 2)

    def test_persistent_local_scheduling_restart_survival_cancellation_and_manual_confirm(self):
        self._approve_job()
        self._connect_all_platforms()
        due_local = (datetime.now().astimezone() - timedelta(minutes=2)).isoformat()
        future_local = (datetime.now().astimezone() + timedelta(hours=3)).isoformat()

        due_res = self.pm.dispatch_publications(
            job_id=self.job_id, reviewer="Fuad", mode="SCHEDULED",
            platforms=["youtube_shorts"], scheduled_for_local=due_local,
        )["results"]["youtube_shorts"]
        fut_res = self.pm.dispatch_publications(
            job_id=self.job_id, reviewer="Fuad", mode="SCHEDULED",
            platforms=["facebook_reels"], scheduled_for_local=future_local,
        )["results"]["facebook_reels"]
        self.assertEqual(due_res["status"], "SCHEDULED")
        self.assertEqual(fut_res["status"], "SCHEDULED")

        # Cancel the future scheduled job
        cancelled = self.pm.cancel_scheduled_job(fut_res["pub_job_id"])
        self.assertEqual(cancelled["status"], "CANCELLED")

        # Simulate full server restart with brand-new DatabaseManager + PublishingManager + Scheduler
        db_restarted = DatabaseManager(self.root / "terramind.db")
        pm_restarted = PublishingManager(db_restarted, self.jobs_dir, http_client=self.router)
        sched = PublicationScheduler(pm_restarted)
        executed = sched.tick()
        self.assertEqual(len(executed), 1)
        self.assertEqual(executed[0]["pub_job_id"], due_res["pub_job_id"])
        self.assertEqual(executed[0]["status"], "PUBLISHED")

        # Manual fallback preparation + explicit manual confirmation
        man = pm_restarted.dispatch_publications(
            job_id=self.job_id, reviewer="Fuad", mode="MANUAL", platforms=["instagram_reels"],
        )["results"]["instagram_reels"]
        self.assertEqual(man["status"], "REQUIRES_MANUAL_ACTION")
        self.assertTrue(man["manual_instructions"]["copyable_caption"])
        confirmed = pm_restarted.mark_manual_published(
            man["pub_job_id"],
            external_post_url="https://www.instagram.com/reel/MANUAL123/",
            notes="Uploaded from phone",
        )
        self.assertEqual(confirmed["status"], "PUBLISHED")
        self.assertEqual(confirmed["external_post_url"], "https://www.instagram.com/reel/MANUAL123/")

    def test_honest_analytics_distinguishes_unavailable_from_real_metrics(self):
        am = AnalyticsManager(self.pm)
        # Before connecting any accounts -> every platform shows NOT_CONNECTED and total_views is None (NOT 0!)
        before = am.get_studio_summary()
        for plat, row in before["platforms"].items():
            self.assertEqual(row["availability_status"], "NOT_CONNECTED")
            self.assertIsNone(row["total_views"])

        # Publish on YouTube & X, then sync real mocked API analytics!
        self._approve_job()
        self._connect_all_platforms()
        self.pm.dispatch_publications(
            job_id=self.job_id, reviewer="Fuad", mode="NOW",
            platforms=["youtube_shorts", "x"], cost_acknowledged_platforms=["x"],
        )
        snaps = am.sync_job_analytics(self.job_id)
        self.assertEqual(len(snaps), 2)
        after = am.get_studio_summary()
        self.assertEqual(after["platforms"]["youtube_shorts"]["availability_status"], "AVAILABLE")
        self.assertEqual(after["platforms"]["youtube_shorts"]["total_views"], 1420)
        self.assertEqual(after["platforms"]["x"]["availability_status"], "AVAILABLE")
        self.assertEqual(after["platforms"]["x"]["total_views"], 640)
        # Unpublished platforms still report UNAVAILABLE / None (never fabricated!)
        self.assertIsNone(after["platforms"]["tiktok"]["total_views"])


if __name__ == "__main__":
    unittest.main()
