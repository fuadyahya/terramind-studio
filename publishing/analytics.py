"""Modular Honest Performance Analytics Foundation (Part 7).

Rules:
  - ONLY real platform API data is stored as numeric metrics.
  - Explicitly distinguishes `NOT_CONNECTED`, `UNAVAILABLE`, and `API_LIMITED` from `0`.
  - Records exact collection timestamps (`collected_at`) for every snapshot.
"""
from __future__ import annotations

from typing import Any

from publishing.base import ALL_PLATFORMS, PLATFORM_LABELS
from publishing.manager import PublishingManager


class AnalyticsManager:
    """Syncs and aggregates real per-platform analytics without ever fabricating metrics."""

    def __init__(self, pub_manager: PublishingManager):
        self.pub = pub_manager
        self.db = pub_manager.db

    def sync_job_analytics(self, job_id: str) -> list[dict[str, Any]]:
        """Query official analytics endpoints for every published platform post of `job_id`."""
        pub_jobs = self.db.list_publication_jobs(job_id=job_id, limit=50)
        published = [p for p in pub_jobs if p.get("status") == "PUBLISHED"]
        snapshots: list[dict[str, Any]] = []

        if not published:
            # Record honest NOT_CONNECTED / UNAVAILABLE state if called before any publication
            return []

        for pj in published:
            plat = pj["platform"]
            conn = self.pub.get_connector(plat)
            creds = self.pub._load_decrypted_credentials(plat)
            if not creds:
                rec = {
                    "job_id": job_id,
                    "pub_job_id": pj["pub_job_id"],
                    "platform": plat,
                    "external_post_id": pj.get("external_post_id"),
                    "availability_status": "NOT_CONNECTED",
                    "notes": f"{PLATFORM_LABELS.get(plat, plat)} account is not connected; live analytics unavailable.",
                }
            else:
                try:
                    creds = self.pub._ensure_fresh_credentials(conn, creds)
                    ares = conn.fetch_analytics(str(pj.get("external_post_id") or ""), creds)
                    rec = {
                        "job_id": job_id,
                        "pub_job_id": pj["pub_job_id"],
                        "platform": plat,
                        "external_post_id": pj.get("external_post_id"),
                        "availability_status": ares.availability_status,
                        "views": ares.views,
                        "watch_time_seconds": ares.watch_time_seconds,
                        "average_view_duration": ares.average_view_duration,
                        "retention_pct": ares.retention_pct,
                        "likes": ares.likes,
                        "comments": ares.comments,
                        "shares": ares.shares,
                        "saves": ares.saves,
                        "raw": ares.raw,
                        "notes": ares.notes,
                    }
                except Exception as exc:
                    rec = {
                        "job_id": job_id,
                        "pub_job_id": pj["pub_job_id"],
                        "platform": plat,
                        "external_post_id": pj.get("external_post_id"),
                        "availability_status": "API_LIMITED",
                        "notes": f"Analytics sync failed: {exc}",
                    }
            self.db.record_platform_analytics(rec)
            snapshots.append(rec)
        return snapshots

    def get_studio_summary(self) -> dict[str, Any]:
        """Return honest studio-wide analytics overview across all 5 platforms."""
        accounts = {a["platform"]: a for a in self.db.list_platform_accounts(include_secrets=False)}
        pub_jobs = self.db.list_publication_jobs(limit=500)
        snapshots = self.db.list_platform_analytics(limit=500)

        # Latest snapshot per (job_id, platform)
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for snap in snapshots:
            key = (snap["job_id"], snap["platform"])
            if key not in latest:
                latest[key] = snap

        per_platform: dict[str, dict[str, Any]] = {}
        for plat in ALL_PLATFORMS:
            acc = accounts.get(plat) or {}
            is_conn = acc.get("connection_status") == "CONNECTED"
            plat_pubs = [p for p in pub_jobs if p["platform"] == plat and p["status"] == "PUBLISHED"]
            plat_snaps = [s for (_, p), s in latest.items() if p == plat]
            avail_snaps = [s for s in plat_snaps if s.get("availability_status") == "AVAILABLE"]

            if not is_conn and not avail_snaps:
                avail_state = "NOT_CONNECTED"
            elif avail_snaps:
                avail_state = "AVAILABLE"
            elif plat_pubs:
                avail_state = "UNAVAILABLE"
            else:
                avail_state = "NOT_CONNECTED" if not is_conn else "UNAVAILABLE"

            views_vals = [s["views"] for s in avail_snaps if s.get("views") is not None]
            likes_vals = [s["likes"] for s in avail_snaps if s.get("likes") is not None]
            comments_vals = [s["comments"] for s in avail_snaps if s.get("comments") is not None]
            shares_vals = [s["shares"] for s in avail_snaps if s.get("shares") is not None]
            saves_vals = [s["saves"] for s in avail_snaps if s.get("saves") is not None]

            per_platform[plat] = {
                "platform": plat,
                "display_name": PLATFORM_LABELS[plat],
                "connection_status": acc.get("connection_status", "DISCONNECTED"),
                "availability_status": avail_state,
                "published_count": len(plat_pubs),
                "tracked_snapshots": len(avail_snaps),
                "total_views": sum(views_vals) if views_vals else None,
                "total_likes": sum(likes_vals) if likes_vals else None,
                "total_comments": sum(comments_vals) if comments_vals else None,
                "total_shares": sum(shares_vals) if shares_vals else None,
                "total_saves": sum(saves_vals) if saves_vals else None,
                "last_collected_at": plat_snaps[0]["collected_at"] if plat_snaps else None,
            }

        return {
            "honest_telemetry_notice": (
                "Metrics reflect ONLY verified official platform API responses. "
                "Unconnected accounts or uncollected posts show NOT_CONNECTED / UNAVAILABLE rather than fabricated zeros."
            ),
            "platforms": per_platform,
            "recent_snapshots": list(latest.values())[:50],
        }
