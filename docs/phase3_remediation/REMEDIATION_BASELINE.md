# TerraMind Studio — Phase 3 Remediation Baseline & Root-Cause Audit

**Date:** 2026-11-25  
**Repository:** `/home/fuadyahya/terramind-phase1`  
**Rollback Baseline:** `main` @ `3c44f26` (tag `phase2-final-refinement`)  
**Isolated Remediation Branch:** `phase3-remediation` (branched from `3c44f26`)  
**V2.1 Golden Reference:** `/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4`  
**Verified Golden SHA-256:** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11`  
**Screening Room & Historical Artifacts:** Untouched (`/home/fuadyahya/apps/TerraMind-ScreeningRoom-v1.3.0`, Phase 2 artifacts, Phase 3 original outputs under `scratch/phase3_release_episodes/`).

---

## 1. Confirmed Defects & Verified Root Causes

### Defect 1 (P0 — Release Blocker): Cross-Domain Visual Leakage in `04_suspension_bridges_p3`
- **Observed Symptom:**
  - Scene 2 (`S02_01–S02_05`, contact sheet frames 5–7) rendered a **Biology Atlas Leaf Canopy** and **Green Chloroplasts** inside an engineering bridge episode.
  - Scene 5 (`S05_01`, `S05_03`, `S05_05`, frames 17–20) rendered **`HISTORICAL ERA TIMELINE`**, **`CAUSAL FEEDBACK LOOP`**, and **`OPTICAL WAVE & SPECTRUM`** legacy panels.
- **Verified Root Causes:**
  1. `production/water/semantic/analyzer.py`: `"heart"` in `_ENTITY_LEXICON` (`biological_cell`) had no figurative-idiom normalization (`"at the heart of"`) and no domain guard. Worse, `_infer_domain_and_mode()` checked `biology` keywords (`"heart"`) *before* `engineering` keywords (`"bridge"`, `"suspension"`), flipping Scene 2's domain to `"biology"` and propagating it via parent-scene context inheritance.
  2. `production/water/semantic/asset_registry.py` + `pipeline_bridge.py`: `offshore_hero_platform` matched Scene 5 in `engineering`, setting `sg.specialized_renderer` non-null; `pipeline_bridge.py:180` therefore set `use_declarative = False` and left `sh["shot_renderer"]` on its original unvalidated legacy `composed:*` panel (`cinematic_era_timeline`, `feedback_loop_equilibrium`, `prism_wave`).

### Defect 2 (P0 — Release Blocker): Semantic QA False Positive (`5.0/5` on Broken Episode)
- **Observed Symptom:** `04_suspension_bridges_p3/semantic_qa.json` reported `PASSED (5.0/5, blocking=0)` despite 7 visibly off-domain frames.
- **Verified Root Cause:** `production/water/semantic/semantic_qa.py` only validated asset-to-extracted-entity consistency without checking:
  - **Gate A:** Episode-domain coherence (flagging off-domain entity/asset hijacks such as `biology` in `engineering`).
  - **Gate B:** Animation execution & natural object behavior (stationary vs. moving object enforcement).
  - **Gate C:** Rendered visual / actual renderer integrity (flagging unrouted legacy `composed:*` panels and preventing a `5.0/5` score whenever blocking defects exist).

### Defect 3 (P1 — Natural Motion Violation): Unmotivated Movement of Stationary Objects
- **Observed Symptom:** `production/water/semantic/planner.py:74` assigned `AnimationSpec(type="oscillation", amplitude=0.6, frequency=1.0)` to `primary_bridge` in normal load-carrying scenes, causing stationary steel bridge towers and spans to oscillate horizontally without physical justification (violating Principle 3).
- **Verified Root Cause:** SceneGraph objects lacked an explicit `motion_class` (`stationary` | `moving`) and natural motion policy separating camera dynamism from physical object animation.

### Defect 4 (P1 — Action Accuracy): Seismic Waves `wrong_action` Mismatches (`S01_05`, `S03_04`, `S05_03`)
- **Observed Symptom:** `01_seismic_waves_p3/semantic_qa.json` failed (`4.85/5`, `3` blocking `wrong_action` defects).
- **Verified Root Causes:**
  1. `analyzer.py:55`: `load_distribution` triggered on generic verbs (`"carry"`, `"compress"`) in geophysics narration without a domain guard.
  2. `planner.py:258`: `best_spec` selection did not verify `reg.check_action_compatibility(m.asset, concept)` before choosing a specialized renderer, allowing `eq_p_vs_s_waves` to be chosen for a `sensor_detection` segment (`S05_03`).

### Defect 5 (P1 — Duration Policy): Incorrect 100–130s Policy & 14 Legacy Test Failures
- **Observed Symptom:** Active config (`core/duration_policy.py`, `config/settings.json`) used `100–130s` (`95–135s` tolerance, `260–345` words), causing 14/1,363 repository tests to fail and violating the official **60–90 seconds (inclusive)** policy (`75–85s` ideal target).
- **Verified Root Cause:** Option B (`100–130s`) was applied in Phase 2 and must be replaced everywhere with the authoritative **60–90s inclusive** policy (`59s` REJECT, `60s` ACCEPT, `75–85s` ACCEPT, `90s` ACCEPT, `91s` REJECT).

### Defect 6 (P2 — Continuity Classifier): False-Positive Motif Jumps on 3/4 Episodes
- **Observed Symptom:** `creative_qa.py:_check_continuity` failed `01_seismic_waves_p3`, `03_photosynthesis_p3`, and `04_suspension_bridges_p3` (`7/8`) due to 4–5 motif-family jumps across hard cuts.
- **Verified Root Cause:** Legacy keyword-based motif bucketing (`earth`/`sky`/`air`/`life`/`human`/`machine`/`abstract`) flips families whenever a topic naturally mentions related elements (e.g., `life -> air` when Photosynthesis mentions atmospheric CO2), ignoring coherent `persistent_world_id` and semantic domain continuity.

---

## 2. Planned Staged Remediation
- **Stage B (P0):** Fix `analyzer.py`, `asset_registry.py`, `pipeline_bridge.py`, and upgrade `semantic_qa.py` to 3 independent gates (Gate A Semantic Planning, Gate B Animation Execution / Natural Motion, Gate C Rendered Visual Validation) + `animation_qa.json`.
- **Stage C (P1):** Add explicit `motion_class` (`stationary` | `moving`) & narration-to-animation contract fields to `scene_graph.py` / `planner.py` / `declarative_renderer.py`, enforce stationary-object stillness, and fix action-compatibility filtering.
- **Stage D (P1):** Restore unified **60–90s inclusive** duration policy across `core/duration_policy.py`, `config/settings.json`, `pipeline.py`, `render.py`, `creative_qa.py`, and all test suites.
- **Stage E (P2):** Refine `creative_qa.py:_check_continuity` to respect coherent semantic world continuity without weakening thresholds, and polish declarative visual craft.
- **Stage F:** Run targeted tests after each stage, then full repository `pytest`.
- **Stage G:** Render and validate 4 new `60–90s` benchmark episodes (`75–85s` target), inspect all contact sheets, complete Five-Principle Acceptance Review, and write `docs/phase3_remediation/PHASE_3_REMEDIATION_REPORT.md` + updated `docs/PRODUCTION_WORKFLOW.md`.
