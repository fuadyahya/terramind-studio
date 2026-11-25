# TerraMind Screening Room — Release Notes v1.3.0

**Release Version:** `1.3.0`  
**Package:** `TerraMind-ScreeningRoom-v1.3.0.zip` (with `TerraMind-ScreeningRoom-v1.3.0.zip.sha256` and `MANIFEST.sha256`)  
**Supersedes:** `v1.2.0` (preserved untouched)

---

## Highlights

TerraMind `v1.3.0` completes the three-phase engineering roadmap, uniting the **Phase 1 Multi-Provider AI Core**, **Phase 2 Autonomous 2D+3D Production Engine**, and **Phase 3 Multi-Domain Validation, Audiovisual Refinement, Performance Optimization, Security Hardening, and Reproducible Release Engineering**.

### 1. Strict Audiovisual Quality Contract
- **Final Encoded AAC True Peak <= -1.5 dBFS**: Tightened `production/water/technical_qa.py` (`max_true_peak_dbfs = -1.5`), added `-2.0 dBFS` take normalization headroom in `config/settings.json`, and added a transparent `-1.8 dBFS` FFmpeg `alimiter` on dynamic AAC encodes. Measured across all 5 live domains: **`-1.95` to `-1.99 dBFS`**, with **`-16.06` to `-16.11 LUFS`** integrated loudness and **`0`** silence gaps.
- **Metric-Safe Typography & Descender Clearance**: Upgraded `production/water/render.py::plate()` so 2-line titles (`48pt`, step `50px`) and 2-line subtitles (`46pt`, step `50px`) stay strictly inside `TEXT_BANDS` with zero descender collisions against `ART_BOX` (`y=300`) or `PROGRESS_BAR` (`y=1150`). Stripped leaked style meta-phrases from subtitles in `episode.py`.
- **Enhanced 2D+3D Visual Storytelling (~70% 2D + 30% 3D)**: Added narrative-purpose 2D infographics (`hook` reticle, `setup` calibration scale, `mechanism` directional process-flow vectors, `evidence` comparative 5-bar chart, `implication` cause-effect arc, `resolution` synthesis arcs) plus scene-varied low-poly 3D focal geometry and editorial continuity smoothing for 1-scene ping-pong islands.
- **Frame-Accurate Progress Bar**: Fixed global timeline progress bar in `render.py` to track exact elapsed frames `(start_frame + k) / (total_frames - 1)` rather than uniform scene index, eliminating timeline drift on episodes with uneven scene durations.

### 2. Multi-Domain Live Validation (All 5 Pillars Verified 42/42)
Every TerraMind pillar now has an independently verified genuine `LIVE` episode passing **42/42** `verify_production.py` checks, **18/18** Technical Media QA checks, and **8/8** TerraMind V2.1 Creative QA dimensions:
1. **Science** (`20261122T051511Z_why-is-the-sky-blue`) — `117.500s`, `-16.07 LUFS`, `-1.99 dBFS` TP
2. **History** (`20261122T023216Z_how-did-ancient-rome-build-its-roads`) — `122.292s`, `-16.07 LUFS`, `-1.99 dBFS` TP
3. **Technology** (`20261122T031900Z_why-do-batteries-degrade`) — `128.250s`, `-16.06 LUFS`, `-1.98 dBFS` TP
4. **Psychology** (`20261122T034548Z_why-do-we-experience-d-j-vu`) — `117.042s`, `-16.11 LUFS`, `-1.95 dBFS` TP
5. **Phenomena** (`20261122T063805Z_how-does-a-mirage-form`) — `106.459s`, `-16.09 LUFS`, `-1.98 dBFS` TP

### 3. Performance Optimization (Local CPU Ollama)
- Compacted Researcher prompt abstracts (`6,000` → `1,000`/`1,400` chars) while preserving full abstracts in `scholarly_sources`: **Research stage sped up 3.37×–4.25×** (`1,059s` → `249s–314s`).
- Eliminated redundant verbatim text echoing in `VoiceDirector` (`spoken_text: ""` restored deterministically in Python) with concise `delivery_map`: **Voice Plan sped up 2.50×–3.44×** (`272s` → `79s–109s`).
- Added `keep_alive: "15m"` in `OllamaClient` to keep models warm across agent stages.
- Verified live `render_cache/` chunk reuse on resumed jobs: **Render stage sped up 2.14×** (`62s` → `29s`, reusing 5/6 scenes).
- Total single-pass production time reduced from **`2,042s` (34.0 min)** baseline to **`1,275s–1,594s` (21.3–26.6 min)** on CPU-only `qwen2.5:3b` (up to **37.6% faster**) with zero reduction in QA or fact-checking rigor.

### 4. Reliability, Recovery & Screening Room Finalization
- **Stale Lock Crash Recovery**: `_acquire_job_lock()` safely recovers dead-PID `job.lock` files after crashes while blocking active concurrent jobs.
- **Smart Multi-Stage Resume (`--resume-job` & `POST /api/episodes/<id>/resume`)**: Resuming a `DurationGate` or QA failure preserves passed upstream stages, supersedes retried handoff failures cleanly, and merges cumulative LLM provenance (`_combined_llm_metrics()`).
- **Bounded Auto-Repair**: Added 1-attempt script-length auto-repair prior to storyboard/TTS alongside existing duration and Creative QA repairs.
- **Screening Room UX & Security Hardening**:
  - Added `GET /api/episodes/<job_id>/assets/<filename>` (strictly PNG/JSON scoped to `folder/assets/`, symlink-safe).
  - Enforced `takes_dir` containment in `POST /api/episodes` (HTTP 400 on `..`, null bytes, or arbitrary host paths).
  - Surfaced `outcome_class` (`VERIFIED` / `QUALITY_REJECTED` / `FAILED`), Technical QA metrics, Asset Review thumbnails, and one-click Job Resume in `index.html`.
  - Fixed artifact tab mapping (`technical_qa_json`) and active LLM provider banner.
- **Release Packaging**: Upgraded `scripts/build_deployment_package.py` to support deterministic packaging both inside and outside `.git` repositories while maintaining strict secret/binary exclusions.
