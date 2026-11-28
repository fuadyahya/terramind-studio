# TerraMind Studio — Operations Runbook (Phase 3 Release Reference)

**Authoritative Repository:** `/home/fuadyahya/terramind-phase1`  
**Release Validation Branch:** `phase3-qa-stress-release`  
**Operating Posture:** Localhost-first (`127.0.0.1`), CPU-native (`max_concurrency=1`), human-gated (`AUTO_PUBLISH_ALLOWED = False`).

---

## 1. Validated Host & Toolchain Prerequisites

TerraMind Studio is validated on **Ubuntu 22.04 LTS** (bare metal or WSL2) without requiring a discrete GPU or Blender for its default hybrid 70:30 2D + low-poly 3D production pipeline.

| Component | Validated Version | Required For | Verification Command |
|---|---|---|---|
| **Python** | `Python 3.10.12` (`3.10`–`3.11` supported) | All agents, renderer, Flask UI, SQLite | `.venv/bin/python --version` |
| **FFmpeg / FFprobe** | `4.4.2-0ubuntu0.22.04.1` | `720×1280 @ 24 fps` H.264/AAC encoding, EBU R128 loudness, Technical QA | `ffmpeg -version && ffprobe -version` |
| **Pocket TTS** | `pocket-tts==4.0.1` (`torch==2.14.1+cpu`, `numpy==2.2.6`, `scipy==1.15.3`) | Local CPU English voice synthesis (`voice_backend="pocket_tts"`) | `.venv/bin/pocket-tts --help` |
| **Ollama (Local Fallback)** | `ollama 0.40.15` (`qwen2.5:3b`, `qwen2.5:1.5b`) | Local LLM fallback when cloud providers hit HTTP `429` or network outages | `ollama --version && ollama list` |
| **SQLite** | Python stdlib `sqlite3` (WAL mode, schema `v6`, `32` tables) | Operational ledger (`database/terramind.db`) & asset catalog | `.venv/bin/python scripts/init_database.py --check-only` |

---

## 2. Clean Environment Provisioning

> **Dependency Reproducibility Note:** `requirements.txt` pins core web/image/PDF packages (`Flask==3.1.3`, `pillow==12.3.0`, `pypdf==7.1.1`, `imageio-ffmpeg==0.8.1`), while `pocket-tts` and CPU PyTorch wheels are installed via `--extra-index-url https://download.pytorch.org/whl/cpu` (`scripts/bootstrap_ubuntu.sh --with-tts`). Install exact validated versions below when provisioning a new host.

```bash
# 1. System packages
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip curl git ffmpeg

# 2. Virtualenv + pinned runtime & test packages
cd /home/fuadyahya/terramind-phase1
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/pip install "pocket-tts==4.0.1" "numpy==2.2.6" "scipy==1.15.3" "requests==2.34.2" \
  --extra-index-url https://download.pytorch.org/whl/cpu

# Optional: install PyCA cryptography ONLY if migrating CredentialVault from tmv1: to AES-256-GCM (tmv2:)
# .venv/bin/pip install "cryptography>=42.0"

# 3. Local fallback LLM models
ollama pull qwen2.5:3b
ollama pull qwen2.5:1.5b

# 4. Initialize & verify SQLite schema (6 migrations, 32 tables)
mkdir -p delivery/jobs outputs logs
.venv/bin/python scripts/init_database.py --sync
```

---

## 3. Environment Variables & Provider Configuration

1. Copy `.env.example` to `.env` and lock file permissions to `0600`:
   ```bash
   cp .env.example .env
   chmod 600 .env
   ```
2. Configure at least one primary cloud LLM key alongside local Ollama fallback:
   - `LLM_PROVIDER_ORDER=gemini,groq,openai,ollama`
   - `LLM_FAILOVER_ENABLED=true`
   - `GEMINI_API_KEY=...` *(Note: Google Gemini Free Tier limits `gemini-3.8-flash` to 20 RPD; configure paid billing or also set `GROQ_API_KEY` / `OPENAI_API_KEY` for uninterrupted 2-videos/day operation.)*
   - `OLLAMA_BASE_URL=http://127.0.0.1:11434` and `OLLAMA_MODEL=qwen2.5:3b`
3. **API Bind & Token Security (`SEC-01`):**
   - Localhost operation (`127.0.0.1`) works out-of-the-box without exposing LAN ports.
   - If binding to a non-loopback address (`HOST=0.0.0.0`), `site.py` **refuses startup** unless `TERRAMIND_API_TOKEN` is set to a strong random secret (`>=24` chars), which must then be supplied via `Authorization: Bearer <token>` or `X-TerraMind-Token` on all mutating `POST`/`PUT`/`PATCH`/`DELETE` `/api/*` requests.

---

## 4. Starting, Verifying & Stopping TerraMind Studio

### 4.1 Pre-Flight Readiness Check
```bash
cd /home/fuadyahya/terramind-phase1
.venv/bin/python studio.py doctor
.venv/bin/python scripts/bootstrap_ubuntu.sh --check
```

### 4.2 Start the Screening Room & 13-Section Studio Console
```bash
# Default loopback background daemon (http://127.0.0.1:8080, logs in delivery/screening_room.log)
scripts/start_screening_room.sh

# Foreground mode on custom port
PORT=8080 scripts/start_screening_room.sh --foreground
```

### 4.3 Verify Live System Health
Open `http://127.0.0.1:8080` → **System Health** tab (or query `GET http://127.0.0.1:8080/api/studio/system-health`) and confirm:
- `SQLite Integrity: ok`
- `Pocket TTS: READY`, `FFmpeg: READY`, `FFprobe: READY`
- `CPU Utilization`, `RAM Utilization` (`>= 2.0 GB` free recommended before starting a render), and `Disk Usage` (`NORMAL`, `>= 5 GB` free)
- `Active Production & Queue Status`: slot available (`max_concurrency=1`)

---

## 5. Standard Daily Production Workflow (2 Videos / Day Capacity)

TerraMind enforces **single-concurrency rendering (`max_concurrency=1`)** to keep peak RSS around `~0.95–1.07 GB` (`~5.5–6.0 GB` free RAM on an 8 GB host) and render wall-clock at `~6–8 minutes` per 63–76s episode (`~13–16 minutes/day` total machine time for 2 videos/day).

1. **Discover or Enter Topic (`Step 1–2`):**
   - Open **Topic Radar** (`science`, `history`, `space`, `psychology`, `phenomena`, `story`) to pick a non-duplicate candidate, or enter a topic directly in **Production Monitor** (`AI Script Mode` or verbatim `Manual Script Mode`, strict `<= 90.0s` cap).
2. **Automated Multi-Agent Execution (`Step 3–9`):**
   - Pipeline executes `Research → Fact Check → Script (+ Post-Script Fact Check & Story QA) → Creative Direction & 70:30 2D/3D Planning → Voice Plan & Pocket TTS Takes → Episode & Water 4.0 / LowPoly3D Render → Technical QA (23 checks) → Creative QA (8/8) & Semantic QA`.
3. **Mandatory Human Screening (`Step 10` — NEVER Rubber-Stamp Warnings):**
   - Watch the `720×1280 @ 24 fps` master in the cinema player and inspect `Contact sheet & scene previews`.
   - **Critical Rule:** Never treat `fact_check: NEEDS_HUMAN_SOURCE_REVIEW` or `semantic_qa: NEEDS_HUMAN_REVIEW` as an automatic pass:
     - When `fact_check` reports `NEEDS_HUMAN_SOURCE_REVIEW` (scholarly metadata/abstract retrieved rather than full PDF text), verify key numerical/historical claims against the cited DOIs in `Research, claims & fact check`.
     - When `semantic_qa` reports `NEEDS_HUMAN_REVIEW`, visually inspect every flagged segment (`segments_needing_review`). If any scene shows an off-subject diagram or cross-topic plate, **Reject creative review** (with notes) or upload a corrected `720×1280` PNG via `Replace Plate PNG`.
4. **Two-Step Human Sign-Off (`Step 11`):**
   - Enter your real human name (automated/agent names are blocked by `FORBIDDEN_AUTOMATED_REVIEWERS`).
   - Click **`1. Approve creative review`**, then **`2. Approve publication`**. Both approvals bind cryptographically to `film_sha256` and `production_report_sha256`; any subsequent file or plate change invalidates approval automatically.
5. **Delivery (`Step 12`):**
   - Click **`Download master ↓`** for manual upload, or use **Publishing Manager** (`DRY_RUN` first, then explicit operator-initiated dispatch). Automatic background publishing is permanently disabled (`AUTO_PUBLISH_ALLOWED = False`).

---

## 6. Routine Maintenance & Isolated Testing

- **Run Regression Tests Safely (Never Against Operational DB):**
  ```bash
  TMPDB=$(mktemp -d /tmp/tm_test_XXXXXX)
  TERRAMIND_DB_PATH="$TMPDB/test.db" TERRAMIND_ASSET_DB_PATH="$TMPDB/assets.db" \
    .venv/bin/python -m pytest -q
  rm -rf "$TMPDB"
  ```
- **Daily Backup Before Batch Runs:** Follow `docs/TERRAMIND_RECOVERY_RUNBOOK.md` Section 1 to create a `0600` SQLite backup and Git bundle prior to major maintenance.
