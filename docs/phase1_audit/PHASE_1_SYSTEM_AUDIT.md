# Phase 1 — Universal System Audit (`PHASE_1_SYSTEM_AUDIT.md`)

**Date:** 2026-11-25  
**Repository:** `/home/fuadyahya/terramind-phase1`  
**Verified Git HEAD:** `6035a52` (`main`, clean working tree, tag `universal-semantic-integrated`)  
**Protected Golden Reference:** `/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4` (`3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11`, verified untouched)

---

## 1. Repository & Environment Inventory (Task 1.1)

### Git Milestones
- `6035a52` (`universal-semantic-integrated`) — Integrated `production/water/semantic/` into `render.py` & `pipeline.py`
- `7d3c139` (`universal-semantic-v1`, `pre-semantic-integration`) — Foundational semantic modules
- `32a1c44` (`pre-universal-semantic`) — Baseline manifest
- `9d6f25c` (`seismic-semantic-fix`) — Replaced `eq_coffee_ripple` with `eq_valley_buildings_sway`
- `c723499` (`creative-qa-calibrated`) — P1 completion (JobAdmission, BT.709/stereo, visual fixes, golden regression, calibrated QA 4.0)

### Active Runtime Environment
- **Host:** WSL2 Ubuntu, Intel integrated graphics (no NVIDIA CUDA GPU), Python `.venv`, local FFmpeg, local Pocket TTS (`alba`, 48 kHz WAV).
- **Active Provider:** `atlas_local` (`config/settings.json`, `max_cost_usd: 0.0`, `allow_silent_local_fallback: false`).
- **Active Duration Policy in `config/settings.json`:** `target_duration_min_seconds: 75`, `target_duration_max_seconds: 85`, `hard_duration_limit_seconds: 90` (strict `< 90s`, enforced by `technical_qa.py` and `tests/test_duration_90s_policy.py`). **Note:** Conflicts with Phase 2 Task 2.9's proposed `100–130s` window — flagged for explicit human decision before Phase 2.

### Module Footprint (`production/water/` — 30,477 LOC total)
| Layer | Modules | LOC | Current Health & Role |
|---|---|---:|---|
| **Orchestration & UI** | `pipeline.py` (2,233), `site.py` (2,589), `episode.py` (1,828), `topic_radar.py` (1,350) | 8,000 | Working; `JobAdmission` token lock verified; Screening Room untouched. |
| **Core Renderer & Atlas** | `render.py` (3,794), `cinematic_2d.py` (2,693), `atlas_assets.py` (2,224), `illustrated_assets.py` (1,438), `asset_library.py` (1,123) | 11,272 | **Fragmented visual layers**: 3 distinct visual systems coexist (Atlas-native `bolt_*/wc_*/sat_*`, legacy cartoon `eq_*/offshore_*/res_*`, and generic dark-card archetypes). |
| **Motion, Camera & Type** | `camera_engine.py` (276), `motion_primitives.py` (345), `transition_engine.py` (382), `kinetic_text.py` (381), `gpu_backend.py` (722), `uniqueness.py` (669) | 2,775 | Working; `uniqueness.py` previously overwrote `semantic:` shots (patched in `6035a52`). |
| **Universal Semantic Engine** | `semantic/{contracts,analyzer,asset_registry,scene_graph,declarative_renderer,planner,semantic_qa,audio_storytelling,domain_adapters,pipeline_bridge}.py` | 3,154 | Integrated in `6035a52`; clean modular foundation, but declarative art primitives remain visibly simpler than V2.1/Atlas plates. |
| **QA & Validation** | `creative_qa.py` (2,629), `technical_qa.py` (433) | 3,062 | Technical QA (23 checks) rock-solid; Creative QA V2.1 `art_direction` still penalizes declarative `semantic:` episodes because it counts `legacy_composition == universal_concept_flow` instead of reading `scene_graphs.json`! |

### Structural Weaknesses Identified
1. **Three-Tier Visual Style Split:** Atlas-native plates (`wc_*`, `bolt_*`, `sat_*`) score `4.86–4.96` on `reference_style_similarity`, legacy cartoon scenes (`eq_*`) score `4.26`, and declarative primitives (`chloroplast`, `bridge`) score `3.47` because they lack painterly textures, layered lighting, atmospheric perspective, and multi-shot spatial progression.
2. **Legacy `creative_qa.py` Blindspot on Declarative Topics:** `creative_qa.py` still inspects legacy `scene.visual_plan.composition` (which defaults to `universal_concept_flow` for unseen topics) rather than `scene_graphs.json`, causing new topics (Photosynthesis, Suspension Bridges) to fail V2.1 `art_direction` (`0/6 subject-specific 2D compositions`) even when 22/22 shots rendered declarative `semantic:` visuals.
3. **Sub-Shot Fragmentation vs. Spatial Continuity:** Splitting each 13s narration take into 4 short 3.2s clauses (`_split_narration_into_shots`) causes mid-sentence clauses (e.g. `"chemical fuel?"`, `"across the valley floor only moments after the"`) to lose semantic context, dropping `analyzer.py` confidence to `0.42` and triggering unrelated neutral-node cards instead of evolving the parent scene continuously.
4. **Duplicate Asset Registries:** `asset_library.py` (1,123 LOC), `atlas_assets.py` (2,224 LOC), `cinematic_2d.py` arcs, and `semantic/asset_registry.py` (549 LOC) all maintain overlapping asset tables.

---

## 2. End-to-End Production Pipeline Trace (Task 1.2)

```text
1. Topic Input & Script (episode.json / 04_script.json)
   └─ Responsible: core/director.py, pipeline.py
   └─ Failure mode: Short scripts (<185 words) yield <70s TTS audio -> Technical QA duration_window FAIL.

2. Narration Takes (takes/take1..6.wav)
   └─ Responsible: pipeline.py:AudioEngine (Pocket TTS alba, -16 LUFS, 48 kHz)
   └─ Output: Measured WAV takes defining exact scene frame counts (24 fps CFR).

3. Multi-Shot Storyboard (cinematic_storyboard.json)
   └─ Responsible: render.py -> cinematic_2d.build_cinematic_shotlist()
   └─ Semantic loss #1: Splits sentences mechanically by word count into 3–4s fragments, stripping
      parent-sentence entities/context from trailing clauses.

4. Semantic Planning & Scene Graphs (semantic_alignment.json, scene_graphs.json, asset_selection_report.json)
   └─ Responsible: render.py -> semantic/pipeline_bridge.attach_semantic_plan_to_episode()
   └─ Semantic loss #2: Clause-only analysis without parent-scene context yields low confidence (0.42)
      on transitional fragments, forcing neutral_nodes cards instead of continuing the active visual world.

5. Uniqueness Enforcement (visual_uniqueness_audit.json)
   └─ Responsible: render.py -> uniqueness.enforce_episode_uniqueness()
   └─ Historical failure (fixed in 6035a52): Previously overwrote `semantic:` shots with legacy cards.
   └─ Remaining gap: Declarative primitives need multi-beat camera/state evolution so consecutive shots
      are genuinely distinct without breaking continuity.

6. Frame Rendering & 3-Plane Compositing (render_cache/*.mkv)
   └─ Responsible: render.py:_render_cinematic_shot_frame() -> semantic/declarative_renderer.py OR cinematic_2d.py
   └─ Bottleneck: Parallel spawn workers (max 4) render 1,982 frames in ~3–5 min on CPU/WSL2.

7. V2.1 Audio Storytelling & BT.709 Stereo Mux (film.mp4, audio_mix_report.json)
   └─ Responsible: render.py -> semantic/audio_storytelling.py + FFmpeg libx264/aac_low
   └─ Status: Verified 23/23 Technical QA on 80s episodes (-16.0 LUFS, -4.5 dBFS TP, 38–39 dB voiced margin).

8. Technical QA, Creative QA, Semantic QA & Review Packs
   └─ Responsible: technical_qa.py, creative_qa.py, semantic/pipeline_bridge.run_production_semantic_qa()
   └─ Gap: creative_qa.py does not yet read scene_graphs.json for art_direction/richness scoring.
```
