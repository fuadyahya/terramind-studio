# TerraMind Screening Room v1.3.0 — Operating Manual

Complete installation, provider configuration, production workflow, Screening Room operation, troubleshooting, and backup/recovery guide for **TerraMind AI Content Factory (v1.3.0)**.

---

## 1. System Architecture

TerraMind is a local, autonomous short-form educational video production studio delivering vertical **9:16 (720×1280, 24 FPS, H.264/AAC, 95–135s)** episodes with mandatory Technical QA, TerraMind V2.1 Creative QA, and human-gated external publication.

```
TOPIC + PILLAR (science | history | technology | psychology | phenomena)
  │
  ▼
[00 Studio Director]  ──► Production brief & topic lock
[01 Trend Scout]      ──► Structured educational angle
[02 Researcher]       ──► Live OpenAlex + Crossref retrieval & semantic grounding
[03 Fact Checker]     ──► Fail-closed claim verification gate
[04 Scriptwriter]     ──► 270–350 word narration (+ bounded length auto-repair)
[05 Creative Dir.]    ──► 6-scene storyboard with camera/motion directives
[07 Voice Director]   ──► Delivery pacing & pronunciation map (verbatim text preserved)
  │
  ▼
[Voice Synthesis]     ──► Kyutai Pocket TTS per-scene takes (-16 LUFS, -2.0 dBFS margin)
                          + bounded speech-rate duration repair if outside 95–135s
[Episode Assembly]    ──► Machine-readable scene contract + editorial continuity smoothing
[Water 2.0 Renderer]  ──► 70% 2D motion graphics + 30% low-poly 3D accents + narrative HUD
                          + atomic per-scene asset manifest + resumable render_cache/
                          + transparent -1.8 dBFS FFmpeg alimiter before AAC encode
  │
  ▼
[Technical Media QA]  ──► 18 deterministic FFprobe/FFmpeg/asset checks
                          (720x1280, 24fps, H.264/AAC, -16 LUFS, TP <= -1.5 dBFS,
                           AV sync <= 0.05s, 0 decode errors, 0 black/freeze/silence)
[Creative QA V2.1]    ──► 8 mandatory artifact-measured dimensions (no LLM self-grading)
                          + bounded 1-attempt storyboard auto-repair
[Provenance Record]   ──► Self-verifying provenance.json (LIVE vs DEMO honesty rule)
  │
  ▼
[Screening Room UI]   ──► Preview, Asset Review, QA Inspection, Human Approval Gates,
                          Job Resume, Final MP4 Download (auto_publish_allowed = false)
```

---

## 2. Requirements & Clean Installation

### System Prerequisites
- **OS**: Ubuntu 22.04+ (WSL2 or bare metal Linux)
- **Python**: 3.10+ (`python3-venv`, `python3-pip`)
- **FFmpeg & FFprobe**: 4.4+ (`sudo apt-get install -y ffmpeg`)
- **Fonts**: DejaVu Sans/Serif/SansMono (`sudo apt-get install -y fonts-dejavu-core`)
- **Hardware**: 8+ GB RAM recommended; CPU-only supported via Pocket TTS & Ollama

### Step-by-Step Clean Install

1. **Verify Release Integrity**
   ```bash
   sha256sum -c TerraMind-ScreeningRoom-v1.3.0.zip.sha256
   unzip -q TerraMind-ScreeningRoom-v1.3.0.zip
   cd TerraMind-ScreeningRoom-v1.3.0
   sha256sum -c MANIFEST.sha256
   ```

2. **Create Virtual Environment & Install Dependencies**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install --upgrade pip
   pip install -r requirements-dev.txt
   ```

3. **Install Local Voice Engine (Kyutai Pocket TTS)**
   ```bash
   pip install pocket-tts --extra-index-url https://download.pytorch.org/whl/cpu
   ```
   *(Model weights download automatically from HuggingFace on first synthesis and cache under `~/.cache/huggingface/hub/`.)*

4. **Initialize SQLite Ledger**
   ```bash
   python scripts/init_database.py
   ```

5. **Configure Provider Environment**
   Copy `.env.example` to `.env` (never commit `.env` or share it):
   ```bash
   cp .env.example .env
   ```

6. **Run Environment Diagnostics**
   ```bash
   python studio.py doctor
   python studio.py doctor --production
   ```

---

## 3. LLM Provider Setup (Explicit Selection, Zero Silent Fallback)

TerraMind enforces `allow_fallback: false` in `config/settings.json`. It **never** silently switches providers or incurs unrequested paid API usage. Select your provider explicitly via `config/settings.json` or the `TERRAMIND_LLM_PROVIDER` environment variable:

| Provider | Selection | Required Env Vars | Typical Runtime (1 Episode) |
|---|---|---|---|
| **Google Gemini Free Tier** *(preferred cloud default)* | `TERRAMIND_LLM_PROVIDER=gemini` (or `primary: "gemini"`) | `GEMINI_API_KEY` (optional: `GEMINI_MODEL`, `GEMINI_LITE_MODEL`) | ~3–5 minutes |
| **DeepSeek Deploy** *(explicit cloud alternative)* | `TERRAMIND_LLM_PROVIDER=deploy` | `DEPLOY_API_KEY` (optional: `DEPLOY_MODEL`, `DEPLOY_BASE_URL`) | ~3–5 minutes |
| **Local Ollama** *(offline / zero-cost CPU)* | `TERRAMIND_LLM_PROVIDER=ollama` | Local `ollama serve` with `qwen2.5:3b` (`ollama pull qwen2.5:3b`) | ~20–27 minutes (CPU) |

Verify provider connectivity before production:
```bash
python scripts/llm_smoke.py --provider gemini --list-models
python scripts/llm_smoke.py --provider ollama
```

---

## 4. Production Workflows

### A. Command-Line Production (Single Episode)
```bash
export PATH="$PWD/.venv/bin:$PATH"
# Using Gemini Free Tier (with GEMINI_API_KEY exported):
python studio.py produce --topic "Why Is the Sky Blue?" --pillar science

# Using Local Ollama explicitly:
TERRAMIND_LLM_PROVIDER=ollama python studio.py produce \
  --topic "How Did Ancient Rome Build Its Roads?" --pillar history
```
Supported pillars: `science`, `history`, `technology`, `psychology`, `phenomena` (or omit `--pillar` for automatic topic classification).

### B. Resuming a Failed or Interrupted Job
Jobs persist stage state and artifacts to `delivery/jobs/<job_id>/` after every stage. To resume from the last `PASSED` stage (preserving cached research, takes, and `render_cache/` chunks):
```bash
TERRAMIND_LLM_PROVIDER=ollama python studio.py produce \
  --topic "Why Does the Aurora Appear?" \
  --pillar phenomena \
  --resume-job <job_id>
```
- Resuming a `DurationGate` failure automatically preserves `manager`, `scout`, `research`, and `fact_check` and regenerates from `script` onward.
- Resuming a `qa` / `qa_creative` rejection re-assembles, re-renders (reusing unchanged scene chunks from `render_cache/`), and re-validates.

### C. Independent Verification
Every finished episode can be independently audited (42 deterministic checks):
```bash
python scripts/verify_production.py delivery/jobs/<job_id>
```

### D. Screening Room Web Interface
Start the local Screening Room:
```bash
bash scripts/start_screening_room.sh
# Default: http://127.0.0.1:8080 (or --host / --port / PORT=...)
```
Screening Room capabilities:
1. Submit topics & select content pillar (or auto-classify)
2. Start live or explicitly labelled demo jobs
3. Monitor live stage-by-stage progress & elapsed timings
4. Inspect failure classification (`QUALITY_REJECTED` vs `FAILED`) and resume failed jobs in one click
5. Browse persistent episode history (survives browser refresh and server restart)
6. Preview rendered 720×1280 MP4 with HTTP range seeking
7. Review all 18 Technical QA checks (LUFS, True Peak dBFS, codec, sync, frame integrity)
8. Review all 8 TerraMind V2.1 Creative QA dimensions & measured evidence
9. Inspect per-scene generated PNG assets via `/api/episodes/<job_id>/assets/<filename>`
10. Inspect Production Provenance (`LIVE` vs `DEMO`, LLM calls, scholarly source IDs, fact-check accounting)
11. Record human approvals (`creative_review` and `publication` gates — append-only audit trail)
12. Download verified MP4 master (`/api/episodes/<job_id>/download`) for manual external upload

> **Publication Safety**: Automatic publishing is permanently disabled (`auto_publish_allowed: false`). No upload endpoints exist.

---

## 5. Troubleshooting Guide

| Symptom | Cause | Resolution |
|---|---|---|
| `REFUSED_BEFORE_JOB_CREATION` (`409`) | Missing API key, unreachable Ollama/OpenAlex/Crossref, or missing `pocket-tts`/`ffmpeg` | Run `python studio.py doctor --production` to inspect exact failing checks; fix dependencies and retry. |
| `Fact Checker requires revision` (`QualityGate`) | Claims lacked direct scholarly support or contradicted abstracts | Inspect `03_fact_check.json`; narrow or rephrase the topic to match peer-reviewed literature, then re-run. |
| `DurationGate` (`< 95s` or `> 135s`) | Script word count produced speech outside the delivery window beyond natural speed adjustment | Resume with `--resume-job <job_id>` (or Screening Room Resume button); pipeline automatically regenerates script with length guidance while preserving research. |
| `CREATIVE_QA_FAILED` (`QUALITY_REJECTED`) | One of the 8 V2.1 dimensions failed after bounded auto-repair | Inspect `creative_qa.json` for exact measured values vs limits; fix storyboard/content and resume. Never lower thresholds. |
| `DuplicateJobError` (`job.lock`) | Job is actively running in another process | Wait for completion. Stale locks from crashed PIDs are automatically detected and recovered on next start/resume. |
| Slow CPU production (~20–27 min) | Local `qwen2.5:3b` runs on CPU | Configure `GEMINI_API_KEY` (Free Tier) or `DEPLOY_API_KEY` for ~3–5 min total runtime, or keep Ollama for zero-cost offline execution. |

---

## 6. Backup & Recovery

### Authoritative State Model
- **Filesystem (`delivery/jobs/<job_id>/`)** is the single source of truth for all job artifacts, `status.json`, `provenance.json`, `technical_qa.json`, `creative_qa.json`, `approvals.json`, `assets/`, `takes/`, and `film.mp4`.
- **SQLite Ledger (`database/terramind.db`)** is a query index kept in sync alongside disk state.

### Creating a Backup
```bash
# 1. Back up the SQLite database safely (online backup API)
python studio.py db backup

# 2. Archive verified episodes and configuration (excluding .env secrets if sharing)
tar -czf terramind_backup_$(date -u +%Y%m%dT%H%M%SZ).tar.gz \
  delivery/jobs/ database/backups/ config/settings.json
```

### Restoring After Host Failure or Migration
1. Extract the release package and restore `delivery/jobs/` and `config/settings.json`.
2. Re-initialize and resynchronize the SQLite ledger from the authoritative job directories:
   ```bash
   python scripts/init_database.py
   python scripts/sync_jobs_ledger.py
   ```
3. Verify restored episodes remain accessible in Screening Room (`GET /api/episodes`) and pass `scripts/verify_production.py`.
