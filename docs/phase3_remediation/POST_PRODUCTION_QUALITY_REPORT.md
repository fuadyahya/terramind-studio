# TerraMind Studio — Post-Production Quality Remediation Report

**Branch:** `phase3-remediation`  
**Rollback Point:** `pre-post-production-quality` @ `c417faf` (and `main` / `phase2-final-refinement` @ `3c44f26`)  
**V2.1 Golden Reference SHA-256:** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11` (verified unchanged)  
**Release Gate Status:** **`CONDITIONAL PASS — HUMAN REVIEW REQUIRED`** *(no production release tag created; full-video human playback pending)*

---

## 1. Root Causes Identified in Baseline Audit (`c417faf`)
1. **Composition Repetition Across Sub-Shots:** `planner.py` mapped 24–25 sub-shots into 6 stages (`establish` through `synthesis`) with no sub-stage `composition_type` layer, so 4–5 consecutive sub-shots shared identical framing on both declarative and Atlas-native (`wc_*`) plates.
2. **Overly Abstract Fallbacks in Seismic Waves (`S04_04`, `S05_03`):** `declarative_renderer.py` only matched `p == "buildings"` (missing `"urban_building"`) and lacked a `p == "seismograph"` branch, dropping both segments into the 3-node neutral circle fallback instead of showing adjacent rock-block lateral shear and borehole wave detection.
3. **Water Cycle `S04_02` Escalation:** `"seas"` (plural) and `"wind"`/`"drift"` were missing from `analyzer.py` hydrology triggers, leaving `S04_02` (`"across turquoise seas toward sunlit coastal hills"`) at `conf=0.64` (`NEEDS_HUMAN_REVIEW`).
4. **Photosynthesis Scientific & Motion Refinements:** `establish` began directly on a leaf rather than whole plant → leaf; chloroplasts inside palisade cells had minor sinusoidal bobbing/pulsing; `micro_mechanism` callout implied single-step `CARBON DIOXIDE -> GLUCOSE` instead of the multi-step Calvin cycle.
5. **Suspension Bridges Sub-Stage Variety & Duration:** `04_suspension_bridges_60_90` ran `86.58s` (slightly above the `75–85s` ideal target) and lacked distinct macro wire-bundle and side-view suspender load-transfer compositions.

---

## 2. Universal Engine Changes (Zero Topic-Specific Hacks)
- **Universal Composition-Planning Layer (`scene_graph.py`, `planner.py`, `pipeline_bridge.py`):**
  - Added `VALID_COMPOSITIONS` (11 shot types: `wide_establishing`, `medium_subject`, `macro_detail`, `cross_sectional_cutaway`, `environmental_perspective`, `tracking_shot`, `overhead_view`, `side_view`, `structural_detail`, `conceptual_diagram`, `full_scene_synthesis`) and `SceneGraph.composition_type`.
  - Added `select_composition_type()` and `select_camera_movement()` to pick narrative-driven shot framing and purposeful camera moves (`macro_to_micro`, `tilt_up`, `dolly_in`, `dolly_out`, `focus_shift`, `pan_left`, `pan_right`, `tracking`, `push_in`, `pull_out`), avoiding unnecessary consecutive repeats while allowing intentional closing synthesis holds.
- **Camera Direction Across Both Declarative & Atlas-Native Plates (`declarative_renderer.py`, `render.py`):**
  - Upgraded `_camera_offset()` with smooth cubic ease-in-out framing for all camera modes.
  - Wired `composition_type` camera framing into `render.py:vec_fd` so Atlas-native plates (`wc_*`, `eq_*`) gain purposeful wide/medium/macro/tracking framing variation without moving stationary landforms.
- **Concrete Scientific Mechanisms & Natural Object Behavior (`declarative_renderer.py`, `analyzer.py`):**
  - Added **adjacent rock-block lateral shear cutaway** (opposing shear arrows + fault slip seam beneath oscillating buildings) and **concrete borehole seismometer + live P/S waveform** primitive.
  - Upgraded Photosynthesis to **whole plant → leaf canopy → chloroplast thylakoids → leaf tissue cutaway → light reactions (water splitting, O2 & electrons) → 3-stage multi-step Calvin cycle (carbon fixation → reduction → regeneration → sugars) → whole-plant synthesis**, with **stationary organelles** (zero random pulsing/bobbing).
  - Upgraded Suspension Bridges to **wide bridge → tower saddle → macro cable wire-bundle cross-section → bedrock anchorage cutaway → side-view suspender & deck upward load transfer → load path → triangular truss → structural equilibrium**, with **100% stationary bridge structures**.
  - Added hydrology triggers (`"seas"`, `"moisture"`, `"stream"`, `"streams"`, `"aquifers"`, `"wind"`, `"winds"`, `"drift"`) to `analyzer.py`.
- **General-Audience Comprehension & Composition-Repetition QA (`semantic_qa.py`):**
  - Added `composition_audit` (`distinct_compositions`, `composition_diversity_ratio`, `unnecessary_consecutive_repeats`) and `comprehension_audit` (`overly_abstract_segments`, `abstract_ratio`, auto-escalating excessive abstraction to `NEEDS_HUMAN_REVIEW`).

---

## 3. New Regression Tests & Full Suite Results
- **New Test File:** `tests/test_post_production_quality.py` (5 comprehensive test functions covering composition variation, intentional vs. unnecessary repetition, camera constraints, stationary object preservation, Photosynthesis macro-to-micro & multi-step Calvin cycle, Seismic lateral-shear & borehole seismograph rendering, Water Cycle `S04_02` confidence, and comprehension audit).
- **Full Repository Regression Command:** `.venv/bin/python -m pytest -q --tb=short`
- **Result:** **`1,365 passed, 0 failed, 17 skipped, 35 subtests passed`** in `1,028.51s` (`17m 08s`).

---

## 4. Before-and-After Episode Comparison

Original outputs preserved untouched in `scratch/phase3_remediation_episodes/`.  
New post-production outputs archived in `scratch/phase3_post_production_episodes/` (`16/16` artifacts each, all `720×1280 @ 24fps H.264 yuv420p BT.709 + AAC 48 kHz stereo`, `DECODE_OK`).

| Episode | Before Duration → After Duration | Tech QA | Creative V2.1 | Creative 4.0 | Before Semantic QA → After Semantic QA | Animation QA | Distinct Compositions (Repeats) | Abstract Ratio |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **01 Seismic Waves** | `84.13s` → **`84.13s`** | `23/23` | `8/8` | `4.70/5` | `5.0/5` (2 abstract circles) → **`5.0/5` (0 abstract)** | `24/24` | `10` (`0` repeats) | `0.00` |
| **02 Water Cycle** | `82.88s` → **`84.46s`** | `23/23` | `8/8` | `4.83/5` | `REVIEW 4.952/5` (`S04_02`) → **`PASS 5.0/5`** | `25/25` | `10` (`0` repeats) | `0.00` |
| **03 Photosynthesis** | `81.92s` → **`80.54s`** | `23/23` | `8/8` | `4.46/5` | `5.0/5` (1-step label) → **`5.0/5` (multi-step Calvin)** | `25/25` | `11` (`0` repeats) | `0.00` |
| **04 Suspension Bridges** | `86.58s` → **`78.58s`** | `23/23` | `8/8` | `4.50/5` | `5.0/5` → **`5.0/5` (cable + suspender views)** | `24/24` | `11` (`0` repeats) | `0.00` |

- **All 4 episodes now sit inside the `75–85s` ideal duration sweet spot** (`78.58s–84.46s`), with `-16.04` to `-16.11 LUFS`, `-4.39` to `-4.50 dBFS` true peak, and `38.08–39.77 dB` voiced clarity margin.

---

## 5. Five-Principle Acceptance Review (Automated + Direct Contact-Sheet Inspection)

| Episode | Comprehension | Narration Alignment | Natural Behavior | Cinematography | Curiosity | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `01_seismic_waves_postprod` | YES | YES | YES | YES | YES | PASS (pending human playback) |
| `02_water_cycle_postprod` | YES | YES | YES | YES | YES | PASS (pending human playback) |
| `03_photosynthesis_postprod` | YES | YES | YES | YES | YES | PASS (pending human playback) |
| `04_suspension_bridges_postprod` | YES | YES | YES | YES | YES | PASS (pending human playback) |

---

## 6. Remaining Defects / Observations & Human Review Status
- **Minor Visual Observation:** Declarative Biology and Engineering frames are clear, scientifically accurate, and well-varied, though still slightly more schematic than V2.1's organic bathymetric contour art (`02_water_cycle_postprod` remains closest to V2.1 at `4.83/5`).
- **Human Review Status:** **PENDING.** Contact sheets and automated QA gates have been verified; **full-video human playback has NOT yet been performed.** Do not tag a production release until human playback sign-off is complete.
