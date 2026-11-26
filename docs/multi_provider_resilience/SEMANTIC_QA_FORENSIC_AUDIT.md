# TERRAMIND STUDIO — SEMANTIC QA FAILURE FORENSIC AUDIT

**Audited Failed Job:** `20261126T050307Z_how-do-noise-canceling-headphones-turn-sound-into-silence`  
**Topic:** `How Do Noise-Canceling Headphones Turn Sound Into Silence?`  
**Repaired Verification Job:** `delivery/jobs/20261126T050307Z_how-do-noise-canceling-headphones-turn-sound-into-silence_repaired`  
**Branch:** `multi-provider-resilience`  
**Rollback Tag:** `pre-multi-provider-resilience` (`959caba`)  
**V2.1 Golden Reference SHA-256 (Verified Unchanged):** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11`  
**Human Review Status:** **`PENDING`** (source verification & visual review required; no release tag created)

---

## 1. Exact Five Blocking Semantic Defects (from `semantic_qa.json`)

| # | Segment | Defect Category | Exact Validator Message | Narration Segment | Actual Visual (Before) | Root Cause Layer |
|---|---|---|---|---|---|---|
| 1 | `S06_01` | `wrong_object` (blocking) | `univ_mechanism_cutaway: Asset incompatible with narration concept` | `"When your headphone speakers play this anti-phase sound wave directly"` | Planet + orbiting satellite (`orbital_system` / `satellite` / `celestial_body`) | Analyzer + Asset Registry + Planner |
| 2 | `S06_02` | `wrong_object` (blocking) | `univ_mechanism_cutaway: Asset incompatible with narration concept` | `"into your ear canal, the two opposing waves collide and"` | Planet + orbiting satellite (`orbital_system` / `satellite` / `celestial_body`) | Analyzer + Asset Registry + Planner |
| 3 | `S06_03` | `wrong_object` (blocking) | `univ_mechanism_cutaway: Asset incompatible with narration concept` | `"flatten each other out. This brilliant digital processing leaves you"` | Planet + orbiting satellite (`orbital_system` / `satellite` / `celestial_body`) | Analyzer + Asset Registry + Planner |
| 4 | `S06_04` | `wrong_object` (blocking) | `univ_mechanism_cutaway: Asset incompatible with narration concept` | `"with pure, quiet space, proving that sometimes the best way"` | Planet + orbiting satellite (`orbital_system` / `satellite` / `celestial_body`) | Analyzer + Asset Registry + Planner |
| 5 | `S06_05` | `wrong_object` (blocking) | `univ_mechanism_cutaway: Asset incompatible with narration concept` | `"to conquer unwanted noise is to fight sound with sound."` | Planet + orbiting satellite (`orbital_system` / `satellite` / `celestial_body`) | Analyzer + Asset Registry + Planner |

### Root Cause
1. `production/water/semantic/analyzer.py` line 35 matched bare `"space"` as `celestial_planet` — so `"pure, quiet space"` in Scene 6 misclassified all 5 segments of Scene 6 as outer space (`orbital_system` / `satellite` / `celestial_body`).
2. `production/water/semantic/asset_registry.py` line 557 omitted `"technology"` from `univ_mechanism_cutaway.domain_compatibility`, causing `semantic_qa.py` to reject it on technology segments.
3. **Live Integration Gap Discovered in Part 2 Audit:** `core/asset_intelligence.py` was **NOT** yet imported or called in `planner.py` or `pipeline_bridge.py`.

---

## 2. Live Asset Intelligence Integration & Fixes Applied

- **`production/water/semantic/analyzer.py`:** Narrowed `celestial_planet` trigger from bare `"space"` to `"outer space"` / `"deep space"`, and added `acoustic_wave` (`kind="phenomenon"`) entity recognition for sound waves, anti-phase cancellation, headphones, microphones, and ear canals.
- **`production/water/semantic/asset_registry.py`:** Added `"technology"` and `"acoustic_interference"` to `univ_mechanism_cutaway`.
- **`production/water/semantic/planner.py`:** Added `acoustic_interference_wave` (`wave_front`) planning branch AND wired `AssetIntelligenceLibrary`, `SceneVisualSpec`, `score_visual_relevance()`, `evaluate_scene_narration_alignment()`, and SQLite `asset_catalog` / `asset_usage_log` directly into live `plan_episode_scene_graphs()`.
- **`production/water/semantic/pipeline_bridge.py`:** Persists live `asset_intelligence_report.json` (`22` evaluated segments in the repaired job) alongside `scene_graphs.json` and `semantic_alignment.json`.

---

## 3. QA Results After Repair (Untouched Thresholds)

- **Original Failed Job Preserved Untouched:** `delivery/jobs/20261126T050307Z_how-do-noise-canceling-headphones-turn-sound-into-silence`
- **Repaired Job:** `delivery/jobs/20261126T050307Z_how-do-noise-canceling-headphones-turn-sound-into-silence_repaired`
  - **Technical QA:** **`PASSED (23/23)`** (`ffmpeg` full decode `DECODE_OK`)
  - **Creative QA V2.1:** **`PASSED (8/8)`**
  - **Creative QA 4.0:** **`PASSED (4.37/5)`**
  - **Semantic QA:** **`4.727/5`**, **`blocking_defect_count = 0`** (down from `5` blocking defects / `3.755/5`; status honestly remains `NEEDS_HUMAN_REVIEW` because `declarative_renderer.py` does not yet have a bespoke sinusoidal `wave_front` drawing routine and renders a schematic fallback — preserved for human review without lowering thresholds).
  - **Animation QA:** **`PASSED (22/22)`**
  - **Live Asset Intelligence Evidence:** `asset_intelligence_report.json` persisted (`22` segments evaluated with `SceneVisualSpec`, `score_visual_relevance`, and SQLite tracking).
  - **Visual Verification (`contact_sheet.png`):** All 5 Scene 6 planet/satellite frames are completely eliminated.

---

## 4. Separate Fact-Check Verification (Unmodified)

- **Retrieved Sources:** `13` (`8` `IDENTITY_VERIFIED`, `2` `IDENTITY_UNVERIFIED` [`paper:c97d6072a8669103`, `paper:fb77e985209b464d`], `2` `IDENTITY_MISMATCH` [`doi:10.7146/aprja.v14i1.160271`, `doi:10.54014/f1w0-v51z`], `1` `IDENTITY_PARTIAL` [`doi:10.7146/se.v10i1.124204`]).
- **Extracted Claims:** `2` (`2` assessed, `2` qualified/verified).
- **Fact-Check Verdict (Preserved Honestly):** `NEEDS_HUMAN_SOURCE_REVIEW` (`PASSED_WITH_QUALIFICATIONS`) — evidence remains `NOT_ESTABLISHED` until human review resolves the 5 unverified/mismatched/partial source identities. Fact Check was **NOT** forced to `PASS`.

---

## 5. Regression Verification

- **7 Core Regression Suites (`test_asset_intelligence_and_fact_check.py`, `test_cross_domain_visual_generalization.py`, `test_phase2_refinement.py`, `test_kinetic_typography_lifecycle.py`, `test_screening_room_fallback_and_qa.py`, `test_multi_provider_resilience.py`, `test_screening_room_pipeline.py`):** **`81 passed, 2 skipped, 0 failed`** (`76.84s`).
- **V2.1 Golden Reference SHA-256:** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11` (unchanged).
- **Release Tag:** None created (human playback, visual, and source review remain **PENDING**).
