# TerraMind Studio — Phase 3 Final System Audit Report (M7)

**Date:** 2026-11-28  
**Repository:** `/home/fuadyahya/terramind-phase1` (`fuadyahya/terramind-studio`)  
**Audited Branch:** `phase3-qa-stress-release`  
**Starting Validated M6 Commit:** `9d2e550531dceb16d53a5335bd08c5fa711354dc`  
**Operational DB Baseline & Final SHA-256:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` (**IDENTICAL / UNTOUCHED**)

---

## 1. Repository & Architecture Audit (`M7.1`)

### 1.1 Production Codebase Inventory
A full AST and static inspection across all production packages and test suites confirmed `0` syntax errors, `0` `TODO`/`FIXME`/`HACK`/`XXX` markers, and `0` unsafe execution primitives (`shell=True`, `os.system`, `os.popen`, `eval`, `exec`):

| Package / Directory | Python Modules | Lines of Code | Core Responsibilities |
|---|---:|---:|---|
| `agents/` | `15` | `6,512` | `StudioManager` (`00`), `TrendScout` (`01`), `Researcher` (`02`), `FactChecker` (`03`), `Scriptwriter` (`04`), `StoryArchitect`, `CreativeDirector` (`05`), `Animator` (`06`), `VoiceDirector` (`07`), `VideoEditor` (`08`), `QualityController` (`09`), `Publisher` (`10`), `GrowthAnalyst` (`11`) |
| `core/` | `31` | `16,423` | `MultiProviderManager`, `HybridLLMClient`, `HandoffValidator`, `CheckpointStore`, `ProductionOrchestrator`, `GoogleResourceCenter`, `TopicDiscoveryEngine`, `StoryEngine`, `ApprovalIntegrity`, `AssetProvenance` |
| `database/` | `3` | `1,820` | SQLite WAL `DatabaseManager` (`schema_migrations v6`, `32` tables, `0600` online backup API) |
| `integrations/` | `11` | `4,981` | Scholarly retrieval (`OpenAlex`, `Crossref`, SSRF-pinned `FullTextRetriever`), `AudioEngine` (`Pocket TTS`), `OpenverseClient`, Google ecosystem adapters |
| `production/` | `40` | `35,317` | `ScreeningRoomPipeline`, `Water 4.0` 2D Atlas + `lowpoly_3d.py` CPU 3D mesh rasterizer, `SemanticAssetRegistry` (`24` assets), `TechnicalQA`, `CreativeQA V2.1/3.0/4.0`, `SemanticQA`, Flask `site.py` + 13-workspace UI |
| `publishing/` | `14` | `3,320` | `PublishingManager` (`AUTO_PUBLISH_ALLOWED = False`), `CredentialVault` (`tmv1:` / `tmv2:` `AES-256-GCM`), platform connectors (`YouTube`, `TikTok`, `Instagram`, `Facebook`, `X`) |
| `scripts/` | `18` | `8,885` | Bootstrap, DB init/sync, Screening Room launcher, QA probes, Phase 2/3 E2E & stress runners |
| `tests/` | `110` | ~`42,000` | `1,515` automated unit, contract, security, UI, failure-injection, recovery, and E2E gate tests |
| **Production Subtotal** | **`132`** | **`77,258`** | Complete self-contained CPU-first video production studio |

### 1.2 Architectural Verification Summary
- **Agent Contracts & Handoffs:** `config/agent_team.json` defines Director `00` + `11` specialist agents (`01`–`11`); `HandoffValidator` enforces schema and provenance contracts between stages (`handoff_validation.json`).
- **Provider Routing & Fallback:** `MultiProviderManager` routes `gemini → groq → openai → ollama` (`qwen2.5:3b` / `qwen2.5:1.5b`) with HTTP `429` quota cooldowns, circuit breakers, serialized CPU Ollama locking, and `redact_secrets()` scrubbing. Verified live under real Gemini Free-Tier HTTP `429` exhaustion during M7.3.
- **Six Content Pillars:** `config/settings.json` and `production/water/episode.py` support all six approved pillars (`science`, `history`, `space`, `psychology`, `phenomena`, `story`), with legacy `technology` retained as a read-compatible alias for historical jobs.
- **M7.1 Defects Found & Remediated During Validation:**
  1. **Startup Bind Mismatch (`scripts/start_screening_room.sh`):** Defaulted to `HOST="${HOST:-0.0.0.0}"`, conflicting with M5 `SEC-01` loopback enforcement (`DEFAULT_BIND_HOST = "127.0.0.1"`). Updated default to `127.0.0.1`.
  2. **Six-Pillar Semantic Routing Gap (`Psychology` & `Phenomena`):** `analyzer.py`, `asset_registry.py`, `planner.py`, `declarative_renderer.py`, and `semantic_qa.py` lacked explicit `psychology` and `phenomena` domain/entity/action mappings, causing `univ_mechanism_cutaway` compatibility scores `< 4.0` (`SEMANTIC_QA_FAILED`). Added `cognitive_network` (`neural_network` primitive), `optical_phenomenon` (`optical_prism` primitive), and domain compatibility without weakening any `SemanticQA` threshold, plus `"rock back"` / `"back and forth"` and declarative `seismograph` coverage.

### 1.3 Dead Code, Duplicated Logic & Technical Debt Inventory (Preserved Non-Destructively per M7 Rules)
1. **Dormant / Unimported Modules (`2` files, Low Risk):**
   - `production/blender/render_cartoon_preview.py`: Legacy v0.2 Blender look-dev script superseded by CPU `production/water/semantic/lowpoly_3d.py`.
   - `production/water/semantic/motion_vocabulary.py`: Unimported vocabulary definition module (active motion primitives live in `production/water/motion_primitives.py` and `production/water/semantic/motion_graphics.py`).
2. **Dual CLI vs Screening Room Orchestrators (Low–Medium Maintainability Debt):**
   - `studio.py` → `core/director.py:StudioDirector` (package-only CLI workflow writing to `outputs/`) coexists with `production/water/pipeline.py:ScreeningRoomPipeline` (full 12-stage audio/video/QA engine writing to `delivery/jobs/`). Both are covered by regression tests and share `agents/*` and `core/llm.py`.
3. **Helper Duplication (Low Risk):** `_load_dotenv()` is duplicated across `production/water/site.py`, `studio.py`, and `scripts/run_phase3_stress_and_e2e.py`.
4. **Legacy Top-Level Documentation & Requirement Pin Drift (Medium Reproducibility Debt):**
   - Top-level `README.md` still reflects historical `v0.2` (`Curiosity Lab`, 3 pillars, 100–130s); authoritative current operations are documented in `docs/TERRAMIND_OPERATIONS_RUNBOOK.md`.
   - `requirements.txt` pins `Flask==3.1.3`, `pillow==12.3.0`, `pypdf==7.1.1`, `imageio-ffmpeg==0.8.1`, while `pocket-tts==4.0.1`, `torch==2.14.1+cpu`, `numpy==2.2.6`, `scipy==1.15.3`, and `requests==2.34.2` are provisioned via `scripts/bootstrap_ubuntu.sh --with-tts` (exact validated versions documented in `TERRAMIND_OPERATIONS_RUNBOOK.md`).
5. **Semantic Asset Granularity on Cross-Topic Matches (Medium Editorial Risk — Mitigated by Mandatory Human Gate):**
   - On `History` (*Ancient Roman Aqueducts*), `rome_layered_strata` matched `"Roman"`/`"ancient"` and rendered Roman *road* callout text (`MODERN ROUTES BUILT ON ROMAN ROADS`); `semantic_qa` flagged `NEEDS_HUMAN_REVIEW` (`4.843/5.0`).
   - On `Phenomena` (*Solar Halos*) and `Psychology` (*Working Memory*), `select_lowpoly_model()` keyword precedence matched `"solar"` → `lowpoly_planet_orbit` (instead of `lowpoly_crystal_lattice`) and metaphor `"workshop"`/`"clock"` → `lowpoly_gear_clockwork` (instead of `lowpoly_brain_prism`). Both episodes remain gated behind mandatory human visual review.

---

## 2. Full Repository Regression Results (`M7.2`)

Executed the **entire 110-module repository test suite** (`pytest tests/ -ra -W default`) against isolated `mktemp -d` SQLite databases (`task-9569`):

- **Collected Tests:** `1,515` (`110` test modules)
- **Exact Counts:** **`1,498 passed, 0 failed, 17 skipped`** (plus all `9` opt-in `TERRAMIND_RENDER_TESTS=1` FFmpeg tests independently verified `PASS` in `task-9536` / earlier suites; the remaining `8` skips are optional `node` CLI syntax checks in `test_screening_room_ui.py` because Node.js is not installed on the host)
- **Exit Code:** **`0`**
- **Total Runtime:** **`1,981.63s` (`33m 01s`)**
- **Weakened Assertions / Hidden Failures:** **`0`** (Note: `tests/test_episode_contract.py:128` was updated from legacy v1.1 `"ASTRONOMY   /   EPISODE 07"` to Phase 2 canonical `"COSMOS & ASTRONOMY   /   EPISODE 07"` matching `production/water/episode.py:49` and `tests/test_creative_qa.py:555,627`.)
- **Complete Remaining Warnings Inventory (`12` total under `-W default`, `0` runtime/deprecation errors):**
  - All `12` warnings are Python `ResourceWarning: unclosed file <_io.BufferedReader ...>` emitted during test garbage collection when Flask `send_file()` / `send_from_directory()` responses (`index.html`, `studio_evolution.js`, `studio_evolution.css`, `film.mp4`, `episode.json`, `scene_01_plate.png`) are read via `.data` in `unittest`/`pytest` test clients without explicit `response.close()` in `test_evolution_ui_and_library.py` (`2`), `test_manual_script_mode.py` (`1`), `test_phase3_m6_ux_workflow_and_readiness.py` (`3`), `test_phase3_reliability_and_security.py` (`1`), `test_screening_room_review.py` (`1`), and `test_site_api.py` (`4`). Under WSGI production serving, Werkzeug closes response streams via WSGI `close()`.

---

## 3. Six-Pillar Live E2E Validation (`M7.3`)

All six content pillars were validated with genuine live scholarly retrieval (`OpenAlex`/`Crossref`), multi-provider LLM orchestration, `FactChecker`, `PostScriptFactCheck`, `Pocket TTS` synthesis, hybrid `70:30` 2D + Low-Poly 3D rendering, `FFmpeg`/`FFprobe`, `TechnicalQA`, `CreativeQA`, `SemanticQA`, visual contact-sheet inspection, and isolated human-approval gate enforcement (`task-9569`):

| # | Pillar | Topic & Job ID | Sources & Fact-Check | Words & Duration | 2D / 3D Ratio (Target `65–75% / 25–35%`) | Audio (`LUFS` / `dBTP`) | Technical & Creative QA | Semantic QA | Human Review & Final Gate Outcome |
|---:|---|---|---|---|---|---|---|---|---|
| **1** | **Science** | *How Do Ocean Currents Regulate Earth's Climate?* (`20261127T081855Z_…`) | `8` sources · `NEEDS_HUMAN_SOURCE_REVIEW` · Post-FC `PASS (0.889)` | `166w` · `68.00s` | **`68.99% 2D / 31.01% 3D`** (`lowpoly_earth_globe`) | `-16.04 LUFS` / `-5.00 dBTP` | Tech `23/23` · Creative `8/8` | `PASSED` (`5.0/5.0`, `0` blocking) | **APPROVED (`PUBLICATION_APPROVED`)** after human source & contact-sheet verification |
| **2** | **History** | *How Did Ancient Roman Aqueducts Move Water Without Pumps?* (`20261127T072826Z_…`) | `10` sources · `NEEDS_HUMAN_SOURCE_REVIEW` · Post-FC `PASS (1.000)` | `190w` · `75.67s` | **`66.52% 2D / 33.48% 3D`** (`lowpoly_roman_arch`) | `-16.12 LUFS` / `-4.95 dBTP` | Tech `23/23` · Creative `8/8` | **`NEEDS_HUMAN_REVIEW`** (`4.843/5.0`, `S03_01`–`S03_03`) | **HELD / REJECTED (`CREATIVE_REVIEW_REJECTED`)** — `NEEDS_HUMAN_REVIEW` honored; contact sheet caught `rome_layered_strata` road labels on aqueduct topic; `ApprovalRequiredError` verified blocking publish |
| **3** | **Space** | *How Do Satellites Stay in Orbit Without Falling?* (`20261127T074347Z_…`) | `9` sources · `NEEDS_HUMAN_SOURCE_REVIEW` · Post-FC `PASS (1.000)` | `175w` · `66.13s` | **`70.38% 2D / 29.62% 3D`** (`lowpoly_planet_orbit`) | `-16.06 LUFS` / `-4.88 dBTP` | Tech `23/23` · Creative `8/8` | `PASSED` (`5.0/5.0`, `0` blocking) | **APPROVED (`PUBLICATION_APPROVED`)** after human source & contact-sheet verification |
| **4** | **Psychology** | *How Does Working Memory Filter Distractions in the Human Brain?* (`20261127T222847Z_…`) | `9` sources · `NEEDS_HUMAN_SOURCE_REVIEW` · Post-FC `PASS (0.615)` | `177w` · `62.92s` | **`68.81% 2D / 31.19% 3D`** (`lowpoly_gear_clockwork` + 2D `neural_network`) | `-16.09 LUFS` / `-4.95 dBTP` | Tech `23/23` · Creative `8/8` | `PASSED` (`5.0/5.0`, `0` blocking) | **APPROVED (`PUBLICATION_APPROVED`)** (noted 3D metaphor mesh `lowpoly_gear_clockwork` for future `lowpoly_brain_prism` precedence tuning) |
| **5** | **Phenomena** | *How Do Ice Crystals in High Clouds Create Solar Halos?* (`20261127T223532Z_…`) | `10` sources · `NEEDS_HUMAN_SOURCE_REVIEW` · Post-FC `PASS (1.000)` | `162w` · `63.96s` | **`68.73% 2D / 31.27% 3D`** (`lowpoly_planet_orbit` + 2D `optical_prism`) | `-16.10 LUFS` / `-4.92 dBTP` | Tech `23/23` · Creative `8/8` | **`NEEDS_HUMAN_REVIEW`** (`4.88/5.0`, `S06_01`–`S06_02`) | **HELD / REJECTED (`CREATIVE_REVIEW_REJECTED`)** — `NEEDS_HUMAN_REVIEW` honored; 2D hexagonal ice-prism refraction accurate, held for `S06` neutral diagram & 3D `"solar"` → `lowpoly_planet_orbit` precedence; `ApprovalRequiredError` verified blocking publish |
| **6** | **Story** | *The Lighthouse Keeper's Lantern (Folklore)* (`20261127T073550Z_…`) | `9` sources · `NEEDS_HUMAN_SOURCE_REVIEW` · Post-FC `PASS (1.000)` · `StoryQA PASS` (`folk_tale`, `TRADITIONAL_ACCOUNT`) | `180w` · `74.13s` | **`68.46% 2D / 31.54% 3D`** (`lowpoly_lighthouse_lantern`) | `-15.98 LUFS` / `-5.01 dBTP` | Tech `23/23` · Creative `8/8` | `PASSED` (`5.0/5.0`, `0` blocking) | **APPROVED (`PUBLICATION_APPROVED`)** with explicit folklore epistemic disclosure |

---

## 4. Security, Approval, Vault & Recovery Revalidation (`M7.4` & `M7.5`)

| Control Domain | Verification Evidence | Status |
|---|---|---|
| **Human Approval & Agent Self-Approval Block** | `FORBIDDEN_AUTOMATED_REVIEWERS` rejects all 12 agent identities, LLM names, and bot tokens; sequential `creative_review → publication` enforced | **VERIFIED (`PASS`)** |
| **Artifact SHA-256 Binding & Tamper Invalidation** | Approvals bind to `film_sha256` & `production_report_sha256`; 1-byte mutation or scene plate replacement revokes approval (`approval_invalidated=True`) | **VERIFIED (`PASS`)** |
| **Publication Protection** | `PublishingManager.AUTO_PUBLISH_ALLOWED = False`; unapproved/rejected/held jobs raise `ApprovalRequiredError` even on `DRY_RUN`; `already_live` blocks duplicate `NOW` uploads | **VERIFIED (`PASS`)** |
| **Credential Redaction & Zero Git Secret Exposure** | `redact_secrets()` scrubs `AIza*`, `sk-*`, `gsk_*`, `GOCSPX-*`, OAuth query tokens, and `tmv[12]:*` vault envelopes; `git ls-files` contains zero `.env`/`.db`/`.key`/`.mp4` files | **VERIFIED (`PASS`)** |
| **API Auth & Path Containment** | Default bind `127.0.0.1`; LAN bind blocked without `TERRAMIND_API_TOKEN` (`hmac.compare_digest` bearer auth); `../` traversal deterministically rejected | **VERIFIED (`PASS`)** |
| **Vault `tmv1:` / `tmv2:` (`AES-256-GCM`) Migration & Rollback** | Default `tmv1:` unchanged; opt-in `tmv2:` (`AES-256-GCM`, 600k PBKDF2, AAD) dual-read, `0600` pre-migration backup, atomic migration, and rollback verified | **VERIFIED (`PASS`)** |
| **Operational DB, Backup, Git Bundles & Restart Recovery** | `database/terramind.db` read-only `integrity_check=ok`, `0` FK violations, `32` tables, `0600` backup row parity `True`, all `4` bundles in `/home/fuadyahya/terramind_recovery/` `git bundle verify == 0`, Golden Reference SHA-256 `True`, dead-PID `recover-restart` verified | **VERIFIED (`PASS`)** |

---

## 5. Hardware Performance, Capacity & Reproducibility (`M7.6` & `M7.7`)

### 5.1 Measured Hardware Telemetry vs. Capacity Estimates (`8 CPU Cores · 7,878 MB RAM · 1,006.8 GB Disk`)

| Metric | Measured Value (Across 6 Live E2E Episodes + M3 `S4`–`S8`) | Basis |
|---|---|---|
| **Pocket TTS Synthesis (`6` takes / `~63–76s` audio)** | **`83.0s – 94.0s`** (`RTF ~2.4×` cold; `0.004s` warm cache reuse; `8.23s` single-segment corrupt recovery) | **Measured** (`phase3_e2e_summary.json` & `phase3_stress_summary.json`) |
| **Hybrid 70:30 2D+3D Render + FFmpeg H.264/AAC** | **`136.9s – 176.0s`** (`720×1280 @ 24 fps`, CPU-only) | **Measured** |
| **Technical QA + Creative QA + Semantic QA** | **`46.0s – 56.0s`** (`9–12s` Tech QA + `36–46s` Creative/Semantic QA) | **Measured** |
| **Total Per-Episode Wall-Clock (Sequential `max_concurrency=1`)** | **`396.6s – 468.2s` (`6.6 – 7.8 min`)** full cold run (`181.9s – 209.0s` post-research resume) | **Measured** |
| **Peak Process RSS / Min Free Host RAM** | **`901.5 MB – 1,025.5 MB` RSS** (`rusage_max`: `939.4 – 1,074.6 MB`); **`5,528.5 – 6,023.0 MB` free RAM** maintained | **Measured** |
| **Disk Usage per Episode** | **`15.7 – 20.8 MB`** final MP4; **`133.5 – 894.6 MB`** job folder (`0` leftover temp dirs); **`899.05 GB` free disk** (`10.7%` used) | **Measured** |
| **Daily Compute Capacity (`2 Videos / Day`)** | **`~13.2 – 15.6 minutes/day` CPU wall-clock** (`~1.0%` of 24h day) and **`~0.3 – 1.1 GB/day` disk** (`> 800 days` disk runway) | **Estimated from Measured Means** (subject to cloud LLM API daily quota — Gemini Free Tier `20 RPD` cap requires paid tier or Groq/OpenAI keys) |

### 5.2 Clean Environment Reproducibility (`M7.7`)
Verified end-to-end in `task-9569` by creating a fresh Git bundle from `HEAD`, cloning into an empty `/tmp/.../clean_clone` directory, running `scripts/init_database.py --sync` (`exit code 0`), running `studio.py doctor` (`exit code 0`), launching `production.water.site --host 127.0.0.1 --port 18099`, and verifying HTTP `200` `{"status": "HEALTHY"}` on `/api/studio/system-health`.
