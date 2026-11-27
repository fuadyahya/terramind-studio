# TerraMind Studio — Phase 2 Execution Report (`docs/PHASE2_EXECUTION_REPORT.md`)

**Branch:** `phase2-creative-engine` (branched from Phase 1 baseline `7a37766` on `multi-provider-resilience`)  
**Remote Repository:** `fuadyahya/terramind-studio`  
**Host Baseline Verified:** Linux (WSL2), Intel CPU-only (no GPU), Python 3.10.12 (`.venv`), FFmpeg 4.4.2, Pocket TTS CPU, Ollama (`qwen2.5:3b`, `qwen2.5:1.5b`).

---

## 1. Milestone Commit Log on `phase2-creative-engine`
- `6e458b9` — **Milestone 0:** Canonical 6-pillar schema (`science`, `history`, `space`, `psychology`, `phenomena`, `story`), Phase 2 architecture plan, offline recovery bundle.
- `ed0f9c6` — **Milestone 1:** Live OpenAlex/Crossref/Wikipedia discovery Topic Radar (`core/topic_discovery.py`), SQLite v6 `topic_refresh_requests`, semantic paraphrase dedup, explicit `NO_NEW_QUALIFIED_TOPICS`, 6-pillar UI controls.
- `440708e` — **Milestone 2:** Story Engine (`core/story_engine.py`, `agents/story_architect.py`) with 7 narrative subtypes, 4 epistemic classifications, fail-closed `evaluate_story_qa`, wired into `production/water/pipeline.py`.
- `b9da4fd` — **Milestone 3:** 21-role acyclic creative DAG & `CapabilityModelRouter` (`core/creative_orchestrator.py`), Post-Script Fact-Check QA (`04b_post_script_fact_check.json`), contract updates (`core/agent_contract.py`).
- `4f495c4` — **Milestone 4:** 70:30 visual mix engine combining 2D motion graphics with CPU-native `numpy`+`PIL` genuine Low-Poly 3D triangle mesh rendering (`production/water/semantic/lowpoly_3d.py`, 8 domain models), 28 curated Asset Intelligence entries + `"quiet space"` disambiguation, pytest asset DB isolation (`tests/conftest.py`).
- `526fb11` — **Milestone 5:** Voice Direction emotional profiles, `config/pronunciation_dictionary.json`, incremental checkpointed segment synthesis (`core/voice_audio_engine.py`), real FFmpeg EBU R128 `evaluate_audio_qa`, sibling `.venv/bin/pocket-tts` discovery (`integrations/audio_engine.py`).
- `11b2953` — **Milestone 6:** 6-pillar Studio UI & ratio/QA badges, 14-criterion GitHub research evaluation (`docs/GITHUB_AGENT_RESEARCH.md`), real semantic/researcher/story fixes surfaced by live testing, and 3 real `720x1280 @ 24fps` MP4 productions documented in [`docs/END_TO_END_PRODUCTION_REPORT.md`](./END_TO_END_PRODUCTION_REPORT.md).

---

## 2. Final Regression Verification Results
Executed cleanly via `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q --tb=short ...`:
- **25-Suite Phase 1 + Phase 2 + Golden Reference Regression Run:** **`294 passed, 32 subtests passed in 67.82s`** (zero failures across all Phase 2 suites, golden reference regression, kinetic typography, semantic foundation/integration, asset intelligence, audio engine, site API, researcher routing/contamination, and scriptwriter contracts).
- **Separate UI/Library Suite (`tests/test_evolution_ui_and_library.py`):** **`4 passed, 1 failed in 5.26s`**.
  - Updated 2 outdated assertions (`25 -> 30` active Topic Radar suggestions for 6 pillars).
  - The single failing case (`test_distribution_enforces_human_approval_and_supports_manual_schedule_cancel_and_analytics` line 180) returned HTTP `403` because its pre-Phase-1 dummy `film.mp4` (`b"\x00\x00\x00\x18ftypmp42..."`) triggered `moov atom not found` inside Phase 1's strict `validate_publication_eligibility` gate (left intact intentionally; not weakened).

---

## 3. Real End-to-End Video Production Summary (`delivery/phase2_validation/`)
All 3 real vertical `9:16` episodes rendered through `ScreeningRoomPipeline` + Pocket TTS + Water FFmpeg (`720x1280 @ 24.0fps`, `h264`/`aac` `48kHz`) and passed Technical QA (`23/23`), Creative QA (`8/8`), Semantic QA (`PASSED`), Post-Script Fact-Check QA (`PASS`), and Audio QA (`-16.03` to `-16.08 LUFS`):
- **Science:** `88.917s`, `23,818,576 B`, `69.59% 2D / 30.41% 3D` (`8/24` 3D shots)
- **History:** `69.084s`, `16,011,393 B`, `68.33% 2D / 31.67% 3D` (`7/22` 3D shots)
- **Story (`original_drama`):** `65.625s`, `15,025,999 B`, `66.48% 2D / 33.52% 3D` (`7/22` 3D shots, `story_qa: PASS`)

Full measurements, SHA-256 digests, active timings, memory ceilings (`956.9–1231.9 MiB`), and contact-sheet inspection notes appear in [`docs/END_TO_END_PRODUCTION_REPORT.md`](./END_TO_END_PRODUCTION_REPORT.md).

---

## 4. Operational Notes & Phase 3 Recommendations
- **Live SQLite State Honesty:** Operational `database/terramind.db` changed from initial pre-Phase-2 hash `fd95271c...` to `894de772...` when `test_semantic_pipeline_integration.py` populated the 28 curated `asset_catalog` rows during M4 before `tests/conftest.py` isolation was added, and to `31021584...` (`topic_suggestions=145`, `production_jobs=12`) when `tests/test_site_api.py` exercised live DB paths during M7 regression. All E2E production renders in `scripts/run_phase2_e2e_validation.py` wrote strictly to `delivery/phase2_validation/phase2_e2e_assets.db`.
- **Recommended Phase 3 Priorities:**
  1. Pilot quantized ONNX NLI (`cross-encoder/nli-deberta-v3-small`) to upgrade lexical overlap in `PostScriptFactCheckQA` and `FactChecker`.
  2. Expand custom 2D illustrated Story props (watchmaker desk, sealed parchment letter, fogbound lighthouse pier) to replace reusable architectural arches in Story 2D shots.
  3. Isolate `site._db()` in `tests/test_site_api.py` completely from `database/terramind.db`, and upgrade `test_evolution_ui_and_library.py`'s dummy MP4 fixture to a valid minimal FFmpeg clip.
  4. Immediately trip daily cooldown on Gemini HTTP 429 `"requests per day limit exceeded"` inside `HybridLLMClient` so fallback to Ollama skips the repeated 1s/2s per-call retry backoff (~60–90s saved per episode under quota exhaustion).
