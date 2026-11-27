# TerraMind Studio — Phase 3 Baseline Report (`docs/PHASE3_BASELINE_REPORT.md`)

**Milestone:** M0 — Baseline, Backup & Test Infrastructure  
**Audit Date:** `2026-11-27`  
**Repository:** `/home/fuadyahya/terramind-phase1` (`https://github.com/fuadyahya/terramind-studio`)  
**Phase 3 Branch:** `phase3-qa-stress-release` (created from Phase 2 validated HEAD)

---

## 1. Git & Recovery Bundle Baseline Verification

| Item | Verified Value | Status |
|---|---|---|
| Phase 2 Validated HEAD (`phase2-creative-engine`) | `2a890fc1ec51544153514f168da7e141c88a262e` | **VERIFIED** |
| Protected Baseline (`multi-provider-resilience`) | `7a377664a971c5fe14c3e069a2edb50a59207d4c` | **VERIFIED (UNTOUCHED)** |
| Pre-Phase-3 Working Tree | Clean (no uncommitted work discarded) | **VERIFIED** |
| `git fsck --full` | Exited `0` (`256/256` object directories) | **PASS** |
| Phase 2 Offline Bundle (`git bundle verify`) | `/home/fuadyahya/terramind_recovery/terramind-phase2-baseline-20261126T235028Z.bundle` (`30 refs`, `okay`) | **PASS** |
| Phase 3 Baseline Offline Bundle (`git bundle verify`) | `/home/fuadyahya/terramind_recovery/terramind-phase3-baseline-20261127T053829Z.bundle` (`33 refs`, `okay`) | **PASS** |

---

## 2. Operational Database Backup & Integrity

| Check | Value / Evidence | Status |
|---|---|---|
| Operational DB Path | `database/terramind.db` (`1,196,032 B`) | **VERIFIED** |
| Operational DB Baseline SHA-256 | `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` | **INVARIANT** |
| Phase 3 Baseline Backup | `database/backups/terramind_phase3_baseline_20261127T053829Z.db` (created via `sqlite3.Connection.backup()` from `?mode=ro` URI) | **CREATED** |
| Backup `PRAGMA integrity_check` | `ok` | **PASS** |
| Backup `PRAGMA foreign_key_check` | `[]` (0 violations) | **PASS** |
| Backup Schema Version | `6` (`schema_migrations` 1–6) | **PASS** |

---

## 3. Environment, Hardware & Tooling Inventory

| Component | Measured State |
|---|---|
| Host Hardware | Intel Core i7-8650U @ 1.90GHz (4 cores / 8 threads), CPU-only (no NVIDIA GPU), WSL2 Ubuntu 22.04 |
| Memory & Storage | `7.7 GiB` RAM + `2.0 GiB` swap (`6.8 GiB` available idle), `906 GiB` free on `/dev/sdd` (`6%` used) |
| Python Runtime | `.venv/bin/python` -> Python `3.10.12` |
| FFmpeg / FFprobe | `ffmpeg 4.4.2-0ubuntu0.22.04.1` |
| Ollama Local Models | `ollama 0.40.15` with `qwen2.5:3b` (`1.9 GB`) and `qwen2.5:1.5b` (`986 MB`) installed |
| Pocket TTS | `.venv/bin/pocket-tts` installed |
| Node.js CLI | `node` not installed on host (frontend JS checked via Python static parser + browser subagent execution) |
| `.env` Key Names Audited (values never read/logged) | `GEMINI_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET` |
| Production Policy Config (`config/settings.json`) | `max_concurrency=1`, `max_video_duration_seconds=90`, `resolution=720x1280`, `fps=24`, `allow_fallback=false` (live failover controlled by `LLM_FAILOVER_ENABLED` / pipeline flag), `auto_publish_enabled=false`, `require_human_review_before_publish=true` |

---

## 4. Test Database Isolation Remediation (M0)

During the M0 audit, one remaining default-path leak was detected and fixed:
1. **`core/checkpoint_store.py` (`CheckpointStore.__init__`):** Previously hardcoded `database/terramind.db` when `db_path=None`. Updated to honor `os.environ.get("TERRAMIND_DB_PATH")` before falling back to `database/terramind.db`.
2. **`production/water/site.py` (`api_episode_checkpoints`):** Updated `/api/episodes/<job_id>/checkpoints` to instantiate `CheckpointStore(db_path=db.db_path if db is not None else None)` so injected or `TERRAMIND_DB_PATH` databases are respected consistently.
3. **`tests/conftest.py`:** Session-scoped `autouse=True` fixture sets both `TERRAMIND_DB_PATH` and `TERRAMIND_ASSET_DB_PATH` to isolated `tmp_path_factory` files.
