# TerraMind — Phase 2 Production Engine & Audiovisual QA Architecture

**Last Updated:** 2026-11-22  
**Authoritative Workspace:** `/home/fuadyahya/terramind-phase1`  
**Renderer Engine:** `water-2.0-motion-3d` (70% 2D Motion Graphics + 30% Low-Poly 3D Accents, CPU-only)

---

## 1. End-to-End Production Pipeline

```text
TOPIC + PILLAR
  │
  ▼  Pre-flight Readiness Gate (core/production_readiness.py — exit 3 / HTTP 409 if not READY)
[00 Studio Director]       -> 00_studio_brief.json (topic-locked)
[01 Trend Scout]           -> 01_idea.json
[02 Researcher]            -> 02_research.json (live OpenAlex + Crossref retrieval + relevance gate)
[03 Fact Checker]          -> 03_fact_check.json (fail-closed dual-evaluator)
[04 Scriptwriter]          -> 04_script.json + narration.txt (cross-provider truncation recovery)
[05 Creative Director]     -> 05_storyboard.json (6 scenes, verbatim narration)
[07 Voice Director]        -> 07_voice_plan.json
  │
  ▼  Voice Synthesis & Audio Engineering (integrations/audio_engine.py)
[takes]                    -> takes/take1..6.wav (Kyutai Pocket TTS CPU, alba CC BY 4.0)
                              EBU R128 loudnorm (-16.0 LUFS / -1.5 dBFS True Peak)
                              Bounded duration repair (max 1 pass, speech_rate clamped [0.82, 1.18])
  │
  ▼  Machine-Readable Production Contract (production/water/episode.py)
[episode]                  -> episode.json (scene_id, narrative_purpose, camera, motion,
                              transition, visual_concept, text_overlays, timing.sync_events)
  │
  ▼  Visual Production, 2D+3D Animation & Resumable Rendering (production/water/render.py + assets.py)
[render]                   -> assets/scene_01..06_{plate,art}.png + assets/asset_manifest.json
                              render_cache/scene_XX_<hash>.mkv (resumable per-scene chunks)
                              film.mp4 (720x1280, 9:16, 24 FPS, H.264/yuv420p + AAC 128k) + qa.json
  │
  ▼  Automated Quality Assurance & Bounded Repair
[qa]                       -> technical_qa.json (production/water/technical_qa.py — 18 deterministic checks:
                              FFprobe contract, decode errors, black frames, frozen scenes,
                              EBU R128 LUFS, true peak, clipping, silence gaps, A/V sync,
                              narration completeness, asset manifest integrity)
[qa_creative]              -> creative_qa.json (TerraMind V2.1 — all 8 mandatory dimensions
                              measured on decoded MP4 frames; max 1 bounded storyboard repair;
                              thresholds NEVER lowered; fails closed as QUALITY_REJECTED)
  │
  ▼  Final Delivery & Human-Gated Screening Room (production/water/site.py)
[delivery]                 -> production_report.json + provenance.json (LIVE vs DEMO honesty rule)
                              Screening Room preview, review payload, resume endpoint, download
                              auto_publish_allowed = false (human approval required outside TerraMind)
```

---

## 2. Key Phase 2 Modules

| Module | Role |
|---|---|
| `production/water/episode.py` | Machine-readable scene contract (`scene_id`, `narrative_purpose`, `camera`, `transition`, `visual_concept`, `text_overlays`) and measured clause synchronization (`attach_measured_timing`). |
| `production/water/assets.py` | Atomic per-scene visual asset persistence (`720x1280` plates + `620x620` art panels), SHA-256 `asset_manifest.json`, fail-closed integrity/resolution validation, safe `.tmp.*` cleanup. |
| `production/water/render.py` | `water-2.0-motion-3d`: 70% 2D editorial motion graphics + 30% projected/shaded low-poly 3D geometric accents per motif, parallax grid, narrative HUD badges, synchronized clause caption bar, kinetic tag accent underline, 6-frame art-panel cross-dissolves, and resumable per-scene chunk caching (`render_cache/`). Preserves Water v1.0.0 fixture path bit-for-bit. |
| `production/water/technical_qa.py` | 18 deterministic video/audio/asset media checks on the actual rendered `film.mp4` and voice takes. |
| `production/water/pipeline.py` | Atomic `job.lock` duplicate-render guard, stage-level `resume=True`, bounded duration & Creative QA auto-repair (max 1 pass), `outcome_class` (`VERIFIED` / `QUALITY_REJECTED` / `FAILED`). |
| `production/water/site.py` | Screening Room review endpoint now includes full `technical_qa` and `asset_manifest`, plus `POST /api/episodes/<job_id>/resume`. |
