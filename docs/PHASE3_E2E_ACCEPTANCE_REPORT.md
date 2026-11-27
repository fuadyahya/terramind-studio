# TerraMind Studio — Phase 3 Live End-to-End Acceptance Report (M4)

**Recorded:** 2026-11-27 UTC  
**Branch:** `phase3-qa-stress-release`  
**Execution Mode:** Live Multi-Agent Production (`demo=False`), Pocket TTS CPU (`alba`), Sequential (`max_concurrency=1`), Isolated Validation DB (`delivery/phase3_validation/phase3_e2e_terramind.db`)  
**Operational DB Checksum (`database/terramind.db`):** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` (verified bit-for-bit unchanged before and after every run)

---

## 1. Executive Summary

Four brand-new Phase 3 live end-to-end episodes were produced from scratch in `delivery/phase3_validation/` across four distinct content pillars (`science`, `history`, `story`, `space`), showcasing four distinct CPU-native low-poly 3D triangular meshes (`lowpoly_earth_globe`, `lowpoly_roman_arch`, `lowpoly_lighthouse_lantern`, `lowpoly_planet_orbit`) paired with 2D motion graphics inside the required `65–75% 2D / 25–35% 3D` runtime band.

No Phase 2 videos were reused or counted. Every episode passed mandatory **Technical QA (`23/23`)**, **Creative QA (`8/8` V2.1 dimensions + Creative QA 4.0 `0` blocking failures)**, **Semantic QA (`0` blocking defects)**, **Post-Script Fact-Check (`PASS`)**, and **Audio QA (`PASS`)**, and halted cleanly in `HUMAN_REVIEW` (`auto_publish_allowed = False`).

### Master Acceptance Matrix (4 New Phase 3 Episodes)

| Pillar | Topic | Job ID | Sources / Fact-Check | Duration & Format | Actual 2D / 3D Ratio | Tech QA | Creative QA (V2.1 / v4.0) | Semantic QA | Audio QA (LUFS / Peak) | Story QA | Wall / CPU Runtime | Peak RSS (`VmRSS` / `ru_maxrss`) | MP4 SHA-256 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Science** | *How Do Ocean Currents Regulate Earth's Climate?* | `20261127T081855Z_how-do-ocean-currents-regulate-earth-s-climate` | `8` sources (`3/3` `ACCURATE`, `NEEDS_HUMAN_SOURCE_REVIEW`, Post-FC `PASS` `0.889`) | `68.000s` · `720x1280` · `24fps` · `H.264/AAC` · sync `0.000s` | **68.99% 2D / 31.01% 3D** (`lowpoly_earth_globe`, `8/23` shots) | **PASSED** (`23/23`) | **PASSED** (`8/8` · `4.54/5.0`) | **PASSED** (`5.0/5.0`, `0` blocking) | **PASS** (`-16.04` LUFS / `-5.00` dBFS) | N/A | `1022.22s` initial + `191.88s` clean re-render (`67.22s` / `48.21s` CPU) | `956.7 MB` / `1006.4 MB` | `f3ba804d9ed726c40f4fd4d3bf4d2db5254d52c02c626897e9a53d2d28dc250e` |
| **History** | *How Did Ancient Roman Aqueducts Move Water Without Pumps?* | `20261127T072826Z_how-did-ancient-roman-aqueducts-move-water-without-pumps` | `10` sources (`2/2` `ACCURATE`, `NEEDS_HUMAN_SOURCE_REVIEW`, Post-FC `PASS` `1.000`) | `75.667s` · `720x1280` · `24fps` · `H.264/AAC` · sync `0.001s` | **66.52% 2D / 33.48% 3D** (`lowpoly_roman_arch`, `8/23` shots) | **PASSED** (`23/23`) | **PASSED** (`8/8` · `4.39/5.0`) | **NEEDS_HUMAN_REVIEW** (`4.843/5.0`, `0` blocking) | **PASS** (`-16.12` LUFS / `-4.95` dBFS) | N/A | `396.64s` (`48.60s` CPU) | `1019.2 MB` / `1074.6 MB` | `74b59c21e92bdd5303b188d882238ec711d54c273054ccc0ea6ac7410131e4c0` |
| **Story** | *The Lighthouse Keeper's Lantern: A Coastal Folklore of Storm Signals (Folklore)* | `20261127T073550Z_the-lighthouse-keeper-s-lantern-a-coastal-folklore-of-storm-` | `9` sources (`3/3` `ACCURATE`, `NEEDS_HUMAN_SOURCE_REVIEW`, Post-FC `PASS` `1.000`) | `74.125s` · `720x1280` · `24fps` · `H.264/AAC` · sync `0.000s` | **68.46% 2D / 31.54% 3D** (`lowpoly_lighthouse_lantern`, `7/22` shots) | **PASSED** (`23/23`) | **PASSED** (`8/8` · `4.37/5.0`) | **PASSED** (`5.0/5.0`, `0` blocking) | **PASS** (`-15.98` LUFS / `-5.01` dBFS) | **PASS** (`folk_tale`, `TRADITIONAL_ACCOUNT`, `6/6`) | `427.14s` (`47.40s` CPU) | `995.7 MB` / `1050.0 MB` | `20cac622a6d996d18b4070d2158477e6821daa2181e85f366b39c18417c4c5c6` |
| **Space** | *How Do Satellites Stay in Orbit Without Falling?* | `20261127T074347Z_how-do-satellites-stay-in-orbit-without-falling` | `9` sources (`1/1` `ACCURATE`, `NEEDS_HUMAN_SOURCE_REVIEW`, Post-FC `PASS` `1.000`) | `66.125s` · `720x1280` · `24fps` · `H.264/AAC` · sync `0.000s` | **70.38% 2D / 29.62% 3D** (`lowpoly_planet_orbit`, `7/22` shots) | **PASSED** (`23/23`) | **PASSED** (`8/8` · `4.68/5.0`) | **PASSED** (`5.0/5.0`, `0` blocking) | **PASS** (`-16.06` LUFS / `-4.88` dBFS) | N/A | `409.0s` stage sum / `181.90s` checkpoint resume (`44.36s` CPU) | `929.1 MB` / `977.3 MB` | `24122656354767e64a4669e5fc1a01b26141ebf6b8197b2df40022fc7fc09a91` |

---

## 2. Defects Caught & Remediated During M4 Live Acceptance

Phase 3 live testing surfaced four genuine pipeline/renderer defects, each resolved at root cause without lowering any QA or FactChecker threshold:

1. **FactChecker Fail-Closed Governance Verified on Initial Science Candidate (`20261127T072707Z_why-does-ice-float-on-water`):**
   - On `"Why Does Ice Float on Water?"`, OpenAlex returned preprint `arXiv:2012.00842` (*"Why Does Ice Float? Not So Complicated"*), from which `Researcher` extracted a non-standard "quasisolid phase" hydrogen-bond slope claim.
   - `FactChecker` rightly assessed that claim `INACCURATE` (`verdict = NEEDS_REVISION`, `claims_rejected_count = 1`) and halted production at `55.9s` before scripting or rendering.
   - Rather than weakening `FactChecker`, we preserved that governance stop as positive audit evidence and selected `"How Do Ocean Currents Regulate Earth's Climate?"`, where 8 peer-reviewed oceanography/climate sources yielded `3/3 ACCURATE` verified claims.
2. **Scene 1 Narration Starvation in `CreativeDirector` (`agents/creative_director.py` & `core/storytelling.py`):**
   - `CreativeDirector._preserve_script_narration()` previously re-split `narration` by uniform sentence index rather than reusing `script['segments']`, stranding 5-word opening questions in a `2.2s` Scene 1 (`< 6` words for `hook`, and `< 2.75s` opening title exit).
   - Fixed `_split_narration_for_scenes()` to preserve verbatim `script['segments']` and word-budget balanced hooks.
3. **Uniqueness Engine Overwriting Semantic Shot Metadata (`production/water/semantic/pipeline_bridge.py` & `production/water/render.py`):**
   - On `Space`, `pipeline_bridge.py` routed shots #8 (`S03_01`) and #16 (`S05_01`) to `semantic:...`, but `render.py:3544–3564` ran `enforce_episode_uniqueness()` afterward and restored only 6 of 12 semantic shot keys—leaving stale `focal_object = "feedback_loop_equilibrium"` behind, which Creative QA 4.0 rightly blocked (`unrelated_visual_asset`).
   - Added `_sync_semantic_shot_fields()` across all three override paths in `pipeline_bridge.py` and expanded `_pre_semantic_shots` in `render.py` to preserve all 12 semantic keys (`focal_object`, `visual_concept`, `visual_tag`, `visual_mode`, `lowpoly_model`, `legacy_composition`, etc.).
4. **Cross-Domain Seismic Asset Leak into Ocean Currents (`production/water/semantic/asset_registry.py`):**
   - Visual inspection of the first `science_contact_sheet.png` caught `eq_p_vs_s_waves` (`P-WAVE · COMPRESSIONAL / S-WAVE · TRANSVERSE SHEAR`) in Scene 5 because generic process tokens `{"wave", "propagation"}` satisfied `len(overlap) >= 2` in `partial_concept` scoring.
   - Added explicit `GLOBAL_NEGATIVE_RULES` blocking `seismic_wave`, `tectonic_fault`, and `urban_building` on `water_body` / `acoustic_wave` concepts and stripped generic process glue tokens from `partial_concept` matching. Re-rendering from checkpoint confirmed `0` `eq_*` renders in `science_film.mp4` and `science_contact_sheet.png`.

---

## 3. Per-Episode Detailed Evidence & Contact-Sheet Visual Audits

### 3.1 Episode 1 — Science: *How Do Ocean Currents Regulate Earth's Climate?*
- **Job Directory:** `delivery/phase3_validation/jobs/20261127T081855Z_how-do-ocean-currents-regulate-earth-s-climate`
- **Artifacts:** `science_film.mp4` (`20,396,555 B`, SHA-256 `f3ba804d9ed726c40f4fd4d3bf4d2db5254d52c02c626897e9a53d2d28dc250e`), `science_contact_sheet.png`
- **Scholarly Provenance (`8` sources):**
  1. OpenAlex (2023): *What role do the oceans play in regulating the climate and supporting life on Earth*
  2. OpenAlex (2025): *Ocean Currents and their Role in Regulating Global Climate Patterns and Marine Ecosystems* (`10.70102/aeef/v3i4/17`)
  3. OpenAlex (2017): *High-latitude ocean ventilation and its role in Earth's climate transitions* (`10.1098/rsta.2016.0324`)
  4. OpenAlex (2001): *The ocean, our climate and the earth's health* (`10.3989/scimar.2001.65s13`)
  5. OpenAlex (2008): *Pacific Ocean and Cenozoic evolution of climate* (`10.1029/2005rg000190`)
  6. Crossref / *Science* (2022): *Undersea mountains stir up currents critical to Earth's climate* (`10.1126/science.abq1934`)
  7. Crossref / Elsevier (2021): *Ocean currents, heat transport, and climate* (`10.1016/b978-0-12-816059-6.00010-3`)
  8. Crossref (2023): *Climate change is disrupting ocean currents...* (`10.64628/aa.vfwdvy97d`)
- **Fact-Check & Script:** `3/3` claims assessed `ACCURATE` (`90%` excess heat absorption, global heat/nutrient/gas regulation, long-term climate stability); `04b_post_script_fact_check.json = PASS` (`9` sentences, `grounded_claim_ratio = 0.889`, `0` violations); `166` words.
- **QA & Audio:** Technical QA `23/23 PASSED`; Creative QA `8/8 PASSED` (v4.0 `4.54/5.0`); Semantic QA `PASSED` (`5.0/5.0`, `0` blocking); Audio Mix `12` foley events, `voiced_margin_db = 37.47 dB`, `-16.04 LUFS`, `-5.00 dBFS` true peak.
- **Contact-Sheet Visual Inspection (`science_contact_sheet.png`):**
  - Panels 1–2 show rich 2D coastal watershed and precipitation runoff (`Rain returns.`). Panel 3 captures a smooth cross-dissolve into the 3D globe.
  - Panels 5, 6, 7, 9 display the faceted 3D `lowpoly_earth_globe` with an inclined golden global-conveyor current ring rotating smoothly with Lambertian shading and ground shadow.
  - Panel 8 displays clean 2D fluid wave trajectories with warm/cool thermal energy particles (`WATER BODY`)—completely free of the earlier seismic `P-WAVE/S-WAVE` leak.
  - Panels 4, 10, 11, 12 show planetary heat-distribution schematics (`MASSIVE PLANETARY` / `CELESTIAL PLANET`), legible 2-line captions, and consistent presenter `Aria`.

### 3.2 Episode 2 — History: *How Did Ancient Roman Aqueducts Move Water Without Pumps?*
- **Job Directory:** `delivery/phase3_validation/jobs/20261127T072826Z_how-did-ancient-roman-aqueducts-move-water-without-pumps`
- **Artifacts:** `history_film.mp4` (`17,141,654 B`, SHA-256 `74b59c21e92bdd5303b188d882238ec711d54c273054ccc0ea6ac7410131e4c0`), `history_contact_sheet.png`
- **Research & Fact-Check:** `10` scholarly sources retrieved; `2/2` claims verified (`NEEDS_HUMAN_SOURCE_REVIEW`); `04b_post_script_fact_check.json = PASS` (`8` sentences, `grounded_claim_ratio = 1.0`, `0` violations); `190` words (`72.5 MODERATE` readability).
- **QA & Audio:** Technical QA `23/23 PASSED` (`75.667s`, sync `0.001s`); Creative QA `8/8 PASSED` (v4.0 `4.39/5.0`); Semantic QA `NEEDS_HUMAN_REVIEW` (`4.843/5.0`, `0` blocking defects, `conf = 0.68`); Audio Mix `12` foley events, `voiced_margin_db = 36.42 dB`, `-16.12 LUFS`, `-4.95 dBFS` peak.
- **Contact-Sheet Visual Inspection (`history_contact_sheet.png`):**
  - Cohesive warm parchment/ochre/slate historical palette across all 12 sampled tiles.
  - Panels 2 & 7 depict multi-arch stone aqueduct viaducts over water (`STONE ARCH BRIDGES & VIADUCTS`), and Panels 3, 4, 5, 6, 9 render the genuine 3D `lowpoly_roman_arch` stone piers, voussoirs, and red keystone rotating cleanly in 3D space.
  - *Honest Visual Note:* Because `asset_registry` shares `rome_*` historical engineering assets across Roman infrastructure topics, Panels 8, 10, 11, 12 incorporate broader Roman engineering plates (`RUDUS / STATUMEN` foundation strata and `80,000+ KM NETWORK` empire map), and derived kickers include 2-word slugs (`Historical instead.`). Semantic QA appropriately marked `NEEDS_HUMAN_REVIEW` (`0` blocking defects).

### 3.3 Episode 3 — Story: *The Lighthouse Keeper's Lantern: A Coastal Folklore of Storm Signals (Folklore)*
- **Job Directory:** `delivery/phase3_validation/jobs/20261127T073550Z_the-lighthouse-keeper-s-lantern-a-coastal-folklore-of-storm-`
- **Artifacts:** `story_film.mp4` (`15,664,447 B`, SHA-256 `20cac622a6d996d18b4070d2158477e6821daa2181e85f366b39c18417c4c5c6`), `story_contact_sheet.png`
- **Research, Story Engine & Epistemic Governance:** `9` folklore/maritime context sources; `3/3` claims verified; `04b_post_script_fact_check.json = PASS` (`1.000`); `180` words (`87.8 ACCESSIBLE`). **Story QA `PASS` (`6/6`)**: `story_subtype = "folk_tale"`, `epistemic_labels_present = ["TRADITIONAL_ACCOUNT"]`, transparent oral-tradition disclosure, zero deceptive factual framing.
- **QA & Audio:** Technical QA `23/23 PASSED` (`74.125s`, sync `0.000s`); Creative QA `8/8 PASSED` (v4.0 `4.37/5.0`); Semantic QA `PASSED` (`5.0/5.0`, `0` blocking); Audio Mix `12` foley events, `voiced_margin_db = 38.41 dB`, `-15.98 LUFS`, `-5.01 dBFS` peak.
- **Contact-Sheet Visual Inspection (`story_contact_sheet.png`):**
  - Deep North Atlantic teal-slate atmospheric backdrop with clean subtitle contrast and recurring presenter `Aria`.
  - Panel 6 renders the genuine 3D faceted `lowpoly_lighthouse_lantern` coastal tower with glowing golden lantern room and dark rock base (`STORY FLICKERING`). Panel 4 captures a mid-transition motion-blur whip-pan frame cleanly.
  - *Honest Visual Note:* Declarative 2D `story` segments currently map to the shared `"artifact"` progressive column/arch primitive rather than bespoke 2D coastal lighthouse scenery; noted for future 2D Story asset expansion.

### 3.4 Episode 4 — Space: *How Do Satellites Stay in Orbit Without Falling?*
- **Job Directory:** `delivery/phase3_validation/jobs/20261127T074347Z_how-do-satellites-stay-in-orbit-without-falling`
- **Artifacts:** `space_film.mp4` (`20,793,999 B`, SHA-256 `24122656354767e64a4669e5fc1a01b26141ebf6b8197b2df40022fc7fc09a91`), `space_contact_sheet.png`
- **Research & Fact-Check:** `9` scholarly sources; `1/1` core orbital-mechanics claim verified; `04b_post_script_fact_check.json = PASS` (`11` sentences, `grounded_claim_ratio = 1.0`, `0` violations); `175` words (`94.0 ACCESSIBLE` readability).
- **QA & Audio:** Technical QA `23/23 PASSED` (`66.125s`, `1587` frames, sync `0.000s`); Creative QA `8/8 PASSED` (v4.0 `4.68/5.0`, `0` blocking failures); Semantic QA `PASSED` (`5.0/5.0`, `22/22` segments passed, `11` distinct compositions, `0` blocking); Audio Mix `11` `space_resonance` foley events, `voiced_margin_db = 37.83 dB`, `-16.06 LUFS`, `-4.88 dBFS` peak.
- **Contact-Sheet Visual Inspection (`space_contact_sheet.png`):**
  - High-clarity space & orbital diagrams: atmospheric drag stratification (`KARMAN LINE 100 KM`, `STRATOSPHERE`, panels 2 & 7), conservation of angular momentum (`Keeps spinning.`, panel 3), solar-array spacecraft (`Solar powered.` / `Orbital velocity. 7.8 KM/S FORWARD` vs `GRAVITY PULLS IN`, panel 12), and curved gravity-well free-fall grids (`Curved gravity well.`, panels 8, 10, 11).
  - Panels 5, 6, 9 showcase the genuine 3D `lowpoly_planet_orbit` faceted icosphere Earth, tilted golden orbital ring, and orbiting satellite mesh. Zero text clipping or visual defects.
