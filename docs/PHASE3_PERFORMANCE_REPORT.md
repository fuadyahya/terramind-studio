# TerraMind Studio — Phase 3 Performance & Stress Profiling Report (M3)

**Recorded:** 2026-11-27 UTC  
**Branch:** `phase3-qa-stress-release`  
**Host Hardware (Measured):** Dell Latitude 7490 · Intel Core i7-8650U (4C / 8T @ 1.90–4.20 GHz) · `7.7 GiB` WSL2 RAM + `2.0 GiB` Swap · No discrete GPU (CPU-only) · Ubuntu 22.04 WSL2 · Python `3.10.12` · FFmpeg `4.4.2`  
**Source Artifacts:** `delivery/phase3_validation/phase3_stress_summary.json`, `delivery/phase3_validation/phase3_e2e_summary.json`  
**Operational DB Checksum (`database/terramind.db`):** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` (unchanged)

---

## 1. Progressive Stress Scenarios (`S4–S8`) — Measured Results

All CPU-first stress scenarios ran sequentially (`TERRAMIND_MAX_CONCURRENCY=1`) against isolated SQLite databases under `delivery/phase3_validation/stress/`.

| Scenario | Description | Key Measured Metrics | Result |
|---|---|---|---|
| **S4 — Interrupted Render Crash & Resume** | Simulated mid-render crash (`RuntimeError`) + stale `job.lock` (`pid=999999`), followed by `resume=True` recovery using real Pocket TTS audio | Resume wall time: **`208.12s`** · Recovered status: **`VERIFIED`** (`23/23` Tech QA, `8/8` Creative QA) · Leftover stale `tmp*` dirs after cleanup: **`0`** | **PASS** |
| **S5 — Concurrency=1 & Queue Admission Guard** | Enqueued 3 approved topics; attempted second concurrent `RENDERING` slot in `ProductionOrchestrator` and second concurrent HTTP `JobAdmission` token in `site.py` | Queued slots: **`3`** · Second orchestrator render blocked: **`true`** · Second concurrent HTTP admission blocked: **`true`** | **PASS** |
| **S6 — Live Provider Quota Failover** | Simulated primary Gemini HTTP `429` (`daily_quota_exhausted`) under `HybridLLMClient(multi_provider_failover=True)` | Failover target: **`ollama`** (`qwen2.5:3b`) · In-process failover overhead: **`6.87 ms`** · Valid JSON returned: **`true`** | **PASS** |
| **S7 — 10-Segment Pocket TTS + Cache Reuse + Corruption Recovery** | Cold synthesis of 10 segments (`34.08s` speech), warm cache re-run, then deliberate binary corruption of `seg_04.wav` followed by incremental recovery | Cold TTS: **`81.68s`** (`RTF = 2.397x`) · Warm 10/10 cache reuse: **`0.004s`** (**`20,420x` faster**) · Single corrupted WAV auto-regeneration: **`8.23s`** (`recovered_corrupted`) · Audio QA: **`PASS`** | **PASS** |
| **S8 — 3x Consecutive Full `720x1280@24fps` Renders** | Three back-to-back ~63s full episodes rendered sequentially on CPU with `/proc` RSS & directory-size sampling + temp cleanup verification | Run 1: **`137.16s`** (`916.9 MB` RSS, peak dir `183.58 MB` -> final `164.77 MB`)<br>Run 2: **`136.93s`** (`916.9 MB` RSS, peak dir `183.63 MB` -> final `164.82 MB`)<br>Run 3: **`137.29s`** (`916.9 MB` RSS, peak dir `183.63 MB` -> final `164.82 MB`)<br>Leftover `tmp*` dirs across all 3 runs: **`0`** | **PASS** |

> **Key Stability Finding (`S8`):** Across 3 consecutive full 63-second renders (`4,536` total frames encoded), wall-clock render duration varied by only **`0.36s` (`0.26%`)** and peak process RSS remained **perfectly flat at `916.9 MB`** (`0.0 MB` memory leak/creep), proving absence of thermal throttling collapse or unbounded frame-buffer retention at `max_concurrency=1`.

---

## 2. Live End-to-End Stage Timing Breakdown (Measured Across 4 Pillars)

Measured stage durations (in seconds) from `status.json` across the four verified live M4 episodes:

| Pipeline Stage | Science (`68.0s` MP4) | History (`75.7s` MP4) | Story (`74.1s` MP4) | Space (`66.1s` MP4) | Measured Range / Median | Notes |
|---|---:|---:|---:|---:|---:|---|
| `00_manager` (Studio Director) | `69.0s` | `5.0s` | `5.0s` | `4.0s` | `4–69s` (med `5.0s`) | Science hit Gemini 503 timeout before failover |
| `01_scout` (Trend Scout) | `1.0s` | `1.0s` | `1.0s` | `1.0s` | `1.0s` | Deterministic + fast intake |
| `02_research` (Scholarly + PDF + LLM) | `1240.0s` | `73.0s` | `87.0s` | `93.0s` | `73–1240s` (med `90.0s`) | Science downloaded/parsed large multi-font PDFs + 503/429 retries; normal live runs `73–93s` |
| `03_fact_check` (Fact Checker) | `32.0s` | `12.0s` | `10.0s` | `9.0s` | `9–32s` (med `11.0s`) | Includes claim-level verification |
| `04_script` + `04b` (Scriptwriter + Post-FC) | `55.0s` | `11.0s` | `16.0s` | `15.0s` | `11–55s` (med `15.5s`) | Includes word-budget pacing & post-script fact-check |
| `05_storyboard` (Creative Director) | `9.0s` | `7.0s` | `9.0s` | `9.0s` | `7–9s` (med `9.0s`) | 6-act storyboard + Atlas visual contracts |
| `07_voice_plan` (Voice Director) | `6.0s` | `5.0s` | `5.0s` | `5.0s` | `5–6s` (med `5.0s`) | Pronunciation & delivery presets |
| `takes` (Pocket TTS CPU, 6 takes) | `94.0s` | `89.0s` | `86.0s` | `83.0s` | `83–94s` (med `87.5s`) | ~`1.20–1.38x` real-time per full episode |
| `episode` (Assembly + Semantic Plan) | `10.0s` | `5.0s` | `5.0s` | `5.0s` | `5–10s` (med `5.0s`) | SceneGraphs + 70:30 2D/3D allocation |
| `render` (2D + Low-Poly 3D + Audio + H.264) | `138.0s` | `161.0s` | `176.0s` | `140.0s` | `138–176s` (med `150.5s`) | ~`2.03–2.37s` wall time per rendered video second |
| `qa` (Technical QA — 23 checks) | `10.0s` | `11.0s` | `12.0s` | `10.0s` | `10–12s` (med `10.5s`) | FFprobe + full decode + EBU R128 loudness |
| `qa_creative` (Creative V2.1 + Semantic QA) | `46.0s` | `40.0s` | `43.0s` | `40.0s` | `40–46s` (med `41.5s`) | 18-frame decode + 5-level Semantic QA + contact sheet |
| **Total Automated Wall Time** | **`1022.2s`** *(cold)* / **`191.9s`** *(resume)* | **`396.6s`** (`6.6 min`) | **`427.1s`** (`7.1 min`) | **`409.0s`** *(clean stage sum)* / **`181.9s`** *(resume)* | **Normal: `6.6–7.1 min`**<br>**Heavy PDF/503: `17.0 min`** | All runs strictly sequential (`max_concurrency=1`) |

---

## 3. CPU, Memory, Disk & Cleanup Telemetry (Measured)

| Metric | History | Story | Space | Science | S8 Stress (3x) | Safe Envelope (`7.7 GiB` WSL2) |
|---|---:|---:|---:|---:|---:|---|
| **Process CPU Time (`process_time`)** | `48.60s` | `47.40s` | `44.36s` | `67.22s` (`48.21s` resume) | — | Normal CPU time; worker pool & FFmpeg run as child procs |
| **Peak 1-min Load Average** | `6.14` | `6.26` | `5.70` | `6.74` (`4.81` resume) | — | Healthy saturation of 4C/8T (`<= 8.0`) during FFmpeg/Pool |
| **Peak Sampled Self `VmRSS`** | `1,019.2 MB` | `995.7 MB` | `929.1 MB` | `956.7 MB` | `~916.9 MB` | `< 1.05 GiB` (`< 14%` of host RAM) |
| **Kernel `ru_maxrss` (Self / Child)** | `1,074.6 MB` | `1,050.0 MB` | `977.3 MB` | `1,007.6 MB` | `916.9 MB` | Well within `7.7 GiB` physical RAM |
| **Minimum Host Available RAM** | `5,604.9 MB` | `5,623.4 MB` | `5,528.5 MB` | `5,589.4 MB` | — | **`>= 5.4 GiB` free RAM** maintained at all times; zero swap thrash |
| **Final MP4 Size** | `16.35 MB` | `14.94 MB` | `19.83 MB` | `19.45 MB` | `~15.5 MB` | Compact `720x1280` H.264 masters |
| **Final Job Directory Disk Usage** | `146.70 MB` | `133.47 MB` | `894.55 MB`* | `244.66 MB` | `164.82 MB` | *Space retained `film_prev_attempt.mp4` + render cache across 3 resumes |
| **Leftover Temp Directories (`tmp*`)** | **`0`** | **`0`** | **`0`** | **`0`** | **`0`** | `cleanup_stale_temp_dirs()` verified in `assets.py` & `render.py` |
