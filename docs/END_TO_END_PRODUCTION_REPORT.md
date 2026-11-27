# TerraMind Phase 2 — Real End-to-End Production Report (`docs/END_TO_END_PRODUCTION_REPORT.md`)

**Validation Script:** [`scripts/run_phase2_e2e_validation.py`](../scripts/run_phase2_e2e_validation.py)  
**Isolated Summary JSON:** `delivery/phase2_validation/e2e_summary.json`  
**Execution Policy:** Sequential execution (`max_concurrency=1`), real `ScreeningRoomPipeline(demo=False, voice_backend="pocket_tts")`, real live multi-provider LLM routing (`gemini` + automatic failover to `gemini-3.5-flash-lite` / local `ollama` on HTTP 429/503), isolated asset DB (`phase2_e2e_assets.db` — live `database/terramind.db` untouched).

---

## Summary Comparison Across All 3 Pillars

| Pillar | Topic | Resolution / FPS / Codec | Duration (`<=90s`) | Size (MB) | 2D / 3D Duration Ratio | 3D Shots | Technical QA | Creative QA | Semantic QA | Story / Script FC QA | Audio QA (`LUFS`) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Science** | *How Do Ocean Currents Control Global Weather?* | `720x1280 @ 24.0fps` (`h264`/`aac` `48kHz`) | `88.917s` | `22.71 MiB` (`23,818,576 B`) | **69.59% 2D / 30.41% 3D** *(target OK)* | `8 / 24` | `PASSED (23/23)` | `PASSED (8/8)` | `PASSED (0 blocking)` | Post-Script FC: `PASS` | `PASS (-16.04 LUFS, TP -4.91)` |
| **History** | *Why Did Roman Concrete Last 2,000 Years?* | `720x1280 @ 24.0fps` (`h264`/`aac` `48kHz`) | `69.084s` | `15.27 MiB` (`16,011,393 B`) | **68.33% 2D / 31.67% 3D** *(target OK)* | `7 / 22` | `PASSED (23/23)` | `PASSED (8/8)` | `PASSED (0 blocking)` | Post-Script FC: `PASS` | `PASS (-16.03 LUFS, TP -4.98)` |
| **Story** (`original_drama`) | *The Watchmaker's Letter: A Forgotten Parcel Reaches Harbor 40 Years Late (Original Drama)* | `720x1280 @ 24.0fps` (`h264`/`aac` `48kHz`) | `65.625s` | `14.33 MiB` (`15,025,999 B`) | **66.48% 2D / 33.52% 3D** *(target OK)* | `7 / 22` | `PASSED (23/23)` | `PASSED (8/8)` | `PASSED (0 blocking)` | Story QA: `PASS` / Script FC: `PASS` | `PASS (-16.08 LUFS, TP -4.92)` |

---

## Verified Local Artifacts & SHA-256 Fingerprints
1. **Science MP4:** `delivery/phase2_validation/science_film.mp4`
   - `job_id`: `20261127T001412Z_how-do-ocean-currents-control-global-weather`
   - `sha256`: `ebc8da5caeb43f64623f0131db5bdc3f2e2e4819265ab5058257a7ca3194fe60`
   - **Performance & Memory:** Initial end-to-end attempt failed Semantic QA on a pre-existing action-filter defect (`planner.py`); after fixing the planner bug and resuming from episode assembly (`--resume-job-id`), render+QA completed in **256.71s**, peak RSS **1231.9 MiB** (total recorded stage timestamps: `1034.0s` across full live LLM + Pocket TTS + render).
   - **Contact Sheet Visual Inspection (`science_contact_sheet.png`):** Shows rotating genuine Low-Poly 3D faceted Earth & equatorial belt renders (Frames 2 & 7), rich 2D hydrologic evaporation/rainfall scenes (Frames 3, 6, 10), sinusoidal ocean wave + particle force flow (Frames 8, 9), seismograph/ocean sensor waveform (Frame 11), clean typography and TerraMind presenter Aria. Frames 1, 4, 5, and 12 still rendered conservative `neutral_nodes` circles due to strict sub-threshold concept confidence on non-specific opening clauses.

2. **History MP4:** `delivery/phase2_validation/history_film.mp4`
   - `job_id`: `20261127T010749Z_why-did-roman-concrete-last-2-000-years`
   - `sha256`: `d29f442978d7434526c7b72173682416b91233dc4eb69c20904cf23f8427b5b5`
   - **Performance & Memory:** Initial History run exposed missing `"concrete"`/`"pozzolana"` triggers in `agents/researcher.py` under Gemini HTTP 429 daily quota failover. After adding targeted concrete/mortar/pozzolana lexicon coverage and abstract fallback claim extraction, the clean end-to-end History run completed in **645.14s** wall-clock (`10m 45s` measured by runner; `status.json` stage timestamps also span a host suspend gap), peak RSS **1007.6 MiB** child / **981.1 MiB** self, via automatic Gemini -> `gemini-3.5-flash-lite` failover.
   - **Contact Sheet Visual Inspection (`history_contact_sheet.png`):** Shows zero `neutral_nodes` across all 12 frames, genuine faceted Low-Poly 3D Roman stone voussoir arches from multiple 3D angles (Frames 3, 9, 10), pozzolana chemical diagram (`VOLCANIC ASH + LIME + WATER`, Frame 4), multi-layer Roman road cutaways (Frames 5, 11), aqueduct arches & artisan characters (Frames 7, 8), and before/after infrastructure cards (Frame 12). Minor busyness in Frame 2 where cutaway labels overlap transition graphics.

3. **Story MP4 (`original_drama`):** `delivery/phase2_validation/story_film.mp4`
   - `job_id`: `20261127T045339Z_the-watchmaker-s-letter-a-forgotten-parcel-reaches-harbor-40`
   - `sha256`: `b18733d91191a02d40dcdfa0299e85f538adb57fe436b885b807ebf0868daefd`
   - **Performance & Memory:** Epistemically classified as `original_drama` with explicit `FICTIONAL_RECONSTRUCTION` labels (`story_qa.json: PASS`). After fixing Story Engine prompt hook rules (`agents/scriptwriter.py`), semantic Story lexicon (`analyzer.py`, `asset_registry.py`), and correspondence/clockwork motifs (`render.py`), the resumed render+QA completed in **239.3s**, peak RSS **956.9 MiB** (`total active stage time: 357.0s`).
   - **Contact Sheet Visual Inspection (`story_contact_sheet.png`):** Confirms genuine Low-Poly 3D faceted clockwork cogwheel (`lowpoly_gear_clockwork`, Frames 3 & 10) with crisp teal/gold facets and shadow, clean `STORY CHRONICLES` branding, readable opening hook (`1/4`..`4/4`), and zero `neutral_nodes`. Honest limitation observed: 2D Story frames reuse the generic `artifact` three-arch silhouette progression rather than custom watchmaker-bench/parcel props (staged for Phase 3 illustrated Story asset expansion).

---

## Real Defects Discovered & Fixed During Live E2E Validation
1. **`production/water/semantic/planner.py`:** Step 2 bound rejected action-mismatched specialized renderers (`wc_05_rainfall_watershed` on `sensor_detection`) before falling through to declarative primitives. Filtered Step 2 candidates with `_spec_action_ok(m)` cleanly without weakening `semantic_qa.py`.
2. **`production/water/semantic/lowpoly_3d.py`:** Prioritized episode `topic` + `domain` keywords ahead of incidental narration words so 3D hero models match the episode subject consistently.
3. **`agents/researcher.py`:** Added `"concrete"`, `"mortar"`, and `"pozzolana"` domain concepts (plus `"roman"` as broad setting context) and deterministic abstract-sentence claim extraction fallback when small local/fallback LLMs omit `key_claims`.
4. **`agents/scriptwriter.py`, `analyzer.py`, `asset_registry.py`, `render.py`:** Enabled creative/traditional Story Engine modes (`requires_historical_citations=False`) with mandatory curiosity-question opening hooks, `story_motif` semantic coverage (`univ_story_illustration`), and correspondence/clockwork motif keywords (`MOTIF_KEYWORDS`).
