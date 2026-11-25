# Delivery note — Screening Room v1.2.0 (production-readiness release)

Date: 2026-11-21 · Branch: `arena/024486bc-curiosity-lab-studio` ·
Base: `e00a367` (working tree intentionally uncommitted)

Operator documentation: **`docs/DEPLOYMENT_WSL_UBUNTU_22_04.md`**
Production procedure: **`docs/REAL_PRODUCTION_RUNBOOK.md`** §0a–§0c
Creative gate: **`docs/TERRAMIND_V2.1_CREATIVE_GATE.md`**

---

## 1. What this release adds

Nothing here redesign the studio and nothing replaces the Screening Room. The
website is still the production interface, with the same job history, the same
two human gates, the same artifact management and the same eight TerraMind
V2.1 creative dimensions. Three capabilities were added around it:

| # | Capability | Where |
| --- | --- | --- |
| 1 | **Pre-flight readiness** — a production run is refused *before* any job exists | `core/production_readiness.py`, enforced by `studio.py produce` (exit 3) and `POST /api/episodes` (409), surfaced at `GET /api/production-readiness` |
| 2 | **Production record** — every job writes what it actually consumed, and one rule decides `LIVE` vs `DEMO` | `core/production_record.py` → `provenance.json`, written by the pipeline, derived for older jobs by `scripts/write_provenance.py`, shown in the review screen and the history cards |
| 3 | **Acceptance + deployment tooling** — one command proves real production; one command installs; the package is reproducible and hashed | `scripts/live_acceptance.sh`, `scripts/bootstrap_ubuntu.sh`, `scripts/start_screening_room.sh`, `scripts/init_database.py`, `scripts/build_deployment_package.py` |

Two defects found while wiring these in, both fixed:

* `production/water/site.py` hardcoded `app.run(host='0.0.0.0', port=8080)` and
  **silently ignored** `--host/--port`. A startup script whose arguments do
  nothing cannot be trusted, so the entry point now parses them (CLI flag →
  `HOST`/`PORT` env → the historical defaults) and prints the bind line.
* A psychology topic without the word "mind" ("Why Do We Yawn?") classified
  every scene as `abstract`, so it failed the creative gate 6/8
  (`informational_motion`, `art_direction`). The `mind` motif family in
  `render.py` now covers expressive and social behaviour vocabulary — 26 more
  keywords — with regression tests proving it does not steal `encryption`,
  `crystal` or `press` from their own families. **The `LIMITS` table was not
  touched**: the fix is in the content vocabulary, as the gate requires.

## 2. Test status

```bash
PATH="$PWD/.venv/bin:$PATH" TERRAMIND_RENDER_TESTS=1 .venv/bin/python -m pytest tests/ -q
```

| Suite | Result |
| --- | --- |
| Gated (`TERRAMIND_RENDER_TESTS=1`, media tests included) | **1063 passed**, 29 subtests, 75.18 s |
| Fast (no media) | **1055 passed**, 8 skipped, 29 subtests, 13.66 s |
| Clean install of the shipped package (fresh venv from PyPI, extracted archive, ffmpeg/ffprobe on PATH) | **1055 passed**, 8 skipped, 29 subtests, **0 failed** |

Before this release the gated suite was 995; the 68 added tests are the
readiness pre-flight (26), the production record (31), the extended verifier
(+9) and the behaviour-vocabulary regressions (+2), less re-ordering.

New suites: `test_production_readiness.py` (26), `test_production_record.py`
(31), `test_verify_production.py` (15, was 6).

## 3. What is certified, and what is not

**Certified by measurement in this workspace**

* The full creative and technical chain renders real 720×1280 h264/aac masters
  that pass TerraMind V2.1 8/8 — four VERIFIED episodes, kept as render
  evidence.
* The gate discriminates: four further episodes are kept at 6/8 FAILED with
  their measurements, and one of them answers **409** when an approval is
  attempted.
* Production cannot be started by mistake: with the dependencies this sandbox
  lacks, `POST /api/episodes` answers **409 `PRODUCTION_DEPENDENCIES_UNAVAILABLE`**
  with `job_created: false`, and `studio.py produce` exits **3**
  `REFUSED_BEFORE_JOB_CREATION`. The job folder count did not change (8 before,
  8 after).
* The verifier refuses to certify a demo episode: `scripts/verify_production.py`
  exits **1** and names each unmet requirement.
* The shipped package installs from PyPI in a clean virtualenv, passes its own
  test suite, and its manifest verifies file by file.

**Not certified — stated plainly**

No episode has been produced with real Deploy inference, live OpenAlex/Crossref
retrieval and real pocket-tts narration, because this workspace cannot reach
those dependencies:

| Dependency | State here | Verbatim evidence |
| --- | --- | --- |
| Deploy LLM | no credential, host unreachable | `DEPLOY_API_KEY not set — production FAILS (no Ollama fallback)`; `https://api-cdn.deploy.com/api/v1 — unreachable (URLError: <urlopen error TLS/SSL connection has been closed (EOF) (_ssl.c:992)>)` |
| OpenAlex | unreachable | `https://api.openalex.org/works?per-page=1 — unreachable (URLError: <urlopen error TLS/SSL connection has been closed (EOF) (_ssl.c:992)>)` |
| Crossref | unreachable | `https://api.crossref.org/works?rows=1 — unreachable (… TLS/SSL connection has been closed (EOF) …)` |
| pocket-tts | not installed | `pocket-tts CLI: not installed`; model weights would come from `huggingface.co`, also unreachable |
| `scripts/live_research_probe.py` | refuses | exit **2**, `OUTCOME: PROVIDERS_UNREACHABLE` |

So the four VERIFIED episodes are **demo + fixture-audio render evidence**.
Their `provenance.json` says `production_mode: DEMO` and lists why, and the
website shows that chip. They must never be counted as live AI production.

`scripts/live_acceptance.sh` on a WSL host with a real key and outbound access
is what turns "installed" into "certified". It has not been run to completion
anywhere, because no such host exists in this workspace.

Also worth restating: **TM-0012, port 8772, "Control Room", "Visual Engine" and
"HyperFrames" do not exist in this repository.** Grep proves it; nothing was
built against them.

## 4. The deployment package

```
dist/TerraMind-ScreeningRoom-v1.2.0.zip
```

* 161 archive entries: 159 source files plus `PACKAGE_INFO.json` and
  `MANIFEST.sha256`. The authoritative SHA-256 travels beside the archive in
  `TerraMind-ScreeningRoom-v1.2.0.zip.sha256` — it cannot be stored inside the
  archive it hashes.
* Deterministic: sorted entries, fixed 1980-01-01 timestamps, permissions
  preserved. Rebuilding from the same tree reproduces the same bytes, so the
  SHA-256 is a real identity for the delivery.
* `MANIFEST.sha256` (inside) hashes every file with package-relative paths:
  `sha256sum -c MANIFEST.sha256` from inside the extracted directory.
* `PACKAGE_INFO.json` (inside) records the version, file count, exclusion
  policy, entry points, the external dependencies and their install commands,
  and the git head the tree was built from.
* Excluded by rule and asserted by an audit pass: `.env` and anything matching
  a credential pattern, virtualenvs, `__pycache__`, model weights
  (`*.pt/*.bin/*.safetensors/*.onnx/*.gguf`), generated audio and video,
  `delivery/` (jobs, fixture takes, logs, pid), the SQLite ledger, and
  `google_drive/`. The builder **refuses to produce an archive** if the audit
  finds a credential.
* Kept on purpose: `production/water/{atlas.png,cycle.svg,take1-5.mp3}` — the
  vendored Water v1.0.0 assets `render.py` pastes for the fixture episode,
  whose hashes `tests/test_water_fixture_preserved.py` pins. Dropping them
  would ship a tree that cannot render and whose own tests fail.

## 5. Install and accept on WSL Ubuntu 22.04

```bash
sha256sum -c TerraMind-ScreeningRoom-v1.2.0.zip.sha256
unzip -q TerraMind-ScreeningRoom-v1.2.0.zip && cd TerraMind-ScreeningRoom-v1.2.0
bash scripts/bootstrap_ubuntu.sh --with-tts        # apt + venv + deps + ledger
cp .env.example .env && set -a && . ./.env && set +a   # DEPLOY_API_KEY
scripts/live_acceptance.sh                         # 15 steps, real dependencies
scripts/start_screening_room.sh                    # website on :8080
```

Rollback, troubleshooting and the full command reference are §10–§12 of
`docs/DEPLOYMENT_WSL_UBUNTU_22_04.md`.

## 6. Guarantees that did not change

* `llm.allow_fallback` stays **false**. Deploy is the only LLM provider in
  production; a Deploy failure fails the job instead of switching models.
* No automatic publishing. `auto_publish_allowed: false` in every response, no
  publish route exists, and both gates stay human.
* Creative thresholds were not loosened anywhere in this release.
* No demo episodes were created in this phase, and none of the existing
  evidence jobs was deleted, renamed or rewritten — the only change to them is
  the addition of a derived `provenance.json`.
* Nothing was committed, pushed, merged, reset or stashed.
