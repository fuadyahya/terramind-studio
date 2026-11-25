# Deployment & Rollback Runbook — WSL Ubuntu 22.04

TerraMind AI Content Factory · Screening Room · package **v1.2.0**

This is the operator's document for installing the studio on WSL2 Ubuntu 22.04
(or any Ubuntu 22.04 host), proving that real production dependencies work,
starting the website, and rolling back if a deployment misbehaves.

It is deliberately explicit about what is **not** certified: an episode only
counts as real production when `scripts/verify_production.py` exits 0 on it and
its `provenance.json` says `production_mode: LIVE`. See §9.

---

## 0. What is in the package

Source only. No credentials, no virtualenv, no cached model weights, no
generated audio, no generated job artifacts.

| Group | Contents |
| --- | --- |
| Pipeline | `agents/`, `core/`, `integrations/`, `production/water/`, `studio.py` |
| Website | `production/water/{site.py,index.html}` — the Screening Room |
| Data | `database/{schema.py,manager.py}` (ledger v3), `config/settings.json` |
| Operations | `scripts/bootstrap_ubuntu.sh`, `scripts/start_screening_room.sh`, `scripts/live_acceptance.sh`, `scripts/init_database.py`, `scripts/write_provenance.py` |
| Verification | `scripts/verify_production.py`, `scripts/live_research_probe.py`, `scripts/deploy_smoke.py`, `production/water/creative_qa.py` |
| Pre-flight | `core/production_readiness.py`, `core/production_record.py` |
| Tests | `tests/` (1063 gated, incl. 29 subtests) |
| Docs | `docs/` |
| Manifest | `PACKAGE_INFO.json`, `MANIFEST.sha256` (per-file SHA-256) |

`production/water/atlas.png`, `cycle.svg` and `take1-5.mp3` are vendored Water
v1.0.0 assets that `render.py` pastes for the fixture episode; they are tracked
source, not generated output, and `tests/test_water_fixture_preserved.py` pins
their hashes.

---

## 1. Verify the download before doing anything else

```bash
sha256sum -c TerraMind-ScreeningRoom-v1.2.0.zip.sha256
unzip -q TerraMind-ScreeningRoom-v1.2.0.zip
cd TerraMind-ScreeningRoom-v1.2.0
```

The archive is built deterministically (sorted entries, fixed 1980 timestamps,
permissions preserved) by `scripts/build_deployment_package.py`, so the same
tree always produces the same SHA-256. `MANIFEST.sha256` inside the archive
lists a hash per file:

```bash
sha256sum -c MANIFEST.sha256          # every shipped file, individually
```

---

## 2. Host requirements

| Requirement | Why | Check |
| --- | --- | --- |
| Ubuntu 22.04 (WSL2 or bare metal) | validated platform | `lsb_release -a` |
| Python 3.10+ (3.11 validated) | runtime | `python3 -V` |
| `ffmpeg` + `ffprobe` | encoding, and the independent probe that verifies the master | `ffmpeg -version` |
| `pocket-tts` | real narration (Pulls `torch`; first use downloads weights from `huggingface.co`) | `pocket-tts --help` |
| `DEPLOY_API_KEY` | the only LLM provider in production mode | `printenv DEPLOY_API_KEY \| wc -c` |
| Outbound HTTPS to `api-cdn.deploy.com` | LLM inference | step 4 of the acceptance script |
| Outbound HTTPS to `api.openalex.org` / `api.crossref.org` | live research evidence | step 5 |
| Outbound HTTPS to `huggingface.co` (first run only) | pocket-tts weights | step 6 |
| ~4 GB free | torch + weights + rendered masters | `df -h .` |

WSL2 note: the website binds `0.0.0.0:8080` so it is reachable from Windows.
Open `http://localhost:8080` in the Windows browser; WSL2 forwards the port.

---

## 3. Install

One command:

```bash
bash scripts/bootstrap_ubuntu.sh --with-tts
```

It is idempotent and does, in order: apt packages (`python3`, `python3-venv`,
`python3-pip`, `curl`, `ffmpeg`) → `.venv` → `pip install -r requirements.txt`
→ `pocket-tts` (CPU wheel index) → `delivery/jobs` + `outputs/` → ledger
initialisation/migration → `studio.py doctor` → the production readiness
pre-flight, printed with every blocker named.

Manual equivalent:

```bash
sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip curl ffmpeg
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip && pip install -r requirements.txt
pip install pocket-tts --extra-index-url https://download.pytorch.org/whl/cpu
python scripts/init_database.py --sync
python studio.py doctor
```

Already-installed host, verify only:

```bash
bash scripts/bootstrap_ubuntu.sh --check
```

### Credentials

```bash
cp .env.example .env          # then edit .env and paste the key
set -a && . ./.env && set +a
```

`.env` is git-ignored, never packaged, and never read by any test. No
credential value is ever printed by the doctor, the pre-flight, the API or the
website — only presence and length.

---

## 4. Configuration schema and safe defaults

`config/settings.json` is the only configuration file. The values that decide
whether a run is production are:

```jsonc
"llm": {
  "provider": "hybrid",           // Deploy primary, Ollama only if allowed
  "primary":  "deploy",           // production requires exactly "deploy"
  "fallback": "ollama",           // named, but unreachable in production
  "allow_fallback": false,        // MANDATORY false: a Deploy failure fails
                                  // the job instead of silently switching model
  "deploy": {
    "base_url": "https://api-cdn.deploy.com/api/v1",
    "model": "deepseek-ai/deepseek-v4.1-flash-1017",
    "temperature": 0.55, "timeout_seconds": 60, "max_retries": 3
  }
},
"safety": {
  "require_human_review_before_publish": true,   // MANDATORY true
  "auto_publish_enabled": false                  // MANDATORY false
},
"audio": {
  "voice": "alba",              // built-in pocket-tts English voice
  "language": "english",        // a pocket-tts language id, not "English"
  "device": "cpu", "quantize": false, "temperature": 0.7,
  "target_lufs": -16.0, "true_peak_dbfs": -1.5,
  "speech_rate": 0.925, "duration_tolerance_seconds": 5
},
"target_duration_min_seconds": 95,
"target_duration_max_seconds": 135,
"database": { "enabled": true, "path": "database/terramind.db" }
```

Environment overrides (all optional except the key):

| Variable | Default | Effect |
| --- | --- | --- |
| `DEPLOY_API_KEY` | — | required for any production LLM call |
| `DEPLOY_BASE_URL` | `https://api-cdn.deploy.com/api/v1` | OpenAI-compatible root |
| `DEPLOY_MODEL` | `deepseek-ai/deepseek-v4.1-flash-1017` | primary model |
| `DEPLOY_LITE_MODEL` | same as `DEPLOY_MODEL` | model for "lite"-routed agents |

The pre-flight refuses production if `allow_fallback` is true, if
`auto_publish_enabled` is true, if `require_human_review_before_publish` is
false, or if `primary` is anything other than `deploy`. These are policy, not
preferences: do not change them to make a run succeed.

### Database

`scripts/init_database.py` creates or migrates the ledger to schema v3
(`production_jobs`, `approvals`, `agent_executions`, …). Migrations are
idempotent and never rewrite existing rows.

```bash
python scripts/init_database.py                 # migrate + report + mirror check
python scripts/init_database.py --check-only    # never write
python scripts/init_database.py --sync          # also repair the mirror
python scripts/sync_jobs_ledger.py --check      # mirror consistency only
```

The filesystem (`delivery/jobs`) is authoritative; the database is a mirror the
website reads for history, gates and the dashboard. If they ever disagree,
`--sync` repairs the database from the job folders. It never invents a job and
never rewrites `created_at`.

---

## 5. Prove real production end to end — one command

```bash
scripts/live_acceptance.sh
```

Fifteen ordered steps, stopping at the first failure, because a later step is
meaningless without the earlier one:

| # | Step | Fails with |
| --- | --- | --- |
| 1 | virtualenv + Flask/Pillow importable | exit 2 |
| 2 | `studio.py doctor` (policy, providers, binaries) | exit 2 |
| 3 | `studio.py doctor --production` | informational |
| 4 | `ffmpeg`, `ffprobe`, `pocket-tts` on PATH | exit 2 |
| 5 | Deploy connectivity — a real inference call | exit 2 |
| 6 | OpenAlex / Crossref retrieval | exit 2 |
| 7 | `pocket-tts` synthesises a real sentence | exit 2 |
| 8 | the synthesised take is real audio (independent `ffprobe`) | exit 2 |
| 9 | live research with the configured LLM | informational |
| 10 | the readiness pre-flight as a whole | exit 2 |
| 11 | produce ONE science episode in production mode | exit 1 |
| 12 | `verify_production.py` on the real MP4 | exit 1 |
| 13 | `provenance.json` classifies the job `LIVE` | exit 1 |
| 14 | the job is visible in the Screening Room API | exit 3 |
| 15 | the review payload carries the LIVE record, `auto_publish_allowed: false` | exit 3 |

Options:

```bash
scripts/live_acceptance.sh --dry-run          # print every command, run none
scripts/live_acceptance.sh --skip-network     # binaries + policy only
scripts/live_acceptance.sh --topic "..." --pillar science --out delivery/acceptance
```

**Demo mode is never used by this script.** If a dependency is missing it exits
non-zero and names it; it does not fall back to demo, and it does not print a
credential value.

---

## 6. Start the website

```bash
scripts/start_screening_room.sh                       # background, 0.0.0.0:8080
scripts/start_screening_room.sh --foreground          # stay attached
HOST=127.0.0.1 PORT=9000 scripts/start_screening_room.sh
```

The script exports `.venv/bin` onto `PATH` (so `ffmpeg`/`ffprobe` resolve),
initialises the ledger if needed, prints the readiness verdict, then serves
`production.water.site`. It writes `delivery/screening_room.log` and
`delivery/screening_room.pid`.

```bash
curl -s http://127.0.0.1:8080/api/providers              # capability flags
curl -s http://127.0.0.1:8080/api/production-readiness   # 200 ready / 503 not
curl -s http://127.0.0.1:8080/api/episodes               # job history
kill "$(cat delivery/screening_room.pid)"                # stop
```

The Screening Room is the production interface and is unchanged in this
release: same job history, same two approval gates (`creative_review`, then
`publication`), same artifact management, same eight TerraMind V2.1 creative
dimensions. Two additions, both additive:

* `GET /api/production-readiness` — the pre-flight as JSON (200 ready, **503**
  not ready).
* every job payload now carries `production_record` (`LIVE`/`DEMO` with the
  reason list) and the history cards show the mode chip.

A browser job and a CLI job are the same thing: both write
`delivery/jobs/<id>/`, both mirror into the ledger, both appear in the history.

```bash
python studio.py produce --topic "Why Do Octopuses Have Three Hearts?" --pillar science
```

---

## 7. Production versus demo — how the system keeps them apart

Three independent layers, all of which must agree:

**1. Before the job exists — the pre-flight** (`core/production_readiness.py`).
A production request (CLI without `--demo`, or `POST /api/episodes` without
`demo: true`) is refused *before any job directory or ledger row is created*:

* CLI → prints the report and exits **3** with
  `status: REFUSED_BEFORE_JOB_CREATION`.
* API → **409** `PRODUCTION_DEPENDENCIES_UNAVAILABLE` with
  `job_created: false`, `blockers`, `missing`, `requirements[]` and
  `auto_publish_allowed: false`.

Blocking in production mode: `llm.primary == "deploy"` and
`allow_fallback == false`; human review on and auto-publish off;
`DEPLOY_API_KEY` present; a model id resolvable; `ffmpeg`, `ffprobe` and
`pocket-tts` on PATH; narration backend `pocket_tts` with **no** `takes_dir`;
`demo` false; `delivery/jobs` writable; the Deploy endpoint reachable; at least
one of OpenAlex/Crossref answering. Informational (reported, not blocking):
each provider individually, and the pocket-tts weight cache.

Demo requests skip the production pre-flight on purpose — demo stays available
offline — and are labelled demo everywhere.

**2. After the job runs — the production record** (`provenance.json`, written
by `core/production_record.py`). It is derived from the job's own artifacts, so
it says what happened, not what was intended:

* `llm`: provider, primary, model, `allow_fallback`, whether a **real call
  occurred** (`real_calls_made`, `providers_used`);
* `research`: providers, `source_ids`, `live_performed`, search status;
* `fact_check`: `claims_assessed_count`, `real_evidence_assessed`;
* `audio`: actual backend, per-take path + **sha256** + size, whether the takes
  came from a fixture folder, missing takes named;
* `render`: `film.mp4` sha256, size, resolution, fps, duration, and whether the
  hash matches `production_report.json`;
* `qa`: technical status and the TerraMind V2.1 creative verdict with
  dimensions passed;
* `readiness_at_start`: the pre-flight snapshot taken before the job existed;
* `production_mode`, `is_real_production`, `not_real_production_because[]`.

`classify_record()` is the single rule: LIVE requires no demo agents, a real
Deploy call with fallback disabled, live retrieval that produced source IDs,
evidence actually assessed, pocket-tts narration with every take on disk, a
master whose hash matches its report, and both QA gates passed. Anything less
is DEMO **with the reasons listed**.

Jobs from before the record existed get one derived from their artifacts:

```bash
python scripts/write_provenance.py --check     # show what it would write
python scripts/write_provenance.py             # write for every job
python scripts/write_provenance.py --force     # rewrite
```

**3. At acceptance — the verifier** (`scripts/verify_production.py`). It
re-probes the master with `ffprobe`, re-hashes it, and **re-derives every
section of the record from the artifacts** to compare against what the record
claims. A hand-written `provenance.json` that says LIVE while
`02_research.json` says `NOT_RUN_DEMO` fails with the mismatch printed
(`derived: False, record: True`). It exits 0 only on a LIVE record.

---

## 8. Human gates — nothing publishes automatically

`auto_publish_allowed` is `false` in every API response, and there is no
publish route (`/publish`, `/upload`, `/api/publish`, `/api/youtube` all 404).
Delivery is a technical master plus a review payload.

Approving is a two-gate sequence in the website (or `POST
/api/episodes/<id>/approvals`):

1. `creative_review` — only when `creative_qa.status == PASSED`; a FAILED gate
   answers **409** with the failed dimensions.
2. `publication` — only after `creative_review` is APPROVED; out of order
   answers **409**.

Rejections require notes (**400** without them). Unknown gates answer **400**
with the allowed list. Approvals are append-only and mirrored into the
`approvals` table; the same label vocabulary appears in the API, the review
payload, the listing, the UI chip and `production_jobs.approval_status`.

---

## 9. What is NOT certified

Do not treat any of the following as live AI production:

* Episodes produced with `--demo` / `demo: true`. They use the built-in agent
  drafts, make **no** LLM call, perform **no** live retrieval, and their record
  says `DEMO` with those reasons.
* Episodes narrated from `delivery/fixture_takes` (`voice_backend: file`). That
  is pre-generated audio; the record names it as fixture audio.
* Any episode whose `verify_production.py` run exits non-zero.
* The four VERIFIED demo episodes in the delivery evidence set: they are
  render-chain proof (12/12 stages, 8/8 creative dimensions, real h264/aac
  720×1280 masters) and nothing more.

**Certification requires all of:** `scripts/live_acceptance.sh` exiting 0, a
`provenance.json` reading `production_mode: LIVE`, and
`scripts/verify_production.py <job>` exiting 0 on that same job. Until a real
Deploy call + live retrieval + real pocket-tts narration + real render has
passed the verifier, the deployment is *installed*, not *certified*.

The creative gate is never loosened to make an episode pass. If a dimension
fails, the fix is in the content (script vocabulary, motif routing, scene
order) — the `LIMITS` table in `production/water/creative_qa.py` stays as
shipped.

---

## 10. Rollback

Deployments are directory-versioned; nothing is overwritten in place.

```bash
# before deploying a new package
sudo cp -a /opt/terramind /opt/terramind.bak.$(date -u +%Y%m%dT%H%M%SZ)
python studio.py db backup --dest ~/terramind-ledger-$(date -u +%F).db
cp config/settings.json ~/settings-$(date -u +%F).json
```

Roll back:

```bash
kill "$(cat delivery/screening_room.pid)" 2>/dev/null || true
sudo rm -rf /opt/terramind && sudo cp -a /opt/terramind.bak.<timestamp> /opt/terramind
cd /opt/terramind && bash scripts/bootstrap_ubuntu.sh --check
python scripts/init_database.py --check-only
scripts/start_screening_room.sh
curl -s http://127.0.0.1:8080/api/providers
```

Data rules that make rollback safe:

* **Job artifacts are never deleted or rewritten by the website.** Rolling back
  the code does not lose episodes; `delivery/jobs` and the ledger are data, not
  code.
* **The ledger only moves forward.** Schema v3 is a superset of v1/v2 — if you
  must run older code against a v3 database, leave the extra tables and columns
  alone; do not downgrade the schema.
* **`config/settings.json` is the only mutable configuration.** Keep the
  pre-deploy copy; restore it and re-run `studio.py doctor`.
* **Never restore a `.env` from a backup you cannot account for.** Re-set
  `DEPLOY_API_KEY` explicitly and confirm with `studio.py doctor --production`.
* If the mirror ever disagrees after a rollback, repair it from the filesystem:
  `python scripts/sync_jobs_ledger.py --dry-run` then without `--dry-run`.

Rollback triggers: the readiness endpoint reports a blocker that was satisfied
before the deployment; `verify_production.py` fails on a job that passed
earlier; the website stops listing existing jobs; the ledger mirror reports
inconsistency that `--sync` cannot repair; or any approval response returns
`auto_publish_allowed: true` (that is a defect — stop and roll back).

---

## 11. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `409 PRODUCTION_DEPENDENCIES_UNAVAILABLE` | a blocking dependency is missing | read `missing[]` and `blockers[]` in the response; fix each |
| CLI exit `3`, `REFUSED_BEFORE_JOB_CREATION` | same, from the CLI | `python studio.py doctor --production` |
| `ffmpeg_binary` / `ffprobe_binary` blocker | not on the server's PATH | `sudo apt-get install -y ffmpeg`, or start via `scripts/start_screening_room.sh` (it exports `.venv/bin`) |
| `deploy_endpoint` blocker | no outbound HTTPS to `api-cdn.deploy.com` | firewall/proxy; confirm with `python scripts/deploy_smoke.py` |
| `research_evidence_possible` blocker | neither OpenAlex nor Crossref answered | `python scripts/live_research_probe.py`; one provider is enough |
| `pocket_tts` blocker | binary absent | `pip install pocket-tts --extra-index-url https://download.pytorch.org/whl/cpu` |
| takes stage fails on a first run | weights downloading from `huggingface.co` | allow that host, or copy `~/.cache/huggingface` from a connected machine |
| `provenance.json` missing on an old job | job predates the record | `python scripts/write_provenance.py` |
| verifier says `derived: False, record: True` | the record does not match the artifacts | trust the artifacts; re-run `scripts/write_provenance.py --force` |
| website shows no history | ledger missing/behind, or a different `delivery/jobs` | `python scripts/init_database.py --sync` |
| `409` on approve with `Creative QA status is FAILED` | the gate is doing its job | fix the content; never loosen `LIMITS` |

---

## 12. Command reference

```bash
# environment
bash scripts/bootstrap_ubuntu.sh [--with-tts] [--check] [--no-apt]
python studio.py doctor
python studio.py doctor --production          # exit 1 unless production is possible
python scripts/init_database.py [--sync|--check-only]

# readiness (no side effects)
curl -s http://127.0.0.1:8080/api/production-readiness
python -c 'from pathlib import Path; from core.production_readiness import check_readiness; \
from core.utils import load_settings; \
print(check_readiness(load_settings(Path("config/settings.json")), Path.cwd()).render_text())'

# live dependencies
python scripts/deploy_smoke.py                # real Deploy inference call
python scripts/live_research_probe.py         # real OpenAlex/Crossref retrieval
python scripts/live_research_probe.py --with-llm
studio.py tts --input narration.txt --output take.wav --language english

# production
scripts/live_acceptance.sh                    # the one-command proof
python studio.py produce --topic "..." --pillar science
python studio.py produce --topic "..." --pillar science --skip-network-probe

# website
scripts/start_screening_room.sh [--foreground]
curl -s http://127.0.0.1:8080/api/providers
curl -s http://127.0.0.1:8080/api/episodes

# verification
python scripts/verify_production.py delivery/jobs/<job_id>
python scripts/write_provenance.py [--check|--force]
python -m production.water.creative_qa delivery/jobs/<job_id>
python scripts/sync_jobs_ledger.py --check

# tests
python -m pytest tests/ -q                                   # fast
TERRAMIND_RENDER_TESTS=1 python -m pytest tests/ -q           # gated (render)
```
