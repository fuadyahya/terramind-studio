"""Comprehensive tests for TerraMind Topic Radar (Part 4 & Part 11.3)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from database import DatabaseManager
from production.water import topic_radar as tr


class TestTopicRadar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = DatabaseManager(self.root / "terramind.db")
        self.jobs_dir = self.root / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.radar = tr.TopicRadarManager(self.db, jobs_dir=self.jobs_dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_initial_generation_produces_30_scored_suggestions_across_6_pillars(self):
        items = self.radar.ensure_initial_suggestions(probe_live_sources=False)
        self.assertEqual(len(items), 30)

        by_cat: dict[str, list[dict]] = {c: [] for c in tr.CATEGORIES}
        for item in items:
            by_cat[item["category"]].append(item)
            # Every required Part 4.5 topic card field must be present and non-empty
            for field in (
                "suggestion_id", "title", "hook", "synopsis", "why_interesting",
                "narrative_angle", "source_availability", "trend_status", "status",
            ):
                self.assertTrue(item.get(field), f"Missing {field} in {item}")
            self.assertGreater(item["visual_potential"], 0)
            self.assertGreater(item["overall_score"], 50)
            self.assertGreaterEqual(len(item["source_refs"]), 2)
            self.assertEqual(item["status"], "SUGGESTED")

            # Honest unavailable trend signal (never fabricated!)
            bd = item["score_breakdown"]
            self.assertEqual(bd["trend_signals"]["status"], "UNAVAILABLE")
            self.assertIsNone(bd["trend_signals"]["score"])
            self.assertEqual(bd["trend_signals"]["effective_weight"], 0.0)
            # Available effective weights sum transparently to 1.0
            total_w = sum(d["effective_weight"] for d in bd.values())
            self.assertAlmostEqual(total_w, 1.0, places=3)

        for cat in tr.CATEGORIES:
            self.assertEqual(len(by_cat[cat]), 5, f"Expected 5 items for {cat}")

    def test_refresh_generates_genuinely_new_non_duplicate_batch_and_preserves_history(self):
        batch1 = self.radar.ensure_initial_suggestions()
        titles1 = {x["normalized_title"] for x in batch1}
        self.assertEqual(len(titles1), 30)

        # Save one item and reject another before refreshing
        saved_item = batch1[0]
        rejected_item = batch1[1]
        self.radar.set_status(saved_item["suggestion_id"], "SAVED")
        self.radar.set_status(rejected_item["suggestion_id"], "REJECTED")

        res2 = self.radar.generate_batch(replace_unsaved=True)
        self.assertEqual(res2["generated_count"], 30)
        titles2 = {x["normalized_title"] for x in res2["suggestions"]}

        # Zero overlap with batch 1, saved item, or rejected item!
        self.assertEqual(titles1 & titles2, set())
        self.assertNotIn(rejected_item["normalized_title"], titles2)
        self.assertNotIn(saved_item["normalized_title"], titles2)

        # Saved & rejected items retain their exact statuses in DB, and full history is preserved
        self.assertEqual(self.db.get_topic_suggestion(saved_item["suggestion_id"])["status"], "SAVED")
        self.assertEqual(self.db.get_topic_suggestion(rejected_item["suggestion_id"])["status"], "REJECTED")
        hist = self.db.list_topic_history(limit=200)
        self.assertGreaterEqual(len(hist), 62)

        # A third refresh should ALSO produce fresh topics (pool has >=15/category across 6 categories!)
        res3 = self.radar.generate_batch(replace_unsaved=True)
        titles3 = {x["normalized_title"] for x in res3["suggestions"]}
        self.assertEqual(len(titles3), 30)
        self.assertEqual(titles2 & titles3, set())

    def test_existing_episodes_on_disk_and_db_exclude_near_duplicates(self):
        # Put an existing episode on disk AND one in SQLite production_jobs
        jdir = self.jobs_dir / "20261122T190018Z_why-do-volcanoes-erupt"
        jdir.mkdir()
        (jdir / "episode.json").write_text(
            json.dumps({"topic": "Why Do Volcanoes Erupt and Blast Lava?"}),
            encoding="utf-8",
        )
        self.db.start_job(
            job_id="job_existing_gps",
            topic="How Do GPS Satellites Use Einstein Relativity to Locate You?",
            pillar="technology",
            run_mode="live",
            job_directory=str(self.jobs_dir / "job_existing_gps"),
        )

        items = self.radar.ensure_initial_suggestions()
        titles = [x["title"] for x in items]
        self.assertNotIn("Why Do Volcanoes Erupt?", titles)
        self.assertNotIn("How Do GPS Satellites Pinpoint Your Location Using Einstein's Relativity?", titles)

    def test_one_click_produce_atomic_duplicate_click_protection_and_lifecycle(self):
        items = self.radar.ensure_initial_suggestions()
        target = items[0]
        sid = target["suggestion_id"]

        ok1, claimed, msg1 = self.radar.claim_for_production(sid)
        self.assertTrue(ok1, msg1)
        self.assertEqual(claimed["status"], "PRODUCING")

        # Second immediate click must be blocked cleanly!
        ok2, second, msg2 = self.radar.claim_for_production(sid)
        self.assertFalse(ok2)
        self.assertIn("already in production", msg2.lower())
        self.assertEqual(second["status"], "PRODUCING")

        # Completing production transitions cleanly to PRODUCED with linked job_id
        done = self.radar.mark_produced(sid, "job_volcano_001")
        self.assertEqual(done["status"], "PRODUCED")
        self.assertEqual(done["job_id"], "job_volcano_001")

        # Produced topic cannot be re-claimed or re-suggested on refresh
        ok3, _, _ = self.radar.claim_for_production(sid)
        self.assertFalse(ok3)

        # Failed production safely reverts PRODUCING -> SAVED so user can retry manually
        target2 = items[5]
        ok_f, _, _ = self.radar.claim_for_production(target2["suggestion_id"])
        self.assertTrue(ok_f)
        reverted = self.radar.revert_failed_production(target2["suggestion_id"], "Simulated TTS timeout")
        self.assertEqual(reverted["status"], "SAVED")


if __name__ == "__main__":
    unittest.main()
