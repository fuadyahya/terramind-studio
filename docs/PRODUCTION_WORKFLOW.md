# TerraMind Studio — Repeatable Production Workflow (`PRODUCTION_WORKFLOW.md`)

**Baseline Engine:** Universal Creative Engine (`phase3-remediation`, local-first, zero mandatory paid APIs)  
**Primary Visual Benchmark:** `V2.1-Follow-the-Bolt.mp4`  
**Target Audience:** General public (conversational storyteller tone, progressive comprehension, zero unexplained jargon)  
**Delivery Contract:** `720 × 1280` (9:16), `24 fps CFR`, `H.264 High (yuv420p)`, `BT.709 limited-range (tv)`, `AAC-LC 48 kHz stereo`, **Official Duration: `60–90 seconds` inclusive (ideal target `75–85 seconds`; `< 60s` and `> 90s` REJECTED)**.

---

## Five Non-Negotiable Creative Principles

Every episode must pass all five principles independently (evaluated via rendered evidence + direct inspection):
1. **General Audience Comprehension** — Clear, natural English; explain technical terms when introduced; explain WHY and HOW.
2. **Perfect Narration-Animation Alignment** — Every visual matches the current spoken sentence, subject, domain, action, and timing.
3. **Natural Object Behavior** — Stationary objects (bridges, towers, mountains, rock strata, buildings under normal conditions) remain stationary; moving objects follow physical laws; cinematography (camera pan/zoom/push/parallax) provides visual dynamism.
4. **Cinematic Visual Quality** — Thoughtful framing, depth, editorial typography, cohesive rhythm without decorative noise.
5. **Scene-to-Scene Curiosity** — Opening hook + progressive discoveries + satisfying payoff; zero filler.

---

## Standard 13-Step Episode Production Workflow (No Core Engine Edits Required)

| Step | Stage | Responsible Module / Tool | Key Artifact & Gate |
|---:|---|---|---|
| **1** | **Topic Submission** | `production/water/site.py` (`JobAdmission` token lock) or CLI script | Job directory created; concurrent admission serialized safely |
| **2** | **Research & Source Verification** | `core/director.py`, `agents/researcher.py`, `agents/fact_checker.py` | Verified research notes & source evidence linked to episode |
| **3** | **Script Generation** | `agents/scriptwriter.py` + `core/duration_policy.py` | `04_script.json` (`185–218` words targeting `75–85s` at `speech_rate=0.92`, strictly within `60–90s` inclusive) |
| **4** | **Script Review** | `estimate_narration_duration_seconds()` + `check_duration_window()` | Opening curiosity hook verified; pre-TTS estimate within `60–90s` |
| **5** | **Narration Generation** | `pipeline.py:AudioEngine` (local Pocket TTS `alba`, 48 kHz) | `takes/take1..N.wav` normalized to `-16.0 LUFS`; `narration_transcript.txt`; actual duration measured before render |
| **6** | **Semantic Planning** | `semantic/analyzer.py` + `semantic/planner.py` (topic-first domain locking, figurative-idiom normalization, parent-scene inheritance, domain-guarded actions) | `semantic_alignment.json` (concepts, entities, actions, confidence) |
| **7** | **Asset Selection** | `semantic/asset_registry.py` (domain compatibility, negative exclusions, strict action compatibility) | `asset_selection_report.json` (specialized Atlas OR declarative template; zero unrouted legacy `composed:*` panels) |
| **8** | **Scene Graph Generation** | `semantic/scene_graph.py` + `semantic/pipeline_bridge.py` | `scene_graphs.json` (`motion_class: stationary|moving`, 6-stage arc, opening-title layout ownership, `persistent_world_id`) |
| **9** | **Rendering & Audio Storytelling** | `render.py` (`render.build()`) -> `declarative_renderer.py` + `illustration_kit.py` / `cinematic_2d.py` + `audio_storytelling.py` | `film.mp4` (BT.709 stereo), `audio_mix_report.json`, `render.log` |
| **10** | **Automated Multi-Gate QA** | `technical_qa.py` (23 checks), `creative_qa.py` (V2.1 + 3.2 + 4.0), `semantic/semantic_qa.py` (**Gate A** Semantic Planning, **Gate B** Animation/Natural Motion, **Gate C** Rendered Visual) + `domain_adapters.py` | `technical_qa.json`, `creative_qa.json`, `semantic_qa.json`, `animation_qa.json` (blocking defects halt delivery and cap score `<= 3.8/5`) |
| **11** | **Human Review** | `review_pack/` (`contact_sheet.png`, `semantic_review_sheet.png`, `scene_breakdown.json`, `film.mp4`) | Full human video playback & Five-Principle sign-off (automated QA never replaces human playback!) |
| **12** | **Final Export** | `film.mp4` verified by `ffprobe` + `ffmpeg -v error -f null -` | Ready for approved channel distribution after human approval |
| **13** | **Archiving & Version Tracking** | Local Git tags + 16-artifact job archive | Full reproducibility & rollback capability preserved |

---

## Adding a New Topic Without Modifying Core Engine Code
1. Provide `topic`, `pillar`, and a 6-scene conversational narration script (~190–210 words targeting `75–85s`, strictly `60–90s` inclusive).
2. Synthesize actual Pocket TTS takes (`AudioEngine`) and verify combined duration with render breaths stays inside `[60.0s, 90.0s]`.
3. Run `render.build(job_dir, episode=ep)` -> `technical_qa.validate_technical_quality(job_dir)` -> `creative_qa.validate_creative_quality(job_dir)` -> `pipeline_bridge.run_production_semantic_qa(job_dir, episode=ep, verify_decoded_video=True)`.
4. Inspect `review_pack/contact_sheet.png`, `review_pack/semantic_review_sheet.png`, `animation_qa.json`, and watch the full `film.mp4` playback before approving release.
