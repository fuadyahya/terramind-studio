# TerraMind Water 4.0 Evolution — Architecture, Operator Guide & Rollback Runbook

## 1. Visual Uniqueness Engine (Hybrid Option D)
- **Layer 1**: Existing Water 4.0 handcrafted domain renderers (`production/water/cinematic_2d.py`), strictly capped at **1x per episode** (zero duplicate renderer reuse).
- **Layer 2**: Reusable Visual Asset Library (`production/water/asset_library.py`) separating 14 environments, 14 animated scientific objects, 8 camera angles, 6 character stagings, 6 lighting presets, and **32 distinct Compositional Archetypes** so consistent characters and props can be reused across 30+ shots with zero repeated compositions.
- **Layer 3**: Hardware-aware local AI illustration director (`production/water/ai_illustration.py`) with strict A+C style validation, honest hardware capability probing (CPU/RAM/NVIDIA/diffusers/Ollama), and **zero cloud or paid image APIs**.
- **Multi-Signal Visual Similarity Audit & Auto-Redesign Loop** (`production/water/uniqueness.py`):
  - Signal 1: Renderer & compositional archetype identity check
  - Signal 2: Structural composition metadata similarity (ignoring legitimate asset-ID reuse)
  - Signal 3: 64-bit perceptual dHash + aHash similarity on rendered/decoded frames
  - Signal 4: 8x8 spatial luminance Pearson correlation + 4-quadrant edge-density cosine similarity
  - Integrated pre-encode in `production/water/render.py` (`visual_uniqueness_audit.json`) and post-encode on real decoded MP4 frames in `production/water/creative_qa.py`.

## 2. Topic Radar (`production/water/topic_radar.py`)
- Covers all 5 TerraMind pillars (`science`, `history`, `technology`, `psychology`, `phenomena`), generating 5 scored suggestions per category (**25 initial active cards**) from a deep 75-topic multi-batch pool.
- Weighted transparent scoring across 7 dimensions (`visual_potential`, `source_quality`, `novelty`, `trend_signals`, `educational_value`, `production_feasibility`, `historical_distinctness`).
- When no live external trend API is configured, `trend_signals` is explicitly marked `UNAVAILABLE` (weight `0.0`, remaining weights renormalized transparently — never fabricated).
- **Refresh** archives unsaved cards while preserving `SAVED`, `PRODUCING`, `PRODUCED`, `REJECTED` and immutable `topic_history`, excluding all produced/rejected/near-duplicate angles.
- **One-Click Produce** enforces atomic duplicate-click protection (`PRODUCING` lock) and feeds TerraMind's normal `ScreeningRoomPipeline` (**never auto-publishes**).

## 3. Multi-Platform Publishing Manager (`publishing/`)
- Supports 1 connected account per platform across **YouTube Shorts, TikTok, Facebook Reels, Instagram Reels, and X**.
- **Mandatory Human Approval Gate**: Every dispatch (`Publish Now`, `Schedule`, `Prepare Manual`) requires an `APPROVED` `publication` gate decision in the Screening Room plus explicit reviewer confirmation (`auto_publish_allowed = False`).
- **Encrypted Local Credential Vault** (`publishing/credentials.py`): PBKDF2-HMAC-SHA256 + SHA-256 CTR + Encrypt-then-MAC HMAC-SHA256 (`0600` local key file `.terramind_vault.key`). Tokens are never exposed to browser JS or logs.
- **Official `.env` Keys Required for OAuth Connections** (leave unset to use zero-cost Manual Fallback):
  - YouTube Shorts: `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`
  - TikTok: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`
  - Facebook Reels & Instagram Reels: `META_APP_ID`, `META_APP_SECRET`
  - Instagram Optional HTTPS Media Staging (disabled by default): `TERRAMIND_MEDIA_STAGING_URL`
  - X (Paid API — pay-per-use prepaid credits): `X_CLIENT_ID`, `X_CLIENT_SECRET` (optional for PKCE public client)
- **OAuth Redirect Callback Pattern**: `http://127.0.0.1:8080/api/distribution/oauth/<platform>/callback`

## 4. Database Schema v4 & Safe Rollback Procedure
- Schema v4 (`database/schema.py`, `database/manager.py`) is 100% additive (`topic_suggestions`, `topic_history`, `scene_composition_audits`, `platform_accounts`, `publication_jobs`, `publication_attempts`, `platform_analytics`) and preserves every v1–v3 table and row.
- **Rollback Runbook** (for `/home/fuadyahya/apps/TerraMind-ScreeningRoom-v1.3.0`):
  1. Stop the running Screening Room server process.
  2. Restore pre-upgrade SQLite database from `database/backups/terramind_pre_v4_evolution_<timestamp>.db` -> `database/terramind.db`.
  3. Restore pre-upgrade source directories (`production/water/`, `database/`, `agents/`) from `.backup_v4.0_src/`.
  4. Restart Screening Room via `./start_screening_room.sh`.
  5. Existing MP4 deliverables in `delivery/jobs/` and `.env` are untouched during both upgrade and rollback.
