# TerraMind Water 4.0 Evolution — Phase 0 Baseline Audit Report

**Audit Date:** 2026-11-23  
**Authoritative Workspace:** `/home/fuadyahya/terramind-phase1`  
**Installed Screening Room:** `/home/fuadyahya/apps/TerraMind-ScreeningRoom-v1.3.0` (live PID on `0.0.0.0:8080`)

## 1. Verified Runtime & Hardware
- **OS:** WSL2 Ubuntu 22.04 (`Linux 6.6.87.2-microsoft-standard-WSL2`)
- **CPU / RAM:** Intel Core i7-8650U (4 cores / 8 threads), `7.7 GiB` WSL2 RAM (`6.5 GiB` free), `2.0 GiB` swap. No NVIDIA GPU; `/dev/dri` absent.
- **Toolchain:** Python `3.10.12`, FFmpeg `4.4.2`, Pillow `12.3.0`, Flask `3.1.3`, Node.js `v22.23.5` (via nvm), Pocket TTS installed in app `.venv`.
- **Local LLM:** Ollama serving `qwen2.5:3b` (`1.9 GB`) and `qwen2.5:1.5b` (`986 MB`).
- **ML Image Packages:** `torch`, `diffusers`, `onnxruntime`, `cv2`, `numpy`, `cryptography` are NOT installed. Local diffusion on CPU with 7.7 GiB RAM is impractical for 30-shot renders; therefore Layer 3 AI-assisted illustration uses an honest hardware-aware hybrid design (local Ollama/structured vector-scene blueprint synthesis + optional local diffusion hook with guaranteed Layer 1+2 procedural/asset-library fallback).

## 2. Existing Architecture & Protected Assets
- **Renderer:** `water-4.0-cinematic-2d` (`production/water/cinematic_2d.py`, `episode.py`, `render.py`, `creative_qa.py`, `pipeline.py`, `site.py`, `index.html`).
- **Database:** SQLite WAL at `database/terramind.db`, currently **Schema v3** (`11` tables: `episodes`, `topics`, `production_jobs`, `agent_executions`, `model_usage`, `publishing_records`, `platform_status`, `analytics_records`, `audio_productions`, `approvals`, `schema_migrations`). Contains `9` jobs (`8` completed, `0` approvals). Requires backward-compatible **Schema v4** migration after online `.backup()`.
- **Baseline Regression Tests:** `1,107 passed, 0 failed, 8 skipped, 32 subtests passed` (incl. 8 Node.js UI harness tests in `tests/test_screening_room_ui.py`).
- **Protected Test Contracts:**
  - `tests/test_database.py` verifies `create_publishing_drafts()` creates legacy drafts for `{youtube_shorts, x, facebook_reels}`.
  - `tests/test_screening_room_review.py` verifies `/api/episodes/<id>/publish`, `/api/episodes/<id>/upload`, `/api/publish`, `/api/youtube` remain 404.
  - `tests/test_screening_room_ui.py` inspects `production/water/index.html` inline script & text invariants; all new Screening Room Evolution UI modules will be cleanly mounted via `/static/studio_evolution.js` + `/static/studio_evolution.css` and dedicated `/api/radar/*`, `/api/library/*`, `/api/distribution/*` routes while enforcing strict human approval (`auto_publish_allowed = False`).

## 3. Baseline Water 4.0 Visual Uniqueness Gap
- Prior Water 4.0 benchmark episodes (`Earthquakes`, `Ancient Roman Roads`, `Semiconductors`) produced `30–32` shots (`60–64` beats) with `0` consecutive repeats, but reused `14–15` domain renderers `2–3×` non-adjacently (`50%–56%` composition repetition ratio).
- **Phase 1 Target:** Achieve **100% within-episode composition uniqueness** by separating reusable assets (`asset_library.py`) from finished scene compositions, introducing 18 narration-driven compositional archetypes (`uniqueness.py` + `cinematic_2d.py`), evaluating local AI illustration (`ai_illustration.py`), and running a 4-signal pairwise Visual Similarity Audit (metadata + renderer + dHash/aHash + spatial structure) with automatic redesign/regeneration integrated into `creative_qa.py`.
