# TerraMind Studio — Phase 0 Baseline & Agent Audit

**Date:** 2026-11-25  
**Repository:** `/home/fuadyahya/terramind-phase1`  
**Active Branch:** `animation-quality-upgrade` (branched from `63bccf1`)  
**Rollback Points:** `pre-animation-upgrade` @ `63bccf1`, `pre-post-production-quality` @ `c417faf`, `main` / `phase2-final-refinement` @ `3c44f26`  
**V2.1 Golden Reference SHA-256:** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11` (verified unchanged)

---

## 1. Reference Material Inspection
- **Supplied Video (`media_1795609254612_7881009a.mp4`):**
  - Measured via `ffprobe`: `720×1280` (9:16), `30 fps` CFR, `H.264 / yuv420p / bt709`, `76.136s`, `AAC stereo 44.1 kHz`, `4.57 MB`.
  - Visual & structural lessons extracted (original TerraMind identity only — zero NexaAcademy branding/character copying):
    1. Centralized design token hierarchy (consistent brand header, optional 4-step progress bar, section pills, bold editorial title with accent keyword highlight, readable captions).
    2. Consistent original layered presenter positioned cleanly in lower-frame safe zone with distinct poses, expressions, lighting tint, and subtle idle/speaking motion.
    3. Purposeful motion-graphic primitives (spring-in chips, staggered cards, eased dial counters, controlled impact stamps) synchronized to spoken narration phrases.
    4. Rich layered environments with parallax and clean foreground/background separation.
- **PDF Specification (`Spesifikasi Studio Video Explainer 9 16 ...`):**
  - Audio/narration was NOT transcribed in the PDF (acknowledged honestly).
  - Target production benchmark: `1080×1920 @ 30fps` (configurable profile alongside `720×1280 @ 24fps` CPU preview/standard profile).

---

## 2. Hardware, Runtime & Framework Decision
- **Measured WSL2 Hardware:** `8` CPU cores, `6.8 GiB` available RAM, `911 GB` free disk, no mandatory GPU.
- **Installed Stack:** Python 3.10 `.venv`, Pillow (`PIL`), FFmpeg/FFprobe, local Pocket TTS (`alba`), local `Lato` (Black/Heavy/Bold/Semibold/Medium/Regular), `Ubuntu`, `DejaVu Sans` fonts. (`cairosvg`, `faster_whisper`, `numpy`, Remotion are not installed.)
- **Architectural Decision:** **Retain and upgrade TerraMind's proven Python/Pillow/FFmpeg pipeline** (no disruptive Remotion migration). Adding centralized `design_tokens.py`, original layered `presenter.py`, deterministic `motion_graphics.py`, `episode_timeline.json`, and 5-principle QA directly inside `production/water/semantic/` preserves all `1,365` passing tests and zero external/paid dependencies.

---

## 3. Complete Agent & Subsystem Inventory

| Agent / Module | Current File | Upgraded Responsibility & Contract |
|---|---|---|
| **Researcher** | `agents/researcher.py` | Evidence-backed visual research package (`research_visual_brief.json`: mechanism, scale, stationary/moving behavior, misconceptions) |
| **Fact Checker** | `agents/fact_checker.py` | Scientific claim + visual-mechanism verification returning `PASS` / `NEEDS_REVISION` / `BLOCKED` |
| **Scriptwriter** | `agents/scriptwriter.py` | General-audience retention script (`60–90s`, target `75–85s`, hook → curiosity progression → misconception twist → payoff) |
| **Creative Director** | `agents/creative_director.py` | Episode-level art direction brief consuming centralized `design_tokens.py` |
| **Storyboard / Scene Planner** | `production/water/semantic/planner.py`, `analyzer.py` | Complete scene/sub-shot timeline (`composition_type`, `presenter_state`, `motion_class`, `chips`, `step_progress`, `camera`) |
| **Asset & Illustration** | `production/water/semantic/asset_registry.py`, `presenter.py`, `illustration_kit.py`, `motion_graphics.py` | Original TerraMind layered presenter ("Aria") + domain-locked layered environments + motion-graphic UI primitives |
| **Animator & Camera Director** | `production/water/semantic/declarative_renderer.py`, `camera_engine.py` | 3-category motion discipline (`stationary`, `moving`, `ui_graphic`) + cubic-eased purposeful camera presets |
| **Narration & Caption Sync** | `production/water/pipeline.py`, `render.py`, `pipeline_bridge.py` | Pocket TTS master timeline + audio-derived phrase/caption synchronization (`episode_timeline.json`) |
| **Editor & Audio Mastering** | `production/water/semantic/audio_storytelling.py`, `render.py` | Pacing, transitions, voice-first ducked score, purposeful Foley/SFX, loudness mastering |
| **Multi-Gate QA** | `technical_qa.py`, `semantic_qa.py`, `creative_qa.py` | Technical QA + 3-Gate Semantic/Animation/Visual QA + Composition/Comprehension audits + **Five-Principle Final Gate** |
