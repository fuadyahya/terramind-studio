"""Phase 2 Topic Radar True Discovery, Semantic Deduplication & Live Refresh Tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.topic_discovery import (  # noqa: E402
    RADAR_CATEGORIES,
    compute_semantic_topic_similarity,
    discover_live_candidates_for_category,
)
from database import DatabaseManager  # noqa: E402
from production.water import site, topic_radar as tr  # noqa: E402


def test_semantic_dedup_catches_roman_concrete_paraphrases():
    a = "Why Roman Concrete Lasts So Long"
    b = "The Secret Behind Ancient Roman Concrete"
    c = "How Ancient Rome Made Concrete That Survived for Centuries"
    assert compute_semantic_topic_similarity(a, b) >= 0.55
    assert compute_semantic_topic_similarity(a, c) >= 0.55
    assert compute_semantic_topic_similarity(b, c) >= 0.55
    # Unrelated topics must stay low
    assert compute_semantic_topic_similarity(a, "How Do Deep-Sea Hydrothermal Vents Support Life?") < 0.35


def test_explicit_refresh_exhaustion_returns_no_new_qualified_topics_never_recycles(tmp_path: Path):
    db = DatabaseManager(tmp_path / "radar.db")
    radar = tr.TopicRadarManager(db, jobs_dir=tmp_path / "jobs")

    # Exhaust curated space pool (15 items, 5 per batch -> 3 refreshes) with live_discovery=False
    seen: set[str] = set()
    for _ in range(3):
        r = radar.refresh_topics(categories=["space"], per_category=5, live_discovery=False, allow_curated_fallback=True)
        assert r["status"] == "SUCCESS"
        assert r["generated_count"] == 5
        titles = {s["normalized_title"] for s in r["suggestions"]}
        assert not (seen & titles)
        seen.update(titles)

    # 4th refresh with exhausted pool & no live candidates MUST return NO_NEW_QUALIFIED_TOPICS (NEVER recycle!)
    r4 = radar.refresh_topics(categories=["space"], per_category=5, live_discovery=False, allow_curated_fallback=True)
    assert r4["status"] == "NO_NEW_QUALIFIED_TOPICS"
    assert r4["generated_count"] == 0
    assert r4["suggestions"] == []

    refreshes = db.list_topic_refresh_requests(limit=10)
    assert refreshes[0]["status"] == "NO_NEW_QUALIFIED_TOPICS"


def test_refresh_fallback_when_external_apis_fail(tmp_path: Path):
    db = DatabaseManager(tmp_path / "radar_fb.db")
    radar = tr.TopicRadarManager(db, jobs_dir=tmp_path / "jobs")

    def _boom(*args, **kwargs):
        return [], {
            "openalex": {"source": "openalex", "status": "ERROR", "error": "timeout"},
            "wikipedia": {"source": "wikipedia", "status": "ERROR", "error": "timeout"},
            "crossref": {"source": "crossref", "status": "ERROR", "error": "timeout"},
        }

    with patch("production.water.topic_radar.discover_live_candidates_for_category", side_effect=_boom):
        res = radar.refresh_topics(categories=["story"], per_category=5, live_discovery=True, allow_curated_fallback=True)

    assert res["status"] == "SUCCESS"
    assert res["fallback_used"] is True
    assert res["generated_count"] == 5
    assert res["source_status"]["story"]["openalex"]["status"] == "ERROR"
    # Confirm all 15-field enriched card metadata exists
    item = res["suggestions"][0]
    for k in (
        "short_description", "potential_hook", "storytelling_angle", "audience_interest_estimate",
        "estimate_not_analytics", "production_complexity", "recommended_duration_seconds",
        "suggested_visual_treatment", "suggested_title", "suggested_thumbnail_concept", "discovered_at",
    ):
        assert k in item


def test_live_external_discovery_two_consecutive_refreshes_distinct(tmp_path: Path, monkeypatch):
    """REAL live OpenAlex/Crossref/Wikipedia API test verifying genuine distinct results across refreshes."""
    db = DatabaseManager(tmp_path / "radar_live.db")
    radar = tr.TopicRadarManager(db, jobs_dir=tmp_path / "jobs")

    # Quick probe; if offline, skip cleanly instead of faking success
    probe_items, probe_st = discover_live_candidates_for_category("space", refresh_index=1, timeout=4.5)
    if not probe_items:
        pytest.skip(f"Live external discovery unreachable in current network environment: {probe_st}")

    monkeypatch.setattr(site, "_db", lambda: db)
    monkeypatch.setattr(site, "JOBS", tmp_path / "jobs")
    (tmp_path / "jobs").mkdir(parents=True, exist_ok=True)
    client = site.app.test_client()

    r1 = client.post("/api/radar/refresh", json={
        "category": "space",
        "refresh_request_id": "req_live_1",
        "live_discovery": True,
        "allow_curated_fallback": False,
    })
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["refresh_request_id"] == "req_live_1"
    assert d1["generated_count"] >= 1
    titles1 = {x["normalized_title"] for x in d1["suggestions"]}
    assert all(x["source_refs"] for x in d1["suggestions"])

    r2 = client.post("/api/radar/refresh", json={
        "category": "space",
        "refresh_request_id": "req_live_2",
        "live_discovery": True,
        "allow_curated_fallback": False,
    })
    assert r2.status_code == 200
    d2 = r2.get_json()
    assert d2["refresh_request_id"] == "req_live_2"
    if d2["status"] == "SUCCESS":
        titles2 = {x["normalized_title"] for x in d2["suggestions"]}
        assert not (titles1 & titles2)

    hist = client.get("/api/radar/refreshes").get_json()["refreshes"]
    assert {h["refresh_request_id"] for h in hist} >= {"req_live_1", "req_live_2"}
    assert set(RADAR_CATEGORIES) == {"science", "history", "space", "psychology", "phenomena", "story"}
