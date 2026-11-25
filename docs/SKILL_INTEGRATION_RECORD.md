# TerraMind — Video Production Agent Skills Integration Record

**Date:** 2026-11-22  
**Authoritative Workspace:** `/home/fuadyahya/terramind-phase1`  
**Target Architecture:** Existing TerraMind Water Renderer (`production/water/render.py`, `episode.py`, `assets.py`, `creative_qa.py`) + Flask Screening Room (`production/water/site.py`, `index.html`)

---

## 1. Separation of Agent Skills vs Production Runtime Dependencies

- **Agent Skills** are installed into the project's Antigravity skill directory (`.agents/skills/`) strictly as engineering and creative craft references for designing and improving TerraMind.
- **Production Runtime Dependencies** remain minimal, CPU-only, and offline-safe: **zero new Python packages, zero Node/React runtimes, zero third-party binaries** were added to `.venv` or the installed Screening Room.

---

## 2. Installed & Inspected Skills

| Source Repository | License | Installed Skills (`.agents/skills/`) | Inspected References |
|---|---|---|---|
| `greensock/gsap-skills` | MIT | `gsap-core`, `gsap-timeline`, `gsap-plugins`, `gsap-performance`, `gsap-utils`, `gsap-frameworks`, `gsap-react`, `gsap-scrolltrigger` | `gsap-core/SKILL.md`, `gsap-timeline/SKILL.md`, `gsap-plugins/SKILL.md`, `gsap-performance/SKILL.md` |
| `remotion-dev/skills` | Remotion / MIT skill docs | `remotion-best-practices`, `remotion-captions`, `remotion-maps`, `remotion-render`, `remotion-markup`, `remotion-multimedia`, `remotion-create`, `remotion-docs`, `remotion-interactivity`, `remotion-license`, `remotion-saas`, `remotion-studio`, `remotion-upgrade` | `remotion-best-practices/SKILL.md`, `remotion-captions/display-captions.md`, `remotion-maps/SKILL.md` |
| `heygen-com/hyperframes` | Repo skill docs | `hyperframes`, `hyperframes-cli`, `hyperframes-registry`, `media-use`, `reverse-any-video`, `style-sampling`, `figma`, `remotion-to-hyperframes`, `slideshow` | `hyperframes/SKILL.md`, `references/motion.md`, `references/captions.md`, `references/types/explainer.md`, `references/types/character.md`, `references/types/vertical.md`, `references/types/data.md` |
| `WyattBlue/auto-editor` | Public Domain / Unlicense | `auto-editor`, `auto-editor-effects`, `auto-editor-export`, `auto-editor-transcribe`, `auto-editor-transitions` | `auto-editor/SKILL.md` |
| `FFmpeg/FFmpeg` | LGPL/GPL (already installed `/usr/bin/ffmpeg`) | Built-in TerraMind dependency | Encoding quality (`-crf 18`, `yuv420p`), EBU R128 loudness (`-16 LUFS`, TP `<= -1.5 dBFS`), frame sync, audio analysis |
| `ggml-org/whisper.cpp` | MIT | Evaluated (not installed into production runtime) | Speech alignment trade-off vs CPU/RAM budget & stdlib WAV RMS envelope alignment |
| `yt-dlp/yt-dlp` | Unlicense | Evaluated (optional reference research utility only, not installed) | Reference acquisition policy only; never a production render dependency |
| Custom Wilingonten `SKILL.md` | N/A | **Not present** in workspace or uploaded attachments | No contents fabricated; TerraMind's own Adaptive Hybrid 2D Explainer + Clean MP4 Contract govern output |

---

## 3. Techniques Applied to Existing TerraMind Codebase

1. **Role-Based Easing & Damped Spring Physics (`gsap-core`, `hyperframes/references/motion.md`):**
   - Replaced flat single-curve interpolation in `production/water/render.py` with role-matched eases: long-tailed `_ease_expo_out` / `_ease_power4_out` for arrivals, `_ease_power2_in_out` for camera moves, `_ease_power3_in` for exits and zoom-throughs (40% shorter than entrances), closed-form `_ease_spring(t, damping=0.78)` for physical object settle, and linear strictly for constant mechanical motion (spinning wind blades, pumpjack cycles, electron streams).
2. **Overlapping Timeline Sequencing & Staggers (`gsap-timeline`, `hyperframes/references/motion.md`):**
   - Added `_tl_seg()` overlapping beat scheduler so elements enter when the prior element is ~35–45% complete instead of robotic sequential dumps or all-at-once slides.
3. **Path-Following Motion with Tangent Orientation (`gsap-plugins` MotionPathPlugin):**
   - Added `_eval_path_with_tangent()` to align moving markers, aircraft, arrows, and carriers smoothly to curved route and field tangents.
4. **Grounded Explainer Openings & Selective Human Presence (`hyperframes/references/types/explainer.md`, `types/character.md`):**
   - Grounded openings in human/real-world context where helpful (e.g., a human hand flipping a light switch tracing underground to coal/oil seams; a stargazer beneath polar aurora curtains; human figures representing Education/Health/Employment in HDI comparisons) while keeping mechanisms and physical objects primary when characters add no narrative value.
5. **Progressive Single-Diagram Construction & Real Geographic Silhouettes (`types/explainer.md`, `types/data.md`, `remotion-maps`):**
   - Replaced abstract 4-polygon maps with recognizable stylized 2D world continent silhouettes; ensured diagrams and cutaways assemble part-by-part in narration order (e.g., MOSFET layers building sequentially, then gate channel dynamically turning ON and OFF; earthquake stress → fault snap → P-wave + S-wave propagation).
6. **Clean Typography & Shadow/Scrim Subtitles (`hyperframes/references/captions.md`, `types/vertical.md`, `remotion-captions`):**
   - Replaced heavy dark opaque subtitle rectangles with high-contrast bold typography, soft multi-pass drop shadow + ultra-light translucent feather scrim, selective accent-color highlight on 1 salient content word per cue, and clean Title Case opening titles that land dead-still and vanish cleanly before `3.0s`.
7. **Zero-Dependency Audio Speech-Activity Subtitle Alignment (`auto-editor` / `whisper.cpp` evaluation):**
   - Instead of adding a heavyweight Whisper model or blindly cutting pauses with Auto-Editor, added stdlib WAV RMS speech-envelope segmentation in `production/water/episode.py` (`_measure_speech_segments`) so subtitle cues align more tightly to actual Pocket TTS speech bursts and natural pauses at `<10 ms` CPU cost.
8. **Cause-Driven Transitions & Layered 2.5D Parallax (`hyperframes/references/motion.md`):**
   - Added `zoom_through`, `dip_cut`, and `whip_pan` transitions plus multi-layer parallax camera framing (`_camera_view`) so foreground/midground/background shift at distinct depths.

---

## 4. Techniques Intentionally NOT Adopted (and Why)

- **Remotion React/Chromium Runtime:** Rejected to avoid creating a parallel React video application and duplicating TerraMind's existing Flask + Python Water renderer.
- **HyperFrames HTML-to-Video Capture Runtime:** Rejected to avoid a second rendering pipeline and headless Chromium overhead on a CPU-only 16 GB WSL2 host.
- **GSAP JavaScript Runtime:** Rejected inside the Python renderer because the same deterministic easing, overlapping timelines, springs, and tangent path math run natively in Python with zero browser bridge.
- **Whisper.cpp Runtime Binary:** Not bundled because compiling/distributing native binaries + model weights (~150–500 MB) adds installation fragility and CPU latency on WSL2 when TerraMind already has verbatim script text + deterministic Pocket TTS WAV takes suitable for direct RMS envelope alignment.
- **Auto-Editor CLI Automatic Silence Cutting:** Rejected as an automatic post-processor because blind silence trimming disrupts natural educational narration rhythm and scene-synchronized animation beats; only its audio-activity analysis insight was adapted.
- **yt-dlp:** Not installed as a runtime dependency; remains strictly an optional external reference tool outside production.

---

## 5. Runtime Dependencies Added

**None (0 added).** Production continues to rely exclusively on the existing Python 3.10 + Pillow + FFmpeg + Pocket TTS + Ollama stack.
