# TerraMind Studio — Phase 3 Daily Capacity & Feasibility Assessment (M3)

**Recorded:** 2026-11-27 UTC  
**Target Production Cadence:** **2 verified videos per day** (`720x1280`, `24 FPS`, `<= 90s`, mandatory human review & approval before publication)  
**Target Host:** Dell Latitude 7490 · Intel Core i7-8650U (4C/8T) · `7.7 GiB` WSL2 RAM · CPU-only (`max_concurrency=1`)

---

## 1. Separation of Measured Values vs. Operational Estimates

In accordance with Phase 3 governance, measured benchmark numbers from M3/M4 are separated strictly from operational human-workflow estimates.

### A. Directly Measured Automated Timings (From M3 & M4 Artifacts)
- **Normal End-to-End Automated Episode Runtime (Live Cloud Failover + OpenAlex/Crossref + Pocket TTS + 70:30 2D/3D Render + Full QA):**
  - `history`: **`396.64s` (`6.61 min`)**
  - `story`: **`427.14s` (`7.12 min`)**
  - `space` (sum of clean stages): **`409.00s` (`6.82 min`)**
  - **Measured Median Normal Episode:** **`~6.85 minutes` (`411s`)**
- **Worst-Case Automated Episode Runtime (Large PDF Font Extraction + Repeated Gemini 503/429 Backoffs):**
  - `science` cold run: **`1,022.22s` (`17.04 min`)**
- **Checkpoint Recovery / Re-Render Time (Post-TTS Resume: `episode -> render -> qa -> qa_creative`):**
  - `space` resume: **`181.90s` (`3.03 min`)**
  - `science` resume: **`191.88s` (`3.20 min`)**
  - `S4` crash recovery: **`208.12s` (`3.47 min`)**
- **Pocket TTS Segment Cache Reuse (`S7`):**
  - Cold 10-segment synthesis (`34.08s` audio): **`81.68s`**
  - Warm cache reuse (`10/10` segments): **`0.004s`**
  - Single corrupted segment recovery: **`8.23s`**
- **Topic Discovery Batch (`TopicRadar`):**
  - Measured in M1/Phase 2 live/fallback tests: **`~8–25s`** per batch refresh.

### B. Operational Estimates (Human & External Quota Factors — Not Claimed as Automated Measurements)
- **Human Topic Selection & Queue Approval (Topic Radar -> Daily Queue):** *Estimated `5–10 minutes / video`*.
- **Mandatory Human Screening Room Review (Watch `~70s` MP4, listen to narration audio, verify scholarly citations against `NEEDS_HUMAN_SOURCE_REVIEW` claims, inspect contact sheet, record explicit Creative & Publication approvals):** *Estimated `15–25 minutes / video`*.
- **Editorial Rejection / Re-Topic Rate (e.g., `FactChecker` blocking an unsupported paper as observed on initial `"Why Does Ice Float on Water?"` in `55.9s`, or human reviewer requesting script revision):** *Estimated `0.5–1.0` extra automated attempt per `2` delivered videos (`+1–17 minutes` automated overhead)*.
- **Local Ollama (`qwen2.5:3b` on CPU) Fallback Penalty (if all cloud LLM tiers are simultaneously exhausted):** *Estimated `+4–8 minutes / episode` compared to `gemini-3.5-flash-lite`*.

---

## 2. Two-Videos-Per-Day Capacity Budget (`max_concurrency=1`)

### Automated Compute & Disk Budget for 2 Videos / Day

| Component | Per Video (Measured Normal) | Per Video (Measured Worst-Case) | Daily Total for 2 Videos (Normal -> Worst-Case, incl. 1 Retry/Re-render) | Share of 24h (`1,440 min`) Host Wall Clock |
|---|---:|---:|---:|---:|
| **Automated Pipeline Execution (Compute + TTS + Render + QA)** | `5.3 min` (`~318s` ex-network) | `5.8 min` (`~348s` ex-network) | **`10.6 – 15.0 min / day`** | **`0.7% – 1.0%`** |
| **Provider / Scholarly Network & PDF Wait** | `1.6 min` (`~93s`) | `20.7 min` (`~1,240s`) | **`3.2 – 41.4 min / day`** | **`0.2% – 2.9%`** |
| **Checkpoint Retry / Recovery Allowance (`1` resume + `1` FactCheck stop)** | `0.0 min` | `4.4 min` (`192s + 56s`) | **`0.0 – 8.8 min / day`** | **`0.0% – 0.6%`** |
| **Total Automated Machine Wall Time (2 Videos/Day)** | **`6.9 min`** | **`30.9 min`** | **`13.8 – 65.2 min / day`** | **`1.0% – 4.5%`** |
| **Human Review, Source Check & Approval Time** *(Estimate)* | *`20–35 min`* | *`30–45 min`* | *`40 – 90 min / day`* | *Operator schedule* |
| **Net Persistent Disk Growth (MP4 + JSON + Takes + Cache)** | `133 – 245 MB` | `895 MB` *(3x retry cache)* | **`~300 – 500 MB / day`** (`~9–15 GB / month`) | Manageable on SSD with periodic `render_cache` pruning |

---

## 3. Bottleneck Ranking & Hardware Headroom

1. **Primary Bottleneck (External / I/O): Scholarly PDF Extraction & Cloud Free-Tier Rate Limits (`02_research`, `73s – 1,240s`).**
   - Free-tier `gemini-3.8-flash` enforces a 20 requests/day quota (`HTTP 429`), and high-demand windows trigger `HTTP 503`. Multi-provider failover (`gemini-3.5-flash-lite` -> `groq` -> `openai` -> `ollama`) absorbed every outage cleanly during M4, but per-call `1s + 2s` retry backoffs plus large PDF parsing caused the single `1,240s` outlier on Science.
2. **Secondary Bottleneck (CPU Compute): Frame Composition + FFmpeg H.264 Encoding (`render`, `138s – 176s`).**
   - CPU rendering of `1,587–1,816` frames (`70%` multi-layer 2D + `30%` numpy/Pillow 3D rasterization + audio foley mix + `libx264`) takes `~2.5–3.0 minutes` per episode and peaks at `6.74` 1-minute load average across 8 logical threads.
3. **Tertiary Bottleneck (CPU Compute): Pocket TTS Voice Synthesis (`takes`, `83s – 94s` cold; `0.004s` cached).**
   - Deterministic SHA-256 segment caching eliminates TTS recomputation during downstream render/QA retries (`S7` & `Space`/`Science` checkpoint resumes).
4. **Memory Headroom (`RAM`):**
   - Peak `ru_maxrss` across all 4 live episodes was **`1,074.6 MB` (`1.05 GiB`)**, leaving **`>= 5.5 GiB` (`71%+`)** of the `7.7 GiB` WSL2 memory envelope free at all times. **However, running 2 renders concurrently (`concurrency >= 2`) would double FFmpeg/worker pool contention on a 4-core mobile CPU and risk OOM/latency spikes—confirming `max_concurrency=1` is mandatory.**

---

## 4. Feasibility Verdict

**VERDICT: FEASIBLE WITH WIDE COMPUTE MARGIN (`READY` AT `max_concurrency=1`).**

- Producing **2 verified 65–80s `720x1280 @ 24fps` videos per day** consumes **`14 to 65 minutes` of automated machine time per day** (`1.0%–4.5%` of daily wall clock), leaving **`> 95%` compute headroom** for retries, Topic Radar refreshes, and Screening Room interactive review.
- Operational throughput is bounded primarily by **mandatory human source/creative review (`~40–90 min/day` operator time)** and **cloud LLM free-tier daily request caps** (mitigated by configured secondary models and local Ollama fallback).
