# Universal Creative Engine Architecture Proposal (`UNIVERSAL_CREATIVE_ENGINE_ARCHITECTURE.md`)

**Objective:** Close the visual storytelling gap between TerraMind's current universal declarative engine (`3.47/5` style similarity) and the V2.1 Follow the Bolt benchmark (`4.96/5` Atlas-native parity) **universally across domains**, without topic-specific scene patching.

---

## 1. Target Layered Architecture

```text
+-------------------------------------------------------------------------+
| 1. CONTEXT-AWARE SEMANTIC UNDERSTANDING LAYER (semantic/analyzer.py)    |
|    - Parent-scene + sub-shot hierarchical analysis (fixes 0.42 drops)   |
|    - Concept progression graph: Establish -> Mechanism -> Cause -> Payoff|
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 2. CONTINUITY-AWARE SCENE PLANNER (semantic/planner.py)                 |
|    - Plans a multi-beat VISUAL ARC per scene (macro -> cutaway -> micro)|
|    - Carries persistent hero objects & environment state across shots   |
|    - Enforces SemanticAssetRegistry + negative exclusions               |
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 3. UNIVERSAL ILLUSTRATED RENDERING ENGINE (semantic/illustration_kit.py)|
|    - Shared V2.1 Material & Texture Engine (paper grain, rock strata,   |
|      contour lines, specular metal, translucent organic membranes,      |
|      atmospheric perspective, soft cast shadows)                        |
|    - Reusable Multi-Stage Primitive Composers (scale/cutaway/focus      |
|      parameters so 1 primitive family renders 4–6 distinct camera beats)|
|    - Seamless delegation to specialized Atlas plates when matched       |
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 4. CAUSAL ANIMATION & CAMERA DIRECTOR (scene_graph.py + camera_engine)  |
|    - Causal chains: driver_force -> response_motion (propagated via     |
|      ObjectRelationship `causing_movement_in`)                          |
|    - Shot-role camera choreography (establish/push/track/cutaway/pull)  |
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 5. AUDIO STORYTELLING ENGINE (semantic/audio_storytelling.py) [PRESERVE]|
|    - Domain-semantic Foley, phrase-synced score, 20ms look-ahead ducking|
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 6. UNIFIED QA & V2.1 BENCHMARK GATE (technical_qa + semantic_qa +       |
|    creative_qa.py updated to read scene_graphs.json)                    |
|    - Separate Technical, Semantic, and V2.1 Creative scores             |
|    - Never masks blocking defects behind high aggregate scores          |
+-------------------------------------------------------------------------+
```

---

## 2. Specific Architectural Improvements for Phase 2

1. **Parent-Scene Context Inheritance in `analyzer.py` & `planner.py`:**
   - Pass `parent_narration` and `previous_segment` into `analyze_narration_segment()` so short sub-shot clauses inherit active entities and domain context instead of falling back to `confidence=0.42` neutral cards.
2. **Multi-Stage Visual Progression in `SceneGraph`:**
   - Add `visual_stage` (`establish`, `zoom_detail`, `cutaway`, `force_flow`, `micro_mechanism`, `synthesis`) and `persistent_world_id` to `SceneGraph`.
   - Every declarative primitive composer renders genuinely distinct visual framing & process focus per `visual_stage` (e.g., for *Biology*: whole leaf -> cell wall -> chloroplast grana -> photon/water split -> glucose output; for *Engineering*: full valley gorge -> cable/hanger closeup -> tower compression cutaway -> bedrock anchorage -> load balance synthesis).
3. **Reusable V2.1 Material & Atmospheric Illustration Kit (`semantic/illustration_kit.py`):**
   - Procedural deterministic canvas textures: subtle editorial paper/noise grain, bathymetric/topographic contour lines, multi-stop atmospheric sky/water gradients, specular metallic bevels, rock-strata stippling, organic membrane glow, and soft grounded drop shadows.
   - Directly raises declarative scenes from `~3.47/5` (`<3,000` colors, flat polygons) to V2.1 benchmark targets (`>= 6,000` colors, `band_spread >= 18`, rich depth).
4. **Causal Force-Response Animation Engine:**
   - Extend `declarative_renderer.py` so `ObjectRelationship(type="causing_movement_in")` drives synchronized physical responses (e.g. incoming wave -> building shear lag; deck load -> hanger tension -> cable sag -> tower compression; photon arrival -> electron jump -> H2O split).
5. **Unify `creative_qa.py` with `scene_graphs.json`:**
   - Update `creative_qa.py`'s `art_direction` and `Creative QA 4.0` evaluators to recognize validated `semantic:` SceneGraphs (`scene_graphs.json`) alongside specialized Atlas shots so genuinely new declarative topics are scored fairly on actual pixel richness, depth, continuity, and semantic alignment rather than failing `0/6 legacy compositions`.
6. **Script-to-Duration Pacing Alignment:**
   - Enforce word-count-to-duration consistency before TTS synthesis according to the approved duration policy (pending human confirmation: keep `75–85s (<90s)` vs. update to `100–130s`).

---

## 3. Risks, Dependencies & Implementation Priority

| Priority | Component | Risk if Deferred | Dependency |
|---:|---|---|---|
| **P0** | Parent-scene context inheritance (`analyzer.py` / `planner.py`) | Sub-shot confidence drops (`0.42`) persist on every topic | None |
| **P0** | `illustration_kit.py` + Multi-stage declarative composers | New topics look flat/diagrammatic & repetitive vs. V2.1 | `declarative_renderer.py` |
| **P1** | `creative_qa.py` `scene_graphs.json` integration | New topics fail V2.1 `art_direction` despite valid declarative art | `semantic/pipeline_bridge.py` |
| **P1** | Causal animation propagation (`causing_movement_in`) | Motion remains periodic looping instead of causal storytelling | `scene_graph.py` |
| **P2** | Duration policy alignment (`<90s` vs. `100–130s`) | Technical QA `duration_window` conflict | **Requires explicit user decision** |
