# TerraMind Studio — Topic Radar Implementation (`docs/TOPIC_RADAR_IMPLEMENTATION.md`)

**Modules:** `core/topic_discovery.py`, `production/water/topic_radar.py`, `database/schema.py` (v6), `database/manager.py`, `production/water/site.py`

## 1. Six Supported Categories
- `science` (includes technology & engineering), `history`, `space`, `psychology`, `phenomena`, `story`.

## 2. True Refresh Lifecycle (`refresh_topics`)
Every click of Refresh executes a distinct `refresh_request_id` persisted in SQLite `topic_refresh_requests`:
1. Bypasses cache and archives unsaved prior suggestions.
2. Rotates query cursors (`refresh_index`) across real external sources: **OpenAlex** (`/works`), **Crossref** (`/works`), and **Wikipedia** (`/w/api.php`).
3. Runs paraphrase-aware semantic deduplication (`compute_semantic_topic_similarity` combining stemmed tokens, synonym normalization, and 4-gram cosine similarity) against all produced, saved, rejected, archived, and active topics.
4. Enriches every card with all 15 metadata fields (`discovered_at`, `audience_interest_estimate` explicitly marked `estimate_not_analytics=True`, `suggested_visual_treatment`, `recommended_duration_seconds`, traceable `source_refs`).
5. **No Fake Novelty:** If zero new non-duplicate topics remain across live & reserve pools, returns explicit `status = "NO_NEW_QUALIFIED_TOPICS"` instead of recycling old cards.

## 3. Lifecycle States & Duplicate-Click Protection
- Lifecycle states: `DISCOVERED`, `SUGGESTED`, `REVIEWED`, `SELECTED`, `SAVED`, `RESEARCHING`, `SCRIPTING`, `IN_PRODUCTION`, `PRODUCING`, `COMPLETED`, `PRODUCED`, `ARCHIVED`, `REJECTED`, `DUPLICATE`, `BLOCKED`, `EXPIRED`.
- `/api/radar/refresh` enforces `_RADAR_REFRESH_LOCK` (`HTTP 409` on concurrent duplicate refresh); `/api/radar/suggestions/<id>/produce` enforces atomic `expected_statuses` claim locking.
