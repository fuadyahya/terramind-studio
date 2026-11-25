# Real Production Runbook — one verified episode on WSL

Target machine: WSL Ubuntu 22.04 · Python 3.10.12 · Intel UHD 620 (CPU-only) ·
Deploy/DeepSeek smoke test already SUCCESS · pocket-tts installed · voice `alba` · English.

This runbook produces the acceptance episode:

> **Topic: `Why do octopuses have three hearts?`**

Rules honored here: normal production pipeline (no demo mode), real Pocket TTS
(no fixture takes), quality gates untouched, API key only in the shell
environment — never in source, config, logs, or evidence.

## 0. One-time checks

```bash
cd curiosity_lab_studio
source .venv/bin/activate
export DEPLOY_API_KEY="sk-..."                 # current shell only; never written to disk

python studio.py doctor                        # expect: ffmpeg, ffprobe, Deploy key [OK]; Ollama "not required"
python studio.py doctor --production           # exit 0 ONLY if a real (non-demo) episode can be produced now
python scripts/deploy_smoke.py                 # live API contract test; exit 0 = OK
python scripts/init_database.py --check-only   # ledger present and at schema v3
python scripts/sync_jobs_ledger.py --check     # filesystem and ledger agree
which pocket-tts                               # must print a path
grep -n "deepseek-v4.1-flash-1017" config/settings.json   # model ID current
```

`studio.py doctor --production` prints a **REAL PRODUCTION READINESS** block and
exits `1` while any requirement is missing. The requirements are the config
policy check, the Deploy API key, `pocket-tts`, and `ffmpeg`/`ffprobe` — in
other words exactly what a non-demo episode consumes. Demo runs
(`--demo`, or `--voice-backend file --takes-dir delivery/fixture_takes`) are
unaffected by it and never claim to be real.

`config/settings.json` (already correct in this tree):
`llm.primary = "deploy"`, `llm.fallback = "ollama"`, **`allow_fallback = false`**,
`llm.deploy.model = "deepseek-ai/deepseek-v4.1-flash-1017"`,
`audio.voice = "alba"`, `audio.language = "english"`, `audio.speech_rate = 0.925`,
duration gate `100–130 s ± 5 s tolerance → 95–135 s`.
Environment overrides (optional): `DEPLOY_MODEL`, `DEPLOY_BASE_URL`, `DEPLOY_LITE_MODEL`.
A local `config/settings.json.bak` on your machine is fine — settings carry no secrets.

### LLM policy: Deploy only, no silent fallback

`llm.allow_fallback` is **`false`** in production config, and that is a hard
rule: Deploy/DeepSeek is the only LLM provider for a real episode, so a Deploy
outage, `429` rate limit, auth failure or missing `DEPLOY_API_KEY` **fails the
job loudly** instead of quietly switching to a local Ollama model. A silent
switch would put off-contract, small-model content behind a `VERIFIED` label
and destroy the evidence chain this runbook exists to protect.

* `config/settings.json → llm._policy` documents the rule next to the flag.
* `studio.py doctor` has a blocking **LLM provider policy** check
  (`primary == "deploy"` **and** `allow_fallback == false`); flipping either
  makes `doctor` exit `1`.
* A live job's `status.json → mode.llm` reads
  `hybrid/deploy (no fallback — deploy only)`, so the policy is visible in the
  per-job evidence, and `scripts/verify_production.py` still rejects any demo
  brain by substring.
* Offline development stays possible **explicitly**: set `llm.provider` to
  `"ollama"` (mode label `ollama (local only)`), run `--demo`, or set
  `allow_fallback: true` temporarily — never for a real production run.
* Behaviour is pinned by `tests/test_production_llm_policy.py` (rate-limited,
  network-failure, missing-key and credential-redaction cases all raise
  `DeployError` with zero Ollama calls) and
  `tests/test_screening_room_pipeline.py::test_hybrid_client_deploy_primary_without_fallback`.

## 0b. The pre-flight that runs before any job exists

`core/production_readiness.py` is the single place that decides whether this
host may start a real production job. It is enforced by both entry points, so
an episode cannot be created and *then* discovered to be impossible:

| Entry point | Not ready |
| --- | --- |
| `python studio.py produce --topic …` | prints the report, exits **3**, `status: REFUSED_BEFORE_JOB_CREATION`, no job directory, no ledger row |
| `POST /api/episodes` | **409** `PRODUCTION_DEPENDENCIES_UNAVAILABLE`, `job_created: false`, with `blockers[]`, `missing[]`, `requirements[]`, `configuration{}` and `auto_publish_allowed: false` |
| `GET /api/production-readiness` | **200** when ready, **503** when not — the same report, no side effects |

Blocking in production mode: `llm.primary == "deploy"` with
`allow_fallback == false`; human review required and auto-publish disabled;
`DEPLOY_API_KEY` present; a model id resolvable; `ffmpeg`, `ffprobe` and
`pocket-tts` on PATH; narration backend `pocket_tts` with no `takes_dir`;
`demo` false; `delivery/jobs` writable; the Deploy endpoint reachable; at least
one of OpenAlex/Crossref answering. Informational, reported but not blocking:
each provider individually, and whether pocket-tts weights are cached (they
download from `huggingface.co` on first use).

```bash
curl -s localhost:8080/api/production-readiness | python3 -m json.tool
python studio.py produce --topic "Why do octopuses have three hearts?"   # exit 3 here
```

Demo requests bypass the production pre-flight on purpose — demo must keep
working offline — and are labelled demo in every artifact.

## 0c. The production record every job writes

`provenance.json` sits next to the master and is derived from the job's own
artifacts, so it records what happened rather than what was requested:

* **LLM** — provider, primary, configured model, `allow_fallback`, and whether a
  **real call occurred** (`real_calls_made`, `providers_used`, tokens, latency);
* **research** — which providers answered, the **source IDs** retrieved,
  `live_performed`, and the search status;
* **evidence** — `claims_assessed_count` and `real_evidence_assessed`;
* **narration** — the actual backend, and every take's path, **sha256** and size,
  with fixture folders named as fixture and missing takes listed;
* **master** — `film.mp4` sha256, size, resolution, fps, duration, and whether
  the hash matches `production_report.json`;
* **QA** — technical status and the TerraMind V2.1 creative verdict with
  dimensions passed;
* **`readiness_at_start`** — the pre-flight snapshot taken before the job began;
* **`production_mode`** — `LIVE` or `DEMO`, plus
  **`not_real_production_because[]`**, the reason list.

`core.production_record.classify_record()` is the only rule that decides
`LIVE`: no demo agents, a real Deploy call with fallback disabled, live
retrieval that produced source IDs, evidence actually assessed, pocket-tts
narration with every take on disk, a master whose hash matches its report, and
both QA gates passed. `scripts/verify_production.py` applies the same rule and
additionally **re-derives every section from the artifacts**, so a record that
claims LIVE while `02_research.json` says `NOT_RUN_DEMO` fails with the
mismatch printed.

Jobs created before the record existed get one derived from their artifacts:

```bash
python scripts/write_provenance.py --check      # show, do not write
python scripts/write_provenance.py              # write for every job
```

The full operator runbook — install, configuration schema, acceptance, rollback
— is `docs/DEPLOYMENT_WSL_UBUNTU_22_04.md`.

## 1. Produce the episode

CLI (recommended for a logged, reproducible run):

```bash
python studio.py produce --topic "Why do octopuses have three hearts?" --pillar science
```

`--pillar` accepts the five configured content pillars (`science`, `history`,
`technology`, `psychology`, `phenomena`); omit it and the topic is classified by
its own subject matter (`core/director.py:_infer_pillar`). The pillar decides the
plate identity the creative gate checks (`SCIENCE STUDIES` / `OCEANOGRAPHY` for
this topic) and the retrieval vocabulary the researcher uses.

No `--demo`, no `--voice-backend file`: defaults are the real pipeline —
HybridLLMClient (Deploy primary → Ollama fallback for retryable failures) and
the `pocket_tts` backend (pocket-tts CLI → EBU R128 −16 LUFS / −1.5 dBTP →
per-take QC → measured duration gate → Water renderer → FFmpeg → FFprobe QA).

Website equivalent:

```bash
python -m production.water.site                # http://localhost:8080
# leave "Offline demo agents" UNCHECKED, Voice = "Pocket TTS (automatic)"
# Pillar: keep "auto-classify from topic", or pick one of the five explicitly —
#         the hint line under the topic field shows where the topic routes and
#         which plate identity (series label + footer domain) it implies.
```

Stage output you should see (CLI): `[PASSED] manager … scout … research …
fact_check … script … storyboard … voice_plan … takes … episode … render … qa …
qa_creative`, ending with `"status": "VERIFIED"`,
`technical_qa_status: "PASSED"`, `creative_qa_status: "PASSED"` (8/8),
`delivery_status: "VERIFIED_TECHNICAL_AND_CREATIVE"` and
`approval_status: "PENDING_HUMAN_REVIEW"` — then review and approve per §6.

## 2. Verify (single command, independent FFprobe)

```bash
python scripts/verify_production.py            # newest job; or pass delivery/jobs/<job_id>
```

Exit 0 + `ALL CHECKS PASSED — real production verified` requires **all** of:
job VERIFIED · `mode.llm` is NOT the demo brain · `mode.tts == "pocket_tts"` ·
independent FFprobe h264 + aac · 720×1280 · `24/1` · duration inside 95–135 s ·
audio/video sync ≤ 0.05 s · report duration + film SHA-256 match the actual
file · audio audit has mean_volume and zero silence segments · fact-check
verdict human-gated (`PASS_WITH_SOURCES` or `NEEDS_HUMAN_SOURCE_REVIEW`) ·
0 blocked/failed handoff validations · `takes/ATTRIBUTION.txt` (Alba CC BY 4.0).

The tool deliberately **rejects** demo-brain and fixture-audio jobs even when
their technical contract is perfect.

Technical verification is only half of the delivery contract. Since V2.1 the
pipeline also runs the **creative gate** (`stage qa_creative`) and writes its
report next to the master:

```bash
python -m production.water.creative_qa delivery/jobs/<job_id>   # exit 0 = PASSED 8/8
```

Full specification, thresholds, calibration and the approval rules:
`docs/TERRAMIND_V2.1_CREATIVE_GATE.md`. A job that fails the creative gate ends
`FAILED` with `error.type = CREATIVE_QA_FAILED` and per-dimension issues — the
master is not a delivery, and it cannot be approved (§6).

## 3. Evidence to keep

```
delivery/jobs/<job_id>/film.mp4                 # the episode
delivery/jobs/<job_id>/production_report.json   # contract + sha256 + scene timing + motifs
delivery/jobs/<job_id>/qa.json                  # FFprobe/audio-audit detail
delivery/jobs/<job_id>/creative_qa.json         # TerraMind V2.1: 8 dimensions + measurements
delivery/jobs/<job_id>/approvals.json           # append-only human decisions (after review)
delivery/jobs/<job_id>/status.json              # per-stage timings + honest mode labels
delivery/jobs/<job_id>/takes/                   # normalized 24 kHz takes + ATTRIBUTION.txt
logs/screening_<job_id>.log                     # full job log (credentials are redacted)
```
Preview: the website lists the job under *Finished episodes* (seekable video + QA
card). Selecting it fills the **Review & approval** panel: provenance and its
limitations, both QA verdicts, all eight creative dimensions with their measured
evidence, scene/narration table, playable voice takes, and the approval form.
The same state is mirrored into `database/terramind.db` (`production_jobs`
creative columns + `approvals` rows), but the job directory stays authoritative —
the website is correct after a restart even if the database is unavailable.

## 4. Troubleshooting (fail-closed by design)

| Symptom | Meaning | Action |
|---|---|---|
| `DurationGate` at `takes` | Live narration totals outside 95–135 s after `speech_rate` | Re-run (a new LLM draft differs); or tune `target_words_min/max`, `audio.speech_rate` |
| `DeployError … authentication` | Bad/expired `DEPLOY_API_KEY` | Fix the env var; non-retryable, so no silent fallback |
| Deploy rate-limit/5xx | Retryable `DeployError` | Auto-retried with backoff, then the job **FAILS** — `allow_fallback: false`, so Ollama is never used silently. Wait out the limit and re-run |
| `DeployError … configuration` "DEPLOY_API_KEY is not set" | A real run started without the credential | Export the key (`studio.py doctor --production` says so) and re-run. Offline work uses `--demo` or `provider: "ollama"` explicitly |
| `doctor` exits 1 on **LLM provider policy** | `llm.primary` is not `deploy`, or `allow_fallback` was flipped back to `true` | Restore `primary: "deploy"` + `allow_fallback: false`. Re-enabling the fallback is only for local development, never for a real episode |
| `HandoffBlocked` | Validator rejected an agent handoff | One automatic revision, then the job fails; read `error.issues` in `status.json` |
| `VoiceGenerationError` | pocket-tts CLI failed | Message includes the CLI's stderr; check model cache/first-run download |
| `VoiceQualityError` | Take failed QC (duration/24 kHz/mono/loudness/silence) | Issues listed per take in `status.json` |
| Fact-check verdict other than the two allowed | Gate 1 fail-closed | Job stops at `fact_check` — intended behavior |
| Research `BLOCKED`: "zero relevant sources" | Retrieval returned only off-topic candidates (generic keyword overlap, e.g. "silent"/"space") | Intended fail-closed. Run the live probe (§5) to see which queries were issued and why each candidate was rejected |
| `scholarly_search_status: NO_RELEVANT_SOURCES` | Every candidate failed the semantic relevance gate | Narrow/rephrase the topic, or extend `Researcher.CONCEPT_LEXICON` for that domain; never bypass the gate |
| `scholarly_search_status: FAILED` | OpenAlex **and** Crossref both unreachable/rate-limited | Check outbound network and `Retry-After`; rerun later. No sources are invented |
| `ScriptSchemaError: Insufficient verified evidence` at `script` | Research left every claim `UNRESOLVED` | Read `handoff_validation.json` → `reports[research].source_verification`; the research stage is the thing to fix, not the script |
| `CREATIVE_QA_FAILED` at `qa_creative` | One or more of the eight V2.1 dimensions measured below standard | Read `creative_qa.json` → `dimensions[*].evidence` (every FAIL reason carries its measured value and limit). Fix the *content*, never the threshold: templated `visual_description`/`camera`/`motion` drafts are the usual cause (`continuity` subject ratio < 0.6, `art_direction` abstract fallback > 0.34) |
| Approval returns **409** | The gate is not satisfied: creative QA is not `PASSED`, or `publication` was requested before `creative_review` | The response lists the blockers. Re-validate after fixing the episode; a `REJECTED` decision with notes is always allowed |
| Approval returns **400** | Unknown gate, decision not `APPROVED`/`REJECTED`, empty reviewer, or a rejection without notes | Gates are exactly `creative_review` and `publication`; every decision needs a reviewer name, and a rejection needs actionable notes |
| `creative_qa.json` missing on an older job | Produced before the gate existed | `python -m production.water.creative_qa delivery/jobs/<job_id> --out delivery/jobs/<job_id>/creative_qa.json` (read-only on the master) — the screening room then shows the real verdict instead of `NOT_RUN` |

Performance note (Intel UHD 620, CPU-only): pocket-tts ≈ 10–45 s per scene
(first run downloads the model), loudnorm two-pass ≈ 1–2 s per take, libx264
`veryfast` encode of a ~100 s episode ≈ 15–40 s. Whole job typically < 10 min.

## 5. Research retrieval verification (live, no fixtures)

The research stage retrieves from OpenAlex + Crossref, filters candidates with a
topic-aware semantic relevance gate, then maps claims to sources.
`scripts/live_research_probe.py` verifies that against the REAL providers and
stops at the gates — it never writes a script, renders an episode, or publishes.

```bash
source .venv/bin/activate

# Stages 1+2 — reachability + live retrieval/relevance gate (no LLM key needed)
python scripts/live_research_probe.py --topic "Why Is Space Silent?"

# Stages 1-4 — full non-demo Researcher + FactChecker + handoff validation
export DEPLOY_API_KEY='your-key'          # never commit this
python scripts/live_research_probe.py --topic "Why Is Space Silent?" --with-llm \
    --out outputs/live_research_probe.json
```

Exit codes: `0` relevant live sources retrieved and the research handoff is not
BLOCKED · `1` reachable but zero relevant sources / retrieval FAILED / handoff
BLOCKED · `2` providers unreachable, so no live verification was possible ·
`3` `--with-llm` requested without a configured provider.

## 6. Review and approval (human, two gates)

Nothing publishes automatically. After both QA gates pass, the job sits at
`approval_status: PENDING_HUMAN_REVIEW` with `auto_publish_allowed: false`.

1. **Review** — open the screening room (`python -m production.water.site`),
   select the job, and read the Review & approval panel: provenance limitations
   first (demo agents? fixture takes? research `NOT_RUN_DEMO`?), then technical
   QA, then all eight creative dimensions with their measurements, then the
   fact-check verdict and the research sources. Or fetch the same payload:

   ```bash
   curl -s localhost:8080/api/episodes/<job_id>/review | python -m json.tool
   curl -s localhost:8080/api/episodes/<job_id>/creative-qa | python -m json.tool
   ```

2. **Decide the creative gate** (`creative_review`). `APPROVED` is only
   accepted when `creative_qa.json` says `PASSED` (8/8); `REJECTED` requires
   notes so the next production run is actionable.

   ```bash
   curl -s -X POST localhost:8080/api/episodes/<job_id>/approvals \
     -H 'Content-Type: application/json' \
     -d '{"gate":"creative_review","decision":"APPROVED","reviewer":"Your Name",
          "notes":"All eight V2.1 dimensions verified against the master."}'
   ```

3. **Decide the publication gate** (`publication`) — requires a `VERIFIED` job,
   creative QA `PASSED`, and an approved `creative_review`. This records the
   decision only; there is no upload or publish endpoint in this tool.

4. **Keep the ledger** — `approvals.json` in the job directory (append-only,
   with the master `film_sha256` per decision) and the `approvals` table in
   `database/terramind.db`. Verify at any time:

   ```bash
   curl -s localhost:8080/api/episodes/<job_id>/approvals | python -m json.tool
   sqlite3 database/terramind.db \
     "SELECT gate,decision,reviewer,creative_qa_status,created_at FROM approvals;"
   ```

A refusal is evidence the gate works: approving a job whose creative QA is
`FAILED` or `NOT_RUN` returns **409** with the blockers and writes nothing.

What a healthy run looks like:

* `queries_used` starts with the raw question and continues with domain-concept
  queries (`Space Silent vacuum`, `Space Silent plasma`, …), bounded by
  `MAX_SEARCH_ROUNDS x MAX_QUERIES_PER_ROUND`.
* `relevant_sources` are space-acoustics/plasma papers, each with non-empty
  `domain_concept_hits` and `retrieved_for_queries` provenance.
* `rejected_candidates` name the off-topic matches with `rejection_stage`
  (`lexical` = no signal at all, `semantic` = keyword overlap but no domain
  concept) plus the rule that rejected them.
* `source_verification_summary.evidence_verification` stays `NOT_ESTABLISHED`
  and `source_status` stays `candidate_not_checked`: DOI metadata, landing-page
  reachability, and identity checks are never evidence verification.
* Fact-check `claim_accounting` reports research / eligible / assessed /
  verified / rejected / unresolved counts; zero assessed claims can never PASS.

Fixtures vs live: `tests/test_research_retrieval_quality.py` reconstructs the
failed production job deterministically (synthetic `10.9999/...` DOIs) and
`tests/test_live_research_probe.py` exercises the probe's plumbing offline.
Neither is live-source verification — only this script, on a host with outbound
access to `api.openalex.org` / `api.crossref.org`, is.

Note: `config/settings.json` ships `llm.allow_fallback: false` (see §0). The
probe still prints a warning if it ever sees the flag set to `true`, because a
Deploy failure must never silently switch models — that is why the shipped
value is `false` and why `studio.py doctor` treats the policy as blocking.
