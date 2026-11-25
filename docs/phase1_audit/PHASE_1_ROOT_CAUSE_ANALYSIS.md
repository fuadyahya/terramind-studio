# Phase 1 — Four-Episode Root Cause Analysis (`PHASE_1_ROOT_CAUSE_ANALYSIS.md`)

**Evidence Base:** Direct inspection of `technical_qa.json`, `creative_qa.json`, `semantic_qa.json`, `asset_selection_report.json`, `audio_mix_report.json`, and 24-frame `contact_sheet.png` across all 4 integrated baseline episodes under `scratch/semantic_integrated_episodes/`.

---

## 1. Cross-Episode Comparative Baseline

| Metric | 01 Seismic Waves | 02 Water Cycle | 03 Photosynthesis | 04 Suspension Bridges |
|---|---:|---:|---:|---:|
| **Duration** | `82.584s` (PASS) | `82.500s` (PASS) | `65.250s` (FAIL `<70s`) | `61.750s` (FAIL `<70s`) |
| **Technical QA** | `23/23` PASS | `23/23` PASS | `22/23` (`duration_window`) | `22/23` (`duration_window`) |
| **Creative QA V2.1** | `8/8` PASS | `8/8` PASS | `6/8` (`hook`, `art_direction`) | `6/8` (`hook`, `art_direction`) |
| **Creative QA 4.0** | `4.68/5` PASS | `4.86/5` PASS | `4.28/5` PASS | `4.29/5` PASS |
| **`reference_style_similarity`** | `4.26/5` | `4.96/5` | `3.47/5` | `3.47/5` |
| **`material_illustration_richness`** | `4.11/5` | `4.71/5` | `3.77/5` | `3.79/5` |
| **Semantic QA** | `4.85/5` (`0` block, 3 rev) | `4.808/5` (`0` block, 4 rev) | `4.764/5` (`2` block, 4 rev) | `4.589/5` (`1` block, 6 rev) |
| **Audio Voiced Margin** | `39.18 dB` (13 Foley) | `37.93 dB` (13 Foley) | `37.93 dB` (11 Foley) | `38.96 dB` (10 Foley) |

---

## 2. Universal Root Causes (Classified by Defect Category)

### A. Semantic Defects — Context Loss on Sub-Shot Fragmentation (**Confirmed Root Cause**)
- **Evidence:** In all 4 episodes, 3–6 shots dropped to `confidence=0.42` (`NEEDS_HUMAN_REVIEW`): e.g. Water Cycle `S01_03` (`"where warm solar rays turn"`), Photosynthesis `S01_03` (`"chemical fuel?"`), Suspension Bridges `S01_01` (`"How can a slender ribbon of steel"`).
- **Root Cause:** `analyze_episode_semantics()` analyzes each 3-second sub-shot clause in isolation without inheriting entities/context from its parent scene narration (`parent_scene_number`), so grammatically incomplete clause fragments lose their subject.

### B. Asset Selection Defects — Registry Compatibility Gap & Uniqueness Overwrite (**Confirmed Root Cause**)
- **Evidence:**
  1. Photosynthesis (`S03_02`, `S03_04`) and Suspension Bridges (`S01_03`) failed Semantic QA with `univ_mechanism_cutaway: Asset incompatible with narration concept` (fixed in `6035a52`, not yet re-rendered).
  2. Contact sheets of Photosynthesis & Suspension Bridges showed `DNA DOUBLE HELIX`, `CORTICAL SYNAPSE WEB`, `OPTICAL WAVE & SPECTRUM`, and `HISTORICAL ERA TIMELINE` on shots 4–24 because `uniqueness.enforce_episode_uniqueness()` overwrote `semantic:` shots before the `6035a52` protection patch.

### C. Visual Representation Defects — Diagrammatic Flatness vs. V2.1 Illustrated World (**Confirmed Root Cause**)
- **Evidence:** Compare `material_illustration_richness` & `reference_style_similarity`:
  - V2.1 Golden Reference: `10,797–22,104` unique colors (180×320), `band_spread 28.9–65.7`, painterly textured strata, specular metal bolts, bathymetric ocean contours.
  - Water Cycle (Atlas-native): `4.71` richness, `4.96` style similarity.
  - Seismic Waves (legacy cartoon `illustrated_assets.py`): `4.11` richness, `4.26` style similarity.
  - Photosynthesis & Suspension Bridges (declarative primitives): `3.77–3.79` richness, `3.47` style similarity — clean vector shapes, but flat fills with minimal texture, atmospheric depth, shadows, or multi-stage visual evolution.

### D. Composition & Depth Defects — Isolated Cards Instead of Evolving Worlds (**Confirmed Root Cause**)
- **Evidence:** In Photosynthesis (`semantic_review_sheet.png`), scenes 1, 2, and 3 rendered nearly identical centered chloroplast ellipses rather than progressing spatially (leaf macro -> mesophyll tissue -> chloroplast cutaway -> thylakoid electron chain -> stroma Calvin cycle -> whole-plant glucose growth).
- **Root Cause:** `planner.py` maps each segment independently to one static primitive archetype (`chloroplast` or `bridge`) without a **scene-level visual progression state** (zoom scale, focus region, cutaway state, active process highlight).

### E. Animation Defects — Decorative Motion vs. Causal Process Evolution (**Likely Root Cause**)
- **Evidence:** Declarative primitives loop periodic `sin(t)` cycles identically across shots (`t=0..1`) rather than advancing physical causality across beats (e.g., load weight pressing deck -> tension pulse racing up hangers -> cable pulling towers -> compression entering bedrock).

### F. Camera & Continuity Defects — Weak Inter-Scene Visual Thread (**Confirmed Root Cause**)
- **Evidence:** Declarative `SceneCamera` applies simple linear pan/zoom offsets without persistent world coordinates or depth-layered parallax transitions connecting shot `N` to shot `N+1`.

### G. Typography & V2.1 Creative QA Contract Mismatch (**Confirmed Root Cause**)
- **Evidence:** Photosynthesis & Suspension Bridges failed V2.1 `hook` (opening scene `narration` lacked `04_script.json` artifact in the standalone runner) and V2.1 `art_direction` (`Subject-specific 2D compositions: 0/6`) because `creative_qa.py` reads legacy `scene.visual_plan.composition` instead of `scene_graphs.json` / `semantic_alignment.json`.

### H. Audio Synchronization (**Working — Preserve**)
- **Evidence:** All 4 episodes achieved `-16.0` to `-16.08 LUFS`, `-4.43` to `-4.50 dBFS` true peak, `37.93–39.18 dB` voiced intelligibility margin, `10–13` domain-matched Foley events, and `<= 0.001s` A/V sync delta. No audio defects found.

### I. Technical & Duration Pacing Defects (**Confirmed Root Cause**)
- **Evidence:** Photosynthesis (`65.25s`) and Suspension Bridges (`61.75s`) failed `duration_window` (`[70.0, <90.0)s`) because their 6-scene test scripts were ~155–165 words (~2.5 words/sec) instead of the `185–218` words configured in `config/settings.json` (or ~260–320 words if the target duration is updated to `100–130s`).
