# TerraMind Screening Room v1.1.1 — Delivery Report

**Date:** 2026-11-20 · **Branch:** `arena/024486bc-curiosity-lab-studio` · **Base:** `e92a69c`
**Git state packaged:** HEAD `e00a367` **plus the uncommitted working-tree changes listed in §2** (no commit/push was performed for this release, by instruction).
**Upstream baseline:** TerraMind Water v1.0.0 (SHA-256 `2878bd05cba70f7c74a3bb6df92cb23e77ed27ae7fcdfac7f32f1fea74494dbb` — verified).
**Supersedes:** `TerraMind-ScreeningRoom-v1.1.0.zip` (Drive). v1.1.0 report kept at `docs/DELIVERY_SCREENING_ROOM_v1.1.0.md`.

> **STATUS OF REAL PRODUCTION:** No live-LLM / real-Pocket-TTS episode has been produced or claimed. The Arena sandbox has no `DEPLOY_API_KEY`, no network route to `api-cdn.deploy.com`, and no pocket-tts runtime. The next stage is the live WSL test using `docs/REAL_PRODUCTION_RUNBOOK.md` (topic: *Why do octopuses have three hearts?*). Everything in this package is prepared and verified for that run.

## 1. What v1.1.1 is

v1.1.0 delivered the working topic→film screening room (P0 Deploy/DeepSeek provider, P1 agent-chain pipeline, P2 dynamic renderer input, P3 website + CLI). v1.1.1 is the **real-production verification release**: configuration audit, model-ID sync, executable production-wiring tests, an acceptance verifier that rejects demo/fixture jobs, and the WSL runbook.

## 2. Delta v1.1.0 → v1.1.1 (12 files)

**Model ID sync → `deepseek-ai/deepseek-v4.1-flash-1017`** (matches the user's successful WSL smoke test; env `DEPLOY_MODEL` still overrides):
`core/llm.py` (DEFAULT_MODEL + docstring) · `config/settings.json` (`llm.deploy.model`) · `core/doctor.py` · `production/water/site.py` (providers display default) · `scripts/deploy_smoke.py` (comment) · `.env.example` · `tests/test_deploy_provider.py` · `tests/test_site_api.py`

**New:**
- `scripts/verify_production.py` — one-command acceptance verifier: independent FFprobe of `film.mp4` (h264+aac, 720×1280, 24/1, duration inside 95–135 s, A/V sync ≤0.05 s), report integrity (duration + film SHA-256 match), audio audit (mean_volume, zero silence), human-gated fact-check verdicts, zero blocked/failed handoffs, Alba attribution — **and it fails any job whose `status.json` mode labels show the demo brain or fixture (`file`) takes.** Exit 0 only on ALL CHECKS PASSED.
- `tests/test_verify_production.py` — 6 tests (real-mode pass; demo-brain reject; fixture-audio reject; out-of-window reject; SHA mismatch reject; blocked handoff reject).
- Production-wiring tests in `tests/test_screening_room_pipeline.py` (+5): settings/pipeline production defaults (demo off, `pocket_tts`, 95–135 window, alba/english); `HybridLLMClient` deploy-primary (`-1017`) with Ollama fallback and credential redaction; live pipeline branch builds Hybrid (never bare Ollama) and passes it to agents; failing TTS CLI → `VoiceGenerationError` fail-closed; **pocket-tts backend end-to-end** — recorded CLI stub invoked exactly as the real CLI would be (`generate --text … --language english --device cpu --temperature 0.7 --output-path …`, `--voice` omitted = built-in Alba), then the **real** FFmpeg chain: two-pass EBU R128 + `atempo 0.925`, 24 kHz mono QC, measured duration gate, episode assembly, VERIFIED (encoder stubbed; the real encoder path is covered separately).
- `docs/REAL_PRODUCTION_RUNBOOK.md` — exact WSL commands: preflight (`doctor`, `deploy_smoke.py`, `which pocket-tts`), the octopus production command, verification command, evidence locations, fail-closed troubleshooting table, Intel UHD 620 performance notes.
- `docs/DELIVERY_SCREENING_ROOM_v1.1.1.md` — this report.

**Unchanged (audit confirmed correct, zero edits):** `studio.py` (`produce` defaults: no demo, `pocket_tts`), `production/water/pipeline.py` (LLM selection identical to `core/director.py`; per-scene TTS → normalize → QC → gate), `production/water/site.py` endpoints (API defaults `demo=False`, `voice_backend="pocket_tts"`; providers route exposes presence flags only), `index.html` (demo unchecked, Pocket TTS preselected), `integrations/audio_engine.py` (Alba = omit `--voice`; `-ar 24000 -ac 1` + post-format validation; strict QC incl. silence detection), `core/llm.py` fallback/redaction semantics.

## 3. Test evidence (all runnable from this package)

```bash
pytest -q                                    # 780 passed, 3 skipped  (fast; encoders stubbed)
TERRAMIND_RENDER_TESTS=1 pytest -q \
  tests/test_water_renderer_dynamic.py tests/test_screening_room_pipeline.py \
  tests/test_water_fixture_preserved.py tests/test_episode_contract.py
                                             # 49 passed — real FFmpeg/FFprobe media suite
pytest tests/test_deploy_provider.py -q      # 32 passed — Deploy contract (mocked HTTP)
pytest tests/test_verify_production.py -q    # 6 passed
```
Captured outputs: `EVIDENCE/regression.txt`, `EVIDENCE/sandbox_verification.txt` (includes the verifier **rejecting** the two v1.1.0 sandbox sample jobs — exit 1, "NOT a verified real production").

## 4. Sample jobs in `EVIDENCE/sample_jobs/` — LABELLED, NOT REAL PRODUCTION

`night-sky/` and `sea-turtles/` are the v1.1.0 sandbox renders (offline demo brain + sine-wave fixture takes). They demonstrate the renderer/encoder/QA contract (102.25 s, 720×1280, 24/1, h264+aac, sync Δ0.000 s) and are rejected by `scripts/verify_production.py` exactly as required. Real-production evidence must come from the WSL run (§6).

## 5. Packaging integrity

- Tree = `git ls-files` (working-tree content) + the 3 new untracked deliverable files.
- Excluded: `.git/`, `.venv/`, `google_drive/`, `delivery/` (runtime jobs, fixture takes, prior ZIPs, Water master), `outputs/`, `logs/`, caches, `.env` (none exists), databases (none exist), `config/settings.json.bak` (user-local, not in this tree).
- No credentials anywhere: keys are env-only by design; `.env.example` holds placeholders; `/api/providers` exposes booleans/non-secret strings; the verifier and evidence never print secrets.
- `PATCH.diff` is `git diff --binary e92a69c` (base → this working tree) **plus** new-file diffs for the 3 untracked files: applying it to a pristine `e92a69c` checkout reproduces this tree byte-for-byte (verified during packaging — see `EVIDENCE/packaging_log.txt`).

## 6. The real production run (next stage, user's WSL)

```bash
source .venv/bin/activate
export DEPLOY_API_KEY="sk-..."                                   # shell only — never committed
python studio.py doctor && python scripts/deploy_smoke.py        # preflight
python studio.py produce --topic "Why do octopuses have three hearts?" --pillar science
python scripts/verify_production.py                              # must print ALL CHECKS PASSED (exit 0)
```
Full details, troubleshooting and evidence locations: `docs/REAL_PRODUCTION_RUNBOOK.md`.

## 6b. Delta v1.1.1 → this branch (TerraMind V2.1 creative quality)

Not part of the v1.1.1 ZIP; developed on `arena/024486bc-curiosity-lab-studio`.
Specification and evidence: `docs/TERRAMIND_V2.1_CREATIVE_GATE.md`.

1. **`production/water/creative_qa.py`** — new deterministic, read-only
   validator for eight mandatory creative dimensions (hook, continuity, camera,
   depth, kinetic typography, narration synchronization, informational motion,
   art direction), measured from job artifacts plus decoded frames of the real
   master. `llm_used: false`, fails closed, exit 0/1.
2. **`production/water/pipeline.py`** — new stage `qa_creative` after technical
   QA; `CREATIVE_QA_FAILED` blocks delivery, `delivery_status` becomes
   `VERIFIED_TECHNICAL_AND_CREATIVE` only when both gates pass, and every report
   now carries `approval_required` / `approval_status` / `auto_publish_allowed`.
3. **`production/water/site.py` + `index.html`** — pillar selection with live
   topic classification (`/api/pillars`, `/api/classify`), a `/review` payload
   and Review & approval panel (provenance limitations, both QA verdicts, all
   eight dimensions with measurements, scene table, playable takes), creative-QA
   and approval routes, a `download` endpoint, and a creative-QA tab.
4. **Approval ledger** — `creative_review` → `publication`, append-only in
   `<job>/approvals.json` (with the master sha256 per decision) and mirrored to
   the new SQLite `approvals` table (schema v3, plus creative columns on
   `production_jobs`). Approving a job whose creative QA is not `PASSED` returns
   409 with the blockers; there is still no publish/upload endpoint.
5. **Renderer + director content** — `mind`/`machine` motif families (10 total),
   narrative-aware public `motion_for()` with opening `orbit` and closing `rise`,
   topic-derived plate identity (`episode.resolve_identity`), topic-aware
   `_infer_pillar`, and a creative-director prompt/demo path that emits
   subject-specific visuals instead of one template for every scene.
6. **Research routing per pillar** — `Researcher.CONCEPT_LEXICON` 27 → 98
   triggers so psychology/history/technology/phenomena topics retrieve with real
   domain vocabulary instead of falling back to generic lexical overlap.
7. **Tests** — `test_creative_qa.py`, `test_screening_room_review.py`,
   `test_screening_room_ui.py` (runs the real page JavaScript in Node against
   real API payloads), `test_research_domain_routing.py`, extended
   `test_screening_room_pipeline.py` / `test_database.py` /
   `test_water_renderer_dynamic.py`. Gated suite: 965 passed.

Verified on this branch: a new psychology episode (`Why Do We Dream?`) passes
**8/8** and was approved through both gates; the two demo episodes delivered in
v1.1.1 measure **6/8 FAILED** (`continuity`, `art_direction`) and cannot be
approved — the ledger refuses with 409.

## 6c. Delta on this branch — production LLM policy and motif vocabulary

1. **`config/settings.json` → `llm.allow_fallback: false`** (was `true`).
   Production rule: Deploy/DeepSeek is the **only** LLM provider, so a Deploy
   outage, `429`, auth failure or missing `DEPLOY_API_KEY` **fails the job
   loudly** instead of silently switching to a local Ollama model and putting
   off-contract content behind a `VERIFIED` label. A `llm._policy` string
   documents the rule next to the flag. Offline development stays explicit:
   `provider: "ollama"`, `--demo`, or a temporary local flip — never for a real
   episode. `docs/REAL_PRODUCTION_RUNBOOK.md` §0 now carries an "LLM policy"
   subsection plus three new troubleshooting rows.
2. **`core/doctor.py`** — new blocking **LLM provider policy** check
   (`primary == "deploy"` and `allow_fallback == false`), fallback-aware
   credential/Ollama wording, exit code derived from the blocking check set,
   a printed **REAL PRODUCTION READINESS** block, and a new
   `studio.py doctor --production` flag that exits `1` while the Deploy key,
   `pocket-tts` or `ffmpeg`/`ffprobe` are missing. In this sandbox it reports
   exactly the two absent dependencies (no `DEPLOY_API_KEY`, no `pocket-tts`)
   rather than pretending the machine is ready.
3. **`production/water/pipeline.py`** — a live job's `status.json → mode.llm`
   now reads `hybrid/deploy (no fallback — deploy only)`, so the policy is
   visible in per-job evidence. Demo and Ollama labels are unchanged, and
   `scripts/verify_production.py` still rejects any demo brain by substring.
4. **`production/water/render.py` → `MOTIF_KEYWORDS`** — content families
   extended for phenomena/atmospheric-optics/bioluminescence/thermal topics
   (`sky` += aurora, borealis, ionosphere, solar wind, airglow, twilight, …;
   `air` += lightning, thunderstorm, rainbow, refraction, mirage, haze, …;
   `life` += glow, firefly, bioluminescence, plankton, coral, fungus, turtle,
   migration, …; `heat` += overheat, cooling, friction, combustion, wildfire,
   …; `brain` removed from `life` so psychology topics resolve to `mind`).
   This was a **vocabulary gap in the renderer, not a validator bug**: demo
   aurora scenes drew the `abstract` fallback panel in 5 of 6 scenes
   (abstract share 0.83, explanatory-motion ratio 0.50) and the creative gate
   correctly failed them 6/8. **No `LIMITS` threshold was loosened** — the
   episodes were fixed at source and now pass 8/8.
5. **Tests** — new `tests/test_production_llm_policy.py` (14: shipped config,
   no-silent-fallback on rate-limit/network/missing-key, credential redaction,
   fallback-when-explicitly-enabled, doctor policy + `--production` readiness,
   honest mode labels); `test_screening_room_pipeline.py` re-pinned to
   `allow_fallback: false` with an explicit "Ollama is never called" assertion;
   `test_water_renderer_dynamic.py` +2 regression tests (phenomena topics get a
   content family, and one representative topic per configured pillar never
   collapses onto `abstract`). Gated suite: **973 passed, 8 skipped**.
6. **CLI acceptance, 7/7 VERIFIED** (pillar auto-classified, 12/12 stages,
   creative **8/8**, `delivery_status VERIFIED_TECHNICAL_AND_CREATIVE`) across
   five pillars: aurora (`phenomena`, motifs sky×6), dream (`psychology`,
   mind×5+air), smartphones overheat (`technology`, heat×6), silk road
   (`history`, human×6), sea turtles (`science`, water×6), fireflies
   (`phenomena`, life×6), lightning (`phenomena`, sky×5+air). These are
   `--demo` + fixture-audio runs — honest provenance, **not** live Deploy/TTS
   episodes; evidence in `docs/TERRAMIND_V2.1_CREATIVE_GATE.md` §11.

## 7. Limitations carried forward

1. Real expressive English narration requires pocket-tts on the target machine (installed on the user's WSL; absent in the sandbox).
2. No live Deploy API call from the sandbox — provider correctness = 32 mocked contract tests + the user's own WSL smoke-test SUCCESS on `-1017`. With `allow_fallback: false` the sandbox cannot substitute Ollama either: `studio.py doctor --production` exits 1 and names the missing dependency, and every episode produced here is labelled demo/fixture.
3. Live narration length can trip the fail-closed `DurationGate` (e.g. a 350-word draft at `speech_rate 0.925` may exceed 135 s) — re-run or adjust targets per the runbook.
4. One production at a time (encoder lock, 409 on overlap) — intentional for the single-laptop target.
5. No publication features (by requirement); fact-check and editorial decisions remain human-gated.
6. Demo-brain prose/tags are template-quality (demo mode only; the live LLM path writes the real script).
7. Visual review is no longer only human: the V2.1 creative gate measures the rendered master against eight mandatory dimensions, and the two approval gates record the human decision. What remains human is judgement the gate cannot make — whether the episode is interesting, whether a claim is true, and whether the narration sounds natural.
