# TerraMind V2.1 — Creative Quality Gate

Status: implemented and verified on this branch · validator
`production/water/creative_qa.py` · gate wired into
`production/water/pipeline.py` (stage `qa_creative`) · review surface in
`production/water/site.py` + `production/water/index.html`.

This document is the authoritative description of the creative standard: what
each dimension requires, what is actually measured, where the numbers come
from, how a failure behaves, and how a human approves an episode. It also
records the evidence produced on this branch, including the two delivered demo
episodes that the gate **rejects**.

---

## 1. Why this gate exists

Technical QA (`stage qa`) proves a file is a deliverable: container, codec,
resolution, frame rate, duration window, loudness, A/V alignment. It cannot
tell a good episode from a bland one. Before V2.1 an episode could be
`VERIFIED` while every scene used the same templated visual description, the
same camera move, and a generic `abstract` motif — technically perfect,
editorially empty.

The V2.1 gate closes that hole with **eight mandatory dimensions**, each one
measured from artifacts that already exist in the job directory. Design rules:

| Rule | Consequence |
| --- | --- |
| Deterministic, read-only | `llm_used: false` in every report; no model call can change a verdict, and validating never mutates a job |
| Measured, not asserted | Every criterion produces numbers and the artifact paths they came from (`measured_from`) |
| Fails closed | A missing artifact, an undecodable master or an unmeasurable dimension is a FAIL, never a pass-by-default |
| Thresholds are relative where pixels are involved | Motion and cut energies are compared against each episode's own static control region and encoder noise floor, so a threshold cannot be satisfied by compression noise |
| No auto-publish | Passing both gates sets `approval_status = PENDING_HUMAN_REVIEW` and `auto_publish_allowed = false` |

---

## 2. Where the gate runs

`production/water/pipeline.py` → `STAGE_PLAN` (12 stages):

```
manager, scout, research, fact_check, script, storyboard, voice_plan,
takes, episode, render, qa, qa_creative
```

* `qa` — *Technical QA — FFprobe delivery contract + audio audit*
* `qa_creative` — *Creative QA — TerraMind V2.1 eight-dimension validation*

After technical QA passes, the pipeline calls
`creative_validator.validate_creative_quality(job_dir)`, writes the report to
`<job_dir>/creative_qa.json`, records the artifact `creative_qa_json`, and:

* **PASS** → `production_report.json` gains `technical_qa_status`,
  `creative_qa_status`, a nested `creative_qa` block, `approval_required: true`,
  `approval_status: "PENDING_HUMAN_REVIEW"`, `auto_publish_allowed: false` and
  `delivery_status: "VERIFIED_TECHNICAL_AND_CREATIVE"`. `pipeline.run()`
  returns `creative_qa_status`, `creative_qa_report`,
  `creative_dimensions_passed`, `creative_standard`.
* **FAIL** → raises
  `ProductionError("qa_creative", …, error_type="CREATIVE_QA_FAILED")` whose
  `report["issues"]` carries, per failed dimension, the dimension name, its
  criteria, the FAIL reasons, the measurements and `measured_from`. The job
  ends `FAILED`, `status.json.error` holds those issues, and the master is
  **not** marked as a delivery. Nothing downstream can promote it.

The creative report is still written on failure — the operator reviews the
measurements, not a bare exit code.

---

## 3. The eight dimensions

Criteria text below is `production.water.creative_qa.CRITERIA` verbatim; the
thresholds are `creative_qa.LIMITS`.

| # | Dimension | Criteria (verbatim) | Measured from | Thresholds |
| --- | --- | --- | --- | --- |
| 1 | `hook` | The opening must establish curiosity immediately (question or hook marker) inside the hook window, with real narration and a title. | `episode.json:scenes[0]`, `04_script.json:narration`, `qa.json:scenes[0]` | first scene ≤ 22.0 s; opening ≥ 6 words; question or curiosity marker present; title present |
| 2 | `continuity` | Subject, visual identity, motif family and transitions must stay coherent across scenes. | `episode.json`, `qa.json:edit.timeline`, `qa.json:motifs` | topic subject terms in ≥ 60 % of scenes; ≤ 1 unexplained motif-family jump; series/footer label on every plate |
| 3 | `camera` | Camera/motion must be directed by scene content, vary with the narrative, and be measurably present in the rendered frames. | `episode.json:scenes`, `render.motion_for`, `film.mp4` frames | ≥ 2 distinct motions; attention-only `pulse` ≤ 50 % of scenes; per-scene in-panel motion energy ≥ `max(0.15, 3 × static control)` |
| 4 | `depth` | Visuals must show real spatial depth: layered composition with measurable colour, edge structure and foreground/background luminance separation in the decoded frames. | `film.mp4` frames, `render.ART_ORIGIN/ART_SIZE` | per panel ≥ 6 distinct colours and ≥ 0.9 % edge density; each scene shows cue A (vertical band spread ≥ 2.0) **or** cue B (centre/surround edge ratio ≥ 1.15 **and** gap ≥ 0.15); no flat scenes |
| 5 | `kinetic_typography` | Typography must be layered, emphasise concepts spoken in the narration, and include time-driven motion — not merely display subtitles. | `film.mp4` frames, `episode.json:scenes`, `render.plate/animate` | ≥ 4 of 6 text bands with ink ≥ 0.004; ≥ 60 % of title/tag elements emphasise a spoken concept; timeline bar advances within scenes (drift ≤ 0.16) |
| 6 | `narration_synchronization` | Scene durations, frame tiling, stream alignment, on-screen timeline and visual scene changes must all correspond to narration timing. | `qa.json:scenes`, `episode.json:takes`, `qa.json:probe`, `production_report.json`, `film.mp4` frames | signed scene delta ≤ +0.40 s and ≥ −0.05 s (narration is never cut off); A/V delta ≤ 0.1 s; contiguous frame tiling; visual cut at every scene boundary ≥ `max(0.20, 5 × static control)` |
| 7 | `informational_motion` | Motion must explain a concept, demonstrate a process, or reveal a relationship — verified against the motion vocabulary and measured in the decoded frames. | `episode.json:scenes`, `render.motion_for`, `film.mp4` frames | ≥ 60 % of scenes use a motion whose semantics explain a process; motion energy above the same relative floor as `camera` |
| 8 | `art_direction` | The episode must carry a coherent, subject-specific visual identity (motif families, labels, palette) rather than one generic template. | `episode.json`, `production_report.json`, `qa.json:motifs` | generic `abstract` fallback ≤ 34 % of scenes; ≥ 1 content-derived motif family; plate series/footer labels equal `episode.resolve_identity(pillar, topic)` |

All eight are mandatory: `status = PASSED` only at 8/8, otherwise `FAILED` with
`mandatory_failures` listing what broke.

Notes on the two dimensions most often misread:

* **`continuity` vs `art_direction`.** Continuity asks whether the *subject*
  stays on screen and the motif sequence stays coherent. Art direction asks
  whether the visual identity was derived from *this* topic. An episode can be
  continuous and still generic; the subject ratio (≥ 0.6) is computed with
  content words only (`episode.STOPWORDS` removed, ≥ 3 characters), so
  "the/of/and" never inflate it.
* **`depth` needs two cues.** Vertical luminance layering (cue A) fails on
  panels whose subject is centred rather than a horizon; centre-vs-surround
  edge separation (cue B) covers those. A scene passes with either cue, and a
  scene with neither is reported by name in `flat_scenes`.

---

## 4. Measurement geometry and sampling

Geometry is read from the renderer's public constants so validator and
renderer cannot drift:

| Constant | Value |
| --- | --- |
| frame | 720 × 1280 (9:16) |
| `ART_ORIGIN` / `ART_SIZE` / `ART_BOX` | (50, 300) / (620, 620) / (50, 300, 670, 920) |
| `CONTENT_BOX` | (30, 140, 690, 1140) |
| `TEXT_BANDS` | header 40–100 · series 140–175 · title 175–300 · tag 965–1005 · subtitle 1010–1130 · footer 1190–1230 |
| `PROGRESS_BAR` | (48, 1150, 672, 1162) |
| `STATIC_CONTROL_BOX` | (30, 140, 690, 175) — the series-label band, static by design |

Sampling: 3 frames per scene at 5 %, 50 %, 95 % of the scene (18 frames for a
6-scene episode), decoded with FFmpeg; scene boundaries are measured with a
4-frame straddle. Durations come from FFprobe, never from metadata written by
the pipeline. Analysis downsamples frames to ≈155 × 155, which is why the
depth/ink criteria are calibrated on features ≥ 64 px.

`llm_used` is `false` in every report and `limitations` lists anything the run
could not measure (for example an unreadable artifact). A non-empty
`limitations` does not silently become a pass.

---

## 5. Motion vocabulary

`MOTION_SEMANTICS` — what each motion *explains*:

| motion | semantics |
| --- | --- |
| `ripple` | wave/disturbance propagation across a surface |
| `rise` | ascent or evaporation — material moving upward through a gradient |
| `orbit` | cyclical or orbital relationship around a centre |
| `fall` | descent or precipitation — material moving downward |
| `drift` | lateral transport of material across the field |
| `pulse` | attention focus breathing around the panel subject |

`EXPLANATORY_MOTIONS = {fall, rise, orbit, drift, ripple}` — `pulse` only
directs attention, so an episode built entirely from `pulse` fails
`informational_motion` and, above 50 %, `camera`.

`NARRATIVE_INTENT` adds story shape: `orbit` = establishing sweep (opening
scene), `rise` = resolution lift (closing scene). The renderer exposes
`motion_for(index, scene, episode=None)` and the validator **calls it** instead
of re-deriving `MOTIF_MOTION` — one source of truth, so a narrative-aware
renderer cannot be contradicted by a stale copy inside the validator.

---

## 6. Threshold calibration (why these numbers)

Measured on real encoded masters, not guessed:

* **Motion floor.** Static regions inside an encoded master measure 0.005–0.03
  (H.264 noise); the weakest real animation measured 0.29–0.31. A fixed
  threshold is meaningless across encoders, so the floor is
  `max(0.15, 3 × static control)` where the control is the episode's own
  static band (0.006–0.026 measured). The title band measures up to 0.471 and
  is therefore *not* usable as a control.
* **Cut floor.** Real scene cuts measured as low as 0.655 inside
  `CONTENT_BOX` (boundary measurement must use `CONTENT_BOX`, not `ART_BOX`,
  because the art panel can be static across a cut while the typography
  changes). Floor: `max(0.20, 5 × static control)`.
* **Sync window.** `render.build` pads 8 frames per scene, so
  rendered − take ≈ +0.333…0.375 s is the designed behaviour; the gate is
  ≤ +0.40 s and ≥ −0.05 s, signed. Unsigned deltas would let a truncated
  narration pass.
* **Depth.** Centre-vs-edge luminance Δ 0.16–5.57, edge-ratio Δ 0.28–2.29,
  vertical band spread 0.67–9.07, edge density 1.2–4.0 %, unique colours
  1223–1796 across real panels. Horizon panels (`air`, `water`) measure 0.67–0.74
  band spread — below cue A — and pass on cue B (edge ratio 1.27–2.27).
* **Genericness.** "≥ 2 motif families" was wrong: an ocean episode legitimately
  uses `water` throughout. The rule became `art_min_content_families = 1` plus
  `abstract_fallback_ratio ≤ 0.34`, which fails templated episodes (measured
  0.50) and passes subject-specific ones (measured 0.00).
* **Identity.** Word overlap between plate labels and the topic false-negatives
  specialised domains (`ASTRONOMY` vs "night sky"), so the check compares the
  rendered labels against `episode.resolve_identity(pillar, topic)`; overlap is
  reported as evidence only.

---

## 7. Report contract

`creative_qa.json` top-level keys:

```
standard, validator, llm_used, job_id, topic, status,
dimensions_passed, dimensions_total, mandatory_failures,
dimensions{name: {dimension, status, criteria, evidence[], measurements{},
                  measured_from[]}},
motion_plan, frames_sampled, frame_timestamps, artifacts_inspected,
boundary_energies, boundary_static_controls, scene_change_thresholds,
limitations, thresholds, generated_at
```

Every `evidence` entry is a sentence containing the measured value and the
limit it was compared with, e.g.:

```
Topic subject terms recur in 6/6 scenes (ratio 1.00, minimum 0.6)
Worst padding: 0.3717s (maximum 0.4s = the renderer's designed 8-frame breath
plus one frame of rounding)
Generic 'abstract' fallback share: 0.00 (maximum 0.34); scenes without a
content-derived visual identity: none
```

FAIL reasons are prefixed `FAIL reason:` so a reviewer can grep them.

---

## 8. Running the gate

```bash
# one job directory (read-only; exit 0 = PASSED, 1 = FAILED)
PATH="$PWD/.venv/bin:$PATH" python -W ignore -m production.water.creative_qa \
    delivery/jobs/<job_id> --out delivery/jobs/<job_id>/creative_qa.json
# optional: --ffmpeg <path> --ffprobe <path>

# as part of a production run (CLI)
python studio.py produce --topic "Why Do We Dream?" --pillar psychology \
    --voice-backend file --takes-dir delivery/fixture_takes

# as part of a production run (website)
python -m production.water.site      # http://0.0.0.0:8080
```

API (all read-only except the approval POST):

| Route | Purpose |
| --- | --- |
| `GET /api/pillars` | configured pillars for the create-episode selector |
| `POST /api/classify` | topic → pillar + plate identity (`series_label`, `footer_domain`) |
| `POST /api/episodes` | start a job; accepts `pillar` (`auto` = classify from the topic) |
| `GET /api/episodes` | every job on disk with real stage/QA/approval state |
| `GET /api/episodes/<id>` | status + `approval` state + `summary` |
| `GET /api/episodes/<id>/review` | one payload for a human reviewer (below) |
| `GET /api/episodes/<id>/creative-qa` | the V2.1 report, or a 404 that says how to produce it |
| `GET/POST /api/episodes/<id>/approvals` | approval history / record one decision |
| `GET /api/episodes/<id>/film.mp4` | seekable preview (HTTP range requests) |
| `GET /api/episodes/<id>/download` | the reviewed master as an attachment |
| `GET /api/episodes/<id>/artifact/<name>` | whitelisted artifact from that job's own `status.json` |

`/review` returns: provenance (mode, demo flag, explicit limitations), script,
storyboard, research (status, source status, retrieved sources, claims with
their evidence status or the verification still needed, uncertainty notes),
fact-check verdict with claim accounting and issues, episode identity and
source line, narration takes with a playable URL per scene, technical QA,
creative QA (all eight dimensions with criteria, evidence, measurements,
`measured_from`), the production report and the approval state/history.
Anything absent on disk is `null` — the panel never fills a gap with plausible
content.

The screening-room page renders all of it: a provenance banner, the gate
verdict banner, the dimension table in canonical order, scene/narration table,
voice-take players, the approval form (reviewer, notes, four buttons) and the
append-only decision history.

---

## 9. Approval gates and the ledger

Two gates, in order: `creative_review`, then `publication`. Decisions:
`APPROVED` / `REJECTED`.

Evidence rules enforced by `POST /api/episodes/<id>/approvals`:

| Request | Result |
| --- | --- |
| `creative_review` APPROVED with `creative_qa.json` status ≠ `PASSED` | **409** + the blockers, e.g. `Creative QA status is FAILED, not PASSED (failed dimensions: continuity, art_direction).` |
| `creative_review` APPROVED with no report at all | **409** `Creative QA status is NOT_RUN, not PASSED` |
| `publication` APPROVED before `creative_review` APPROVED | **409** `The creative_review gate has not been approved yet.` |
| `publication` APPROVED on a job that is not `VERIFIED` | **409** with the job status quoted |
| any APPROVED with an empty `reviewer` | **400** — an audit trail needs a name |
| any REJECTED without `notes` | **400** — a rejection must be actionable |
| unknown gate (e.g. `youtube_upload`) | **400** with the allowed gates |
| REJECTED with notes | **201**, always allowed — stopping an episode needs no evidence, shipping one does |

Every accepted decision is appended (never overwritten) to
`<job_dir>/approvals.json` with the gate, decision, reviewer, notes, the job
status, the creative status, dimensions passed, mandatory failures, the master
`film_sha256` and a UTC timestamp — so a decision can always be tied to the
exact bytes it approved.

There is **no publish or upload endpoint** anywhere in the site: `publication`
records a human decision and nothing else. Every approval response repeats
`auto_publish_allowed: false`.

### Database (schema v3)

`database/schema.py` → `CURRENT_SCHEMA_VERSION = 3`:

* new table `approvals(id, job_id, gate, decision, reviewer, notes,
  creative_qa_status, dimensions_passed, evidence_json, created_at)` + two
  indexes;
* `production_jobs` gains `creative_qa_status`, `creative_dimensions_passed`,
  `approval_status`.

`database/manager.py` adds `update_job_creative_qa()`, `record_approval()`
(append-only, validates gate/decision/reviewer, sets
`production_jobs.approval_status = "<GATE>_<DECISION>"`) and `get_approvals()`;
`get_dashboard_summary()` reports `total_approvals` and `jobs_with_approval`.
The v3 migration tolerates already-present columns and preserves existing rows.

The filesystem stays authoritative: the site writes `status.json`,
`creative_qa.json`, `production_report.json` and `approvals.json` first, and
mirrors into SQLite best-effort (`_db_call`). A locked, missing or disabled
database never fails a production run or an API request — the job list, review
panel and approval history are all served from the job directories, which is
also why the website is correct after a restart.

### One approval-state vocabulary

`production/water/site.py` exports `APPROVAL_STATUS_LABELS` and
`approval_status_label(latest, creative_status)`, and both the API and the
ledger use it — so `/api/episodes`, the review panel, `approvals.json` and
`sqlite3 database/terramind.db` can never describe the same job in two
vocabularies:

| Label | Meaning |
| --- | --- |
| `PENDING_HUMAN_REVIEW` | no decision yet, creative QA not `FAILED` |
| `BLOCKED_CREATIVE_QA_FAILED` | creative QA `FAILED` and nobody has decided |
| `CREATIVE_REVIEW_APPROVED` | gate 1 approved, gate 2 undecided |
| `CREATIVE_REVIEW_REJECTED` | a human stopped it at the creative gate |
| `PUBLICATION_APPROVED` | both gates approved (still no upload — `auto_publish_allowed: false`) |
| `PUBLICATION_REJECTED` | creative gate approved, publication held back |

`database.manager.record_approval()` writes the same `"<GATE>_<DECISION>"`
strings, and `tests/test_screening_room_review.py` pins API == DB for every
transition.

### Repairing the mirror: `scripts/sync_jobs_ledger.py`

Jobs produced before the creative-gate columns existed (or while the database
was unavailable) can be missing from SQLite, which made `sqlite3` disagree with
the website. `python scripts/sync_jobs_ledger.py` walks `delivery/jobs/*` and
mirrors each job from its own artifacts — `status.json`, `production_report.json`,
`creative_qa.json`, `approvals.json` — inserting missing rows, correcting stale
columns and copying approval decisions once each. It never guesses: a job with
no readable `status.json`, or with no `topic`/`pillar` in its artifacts, is
reported and skipped. It is idempotent (a second run writes nothing), it never
rewrites `created_at`, and it treats `completed_at` as fill-when-empty because
the ledger stamps when the website recorded completion while the report stamps
when the pipeline finished writing. `--check` verifies without writing (exit 1
on any mismatch) and `--dry-run` prints the planned writes.
Covered by `tests/test_ledger_sync.py` (9 tests).

---

## 10. Research routing per pillar

Content-specific visuals need content-specific research, so
`agents/researcher.py` `CONCEPT_LEXICON` was extended from 27 to 98 triggers,
covering every configured pillar:

| Pillar | Example triggers |
| --- | --- |
| psychology | `dream`, `memory`, `forget`, `fear`, `emotion`, `attention`, `habit`, `bias`, `stress`, `learn`/`learning`, `lonely`/`loneliness`, `motivation`, `psychology` |
| history | `empire`, `history`/`historical`, `civilization`, `silk`, `printing`, `roman`, `dynasty`, `archaeology`, `colonial` |
| technology | `smartphone`, `overheat`, `battery`, `encryption`, `algorithm`, `internet`, `computer`, `robot`, `solar`, `engine`, `semiconductor`, `vaccine` |
| phenomena | `aurora`, `lightning`, `mirage`, `firefly`, `bioluminescence`, `rainbow`, `tide`, `storm`, `wind` |
| science | existing groups plus `salt`, `smell`, `taste`, `pain`, `aging`/`ageing`, `muscle`, `virus`, `gene`, `climate`, `sun`, `bird`, `glacier`, `river`, `mountain`, `desert`, `forest`, `coral` |

Ambiguous words (`glow`, `color`/`colour`, `trade`, `migrate`/`migration`,
`name`) are registered in `PHENOMENON_TRIGGERS`: they can support relevance but
never make a domain concept mandatory on their own, and they are ranked after
domain groups so query planning leads with the topic's real domain.

Deliberately **not** added: a `language`/linguistics group. `tests/
test_research_retrieval_quality.py::test_unknown_domain_topic_keeps_legacy_lexical_rule`
pins that a topic with no vocabulary keeps the legacy lexical rule, because an
unknown domain must never be rejected for lacking words we do not have; the
bounded LLM query planner is the designed path for those topics.

`tests/test_research_domain_routing.py` pins the routing: every pillar topic
resolves a deterministic vocabulary (no LLM), on-domain candidates qualify
through it, off-domain candidates that merely repeat a topic word are rejected
(for example *"Dream symbolism in corporate advertising campaigns"* for
`Why Do We Dream?`), and the space/silent behaviour is unchanged.

---

## 11. Evidence on this branch

### Passing episode (produced through the live website API)

```
job         delivery/jobs/20261121T054344Z_why-do-we-dream
topic       Why Do We Dream?          pillar psychology (selected in the API call)
plate       PSYCHOLOGY STUDIES / MIND & BEHAVIOUR   /   EPISODE 04
master      film.mp4  3,790,174 B  sha256 fdad6166b1093d82e501ba81aef7f9f3963dd64697e5ba7299d637fa9c6a15ef
            h264 + aac, 720×1280, 24/1, 2454 frames, 102.25 s, sync Δ0.000 s
stages      12/12 PASSED (render 11 s, technical QA 0 s, creative QA 5 s)
technical   PASSED
creative    PASSED 8/8 · llm_used false · 18 frames sampled · limitations []
motifs      ['mind', 'mind', 'mind', 'mind', 'air', 'mind']  → families [air, mind]
motions     ['orbit', 'ripple', 'ripple', 'ripple', 'drift', 'rise']  (4 distinct, pulse 0.00)
continuity  subject ratio 6/6 = 1.00 · 2 motif-family changes · labels on every plate
depth       min unique colours 1492 · mean edge density 2.048 % · flat scenes: none
sync        per-scene signed delta +0.3717 s (window +0.40 / −0.05) · A/V Δ0.0 s
typography  6/6 bands with ink · concept emphasis 11/12 = 0.917 · bar advances every scene
art         abstract fallback 0.00 (max 0.34) · identity_from_topic true
approval    creative_review APPROVED then publication APPROVED (Fuady Yahya,
            2026-11-21T05:44:41Z) → approval_status PUBLICATION_APPROVED,
            auto_publish_allowed false; mirrored in database/terramind.db
            (production_jobs row + 2 approvals rows)
```

Provenance of that run, as the review panel states it: demo agents (built-in
drafts, no LLM calls, no live scholarly retrieval), voice from
`delivery/fixture_takes` (not live TTS), fact check
`NEEDS_HUMAN_SOURCE_REVIEW` with zero claims assessed. The creative gate passes
on the *rendered episode*; it does not upgrade the research provenance.

### Passing episodes produced through the website after the vocabulary fixes

Four episodes now sit in `delivery/jobs/`, one per pillar, each produced by
`POST /api/episodes` on the running screening room (12/12 stages, real FFmpeg
master, deterministic creative QA on that master, `delivery_status
VERIFIED_TECHNICAL_AND_CREATIVE`):

| Job | Pillar (auto-classified) | Plate identity | Motifs → motions | Master | Creative | Approval state |
| --- | --- | --- | --- | --- | --- | --- |
| `20261121T054344Z_why-do-we-dream` | psychology | `PSYCHOLOGY STUDIES / MIND & BEHAVIOUR` | mind×5 + air → orbit, ripple×3, drift, rise | 3,790,174 B · `fdad6166…` · 102.25 s | **8/8** | `PUBLICATION_APPROVED` |
| `20261121T064749Z_why-is-the-ocean-salty` | science | `SCIENCE STUDIES / OCEANOGRAPHY` | water×6 → orbit, ripple×4, rise | 3,897,025 B · `fbc7bf1e…` · 102.25 s | **8/8** | `PUBLICATION_APPROVED` |
| `20261121T065221Z_how-did-the-printing-press-spread-knowledge` | history | `HISTORY STUDIES / PRINT & KNOWLEDGE` | human×6 → orbit, drift×4, rise | 2,691,711 B · `a047c910…` · 102.25 s | **8/8** | `PUBLICATION_REJECTED` (held back: no retrieved sources) |
| `20261121T070413Z_why-do-fireflies-glow` | phenomena | `PHENOMENA STUDIES / OBSERVED PHENOMENA` | life×6 → orbit, ripple×4, rise | 4,199,409 B · `d90ef439…` · 102.25 s | **8/8** | `PENDING_HUMAN_REVIEW` |

All four masters are h264 + aac, 720×1280, 24/1, 2454 frames, 102.25 s,
A/V Δ0.000 s, inside the 95–135 s delivery window; every one reports
`abstract_fallback_ratio 0.00`, `explanatory_ratio 1.00`, 6/6 typography bands,
concept emphasis 0.917, per-scene signed sync +0.3717 s (window +0.40 / −0.05)
and `limitations: []`. The publication-rejected history episode shows the ledger
working in the other direction: the creative gate passed, a human still held the
episode back because the demo script has no retrieved sources.

Provenance for all four, exactly as the review panel states it: demo agents
(built-in drafts, no LLM calls, no live scholarly retrieval), voice from
`delivery/fixture_takes` (not live TTS), research `NOT_RUN_DEMO`, fact check
`NEEDS_HUMAN_SOURCE_REVIEW` with zero claims assessed, seven provenance
limitations listed. **These are not live Deploy/pocket-tts episodes** — the
creative gate validates the rendered episode, it does not upgrade research
provenance.

CLI acceptance runs (`studio.py produce --demo --voice-backend file
--takes-dir delivery/fixture_takes`, pillar auto-classified) cover the same
ground off-website — 7/7 `VERIFIED_TECHNICAL_AND_CREATIVE`, 12/12 stages,
creative **8/8**: aurora (`phenomena`, sky×6), dream (`psychology`, mind×5+air),
smartphones overheat (`technology`, heat×6), silk road (`history`, human×6),
sea turtles (`science`, water×6), fireflies (`phenomena`, life×6), lightning
(`phenomena`, sky×5+air).

### Two content gaps the gate caught — fixed at source, never by loosening a limit

Both failures were the *renderer's vocabulary*, not the validator, and both were
fixed by teaching `production/water/render.py`'s `MOTIF_KEYWORDS` the subject
matter. `LIMITS` is untouched; no threshold moved.

| Episode | First run | Measured | Fix | Re-run |
| --- | --- | --- | --- | --- |
| `Why Does the Aurora Appear Over Polar Skies?` (phenomena) | **FAILED 6/8** — `art_direction`, `informational_motion` | `abstract_fallback_ratio 0.83` (> 0.34), motifs abstract×5 + air, `explanatory_ratio 0.50` (< 0.60), most motion was attention-only `pulse` | `sky` += aurora/borealis/ionosphere/magnetosphere/solar wind/charged particle/airglow/halo/sunspot/solstice/twilight; `air` += lightning/thunderstorm/rainbow/refraction/mirage/haze/dust/echo/static; `life` += glow/firefly/bioluminescence/luciferase/plankton/coral/fungus/turtle/migration/camouflage (`brain` moved out of `life` so psychology resolves to `mind`); `heat` += overheat/cooling/friction/combustion/wildfire | **VERIFIED 8/8**, sky×6, abstract 0.00, explanatory 1.00 |
| `How Did the Printing Press Spread Knowledge?` (history) | **FAILED 6/8** twice (`20261121T064823Z…`, `20261121T065123Z…`) | same two dimensions: `abstract_fallback_ratio 0.833`, motifs abstract×5 + air, `explanatory_ratio 0.50`, only scene 5 motivated by its own text | `human` += printing/printing press/movable type/typesetting/gutenberg/ink/book/manuscript/scroll/parchment/scribe/scriptorium/alphabet/literacy/scholar/university/archive/newspaper/pamphlet/cartograph/trade route/market/merchant/money/currency/coinage/barter/treaty/renaissance/enlightenment/reformation/monastery/feudal/viking/ottoman/byzantine/aztec/maya/inca/mesopotamia/babylon/coloniz/conquest/siege/battle/monarchy/kingdom (37 → 98 keywords; deliberately **no** bare `press`/`print`/`prints`, which are substrings of *pressure* and *footprint*) | **VERIFIED 8/8** as `20261121T065221Z…`, human×6, abstract 0.00, explanatory 1.00 |

The same sweep also fixed pillar routing: `core/director.py:_infer_pillar` had no
history vocabulary beyond wars and empires, so `printing press`, `Rosetta Stone`,
`Library of Alexandria`, `Renaissance` and `barter` topics were filed as
**science** and plated `SCIENCE STUDIES / NATURAL SCIENCE`. History now routes
correctly, and `production/water/episode.py` specialises history plates the way
it already specialised science ones (`_HISTORY_DOMAINS`: PRINT & KNOWLEDGE,
TRADE & EXCHANGE, EXPLORATION & CONTACT, IDEAS & CULTURE, ANCIENT WORLD, WAR &
POWER), because one `CIVILIZATION` footer for every history episode would fail
dimension 8's "episode-specific identity". Regression tests:
`tests/test_water_renderer_dynamic.py` (a representative topic per configured
pillar never collapses onto `abstract`) and `tests/test_creative_qa.py`
(`test_history_identity_is_specialised_from_the_topic`,
`test_history_specialisation_never_steals_other_pillars`).

Both failed history jobs are **kept** in `delivery/jobs/` as evidence, with
their ledger rows: `20261121T064823Z…` → `BLOCKED_CREATIVE_QA_FAILED` (an
APPROVE attempt returns **409** with the blockers) and `20261121T065123Z…` →
`CREATIVE_REVIEW_REJECTED` with notes naming the two failed dimensions, their
measured values and the job that replaced it.

### Rejected episodes (delivered demo masters, validated as-is)

| Job | Creative QA | Mandatory failures | Approval attempt |
| --- | --- | --- | --- |
| `20261120T184402Z_why-is-the-night-sky-dark` | **FAILED 6/8** | `continuity` (subject ratio 3/6 = 0.50 < 0.6), `art_direction` (`abstract_fallback_ratio` 0.50 > 0.34) | `POST …/approvals` → **409** `Creative QA status is FAILED, not PASSED (failed dimensions: continuity, art_direction).` |
| `20261120T184516Z_how-do-sea-turtles-navigate-across-entire-oceans` | **FAILED 6/8** | same two, plus identity mismatch: rendered footer `NATURAL SCIENCE` vs resolved `OCEANOGRAPHY` | blocked by the same rule |

Both jobs were produced before the gate existed, from templated
`visual_description`/`camera`/`motion` drafts. Their masters are untouched;
only `creative_qa.json` was added (derived from their own frames), so the
screening room shows their real verdict instead of a blank one. They cannot be
presented as V2.1-passing, and the ledger makes an unearned approval
impossible.

The gate discriminates: same renderer, same fixture audio, same pipeline —
templated content fails 6/8, subject-derived content passes 8/8.

---

## 12. Test coverage

| File | Covers |
| --- | --- |
| `tests/test_creative_qa.py` | the validator: per-dimension pass/fail fixtures, threshold boundaries, real-master validation (gated) |
| `tests/test_screening_room_pipeline.py` | stage plan, gate wiring, `CREATIVE_QA_FAILED` blocking delivery, report keys, real render through both gates (gated) |
| `tests/test_screening_room_review.py` | review payload, pillar routing API, approval rules (409/400/201), append-only history, SQLite persistence across a restart, filesystem-authoritative fallback when the DB is broken |
| `tests/test_screening_room_ui.py` | executes the real page JavaScript in Node against real API payloads and asserts the rendered review/approval HTML |
| `tests/test_research_domain_routing.py` | pillar-aware retrieval vocabulary and its rejections |
| `tests/test_water_renderer_dynamic.py` | motif families, `motion_for`, opening/closing narrative motions |
| `tests/test_database.py` | schema migrations 1…3 |
| `tests/test_production_llm_policy.py` | shipped `config/settings.json` LLM policy, no-silent-fallback behaviour (rate limit / network / missing key), credential redaction, `doctor` policy + `--production` readiness, honest `status.json` mode labels |
| `tests/test_ledger_sync.py` | `scripts/sync_jobs_ledger.py`: gap detection, repair, idempotence, approval mirroring, skip-don't-guess |
| `tests/test_research_retrieval_quality.py` | retrieval rounds, relevance regimes, rejection provenance |
| `tests/test_live_research_probe.py` | `scripts/live_research_probe.py` plumbing and exit codes (offline) |
| `tests/test_verify_production.py` | the acceptance verifier rejects demo-brain and fixture-audio jobs, and re-derives `provenance.json` from the artifacts so a record cannot claim LIVE they contradict |
| `tests/test_production_readiness.py` | the pre-flight: what makes a host production-ready, refusal before job creation (API 409 / CLI exit 3), `GET /api/production-readiness`, demo-readiness, and that no credential value is ever reported |
| `tests/test_production_record.py` | `provenance.json` — every recorded field, and each individual shortcut (demo agents, no LLM call, no retrieval, no source IDs, unassessed evidence, fixture audio, missing take, hash mismatch, failed gate, fallback enabled) forcing `DEMO` with its reason |

Run everything (media tests included):

```bash
PATH="$PWD/.venv/bin:$PATH" TERRAMIND_RENDER_TESTS=1 \
    .venv/bin/python -m pytest tests/ -q
# 1063 passed, 29 subtests passed (75.18 s)
```

Without the gated media tests: `1055 passed, 8 skipped`.

Per file, the newest suites: `test_production_record.py` 31,
`test_production_readiness.py` 26, `test_verify_production.py` 15,
`test_water_renderer_dynamic.py` 19 (gated), `test_creative_qa.py` 75 (gated).

`tests/ui/render_harness.cjs` is the reason the UI is covered at all: a
JavaScript error renders a blank review panel while every API test still
passes. The harness runs the page's own `<script>` in Node with a minimal
DOM/fetch shim, feeds it the payloads the real endpoints return (including
non-200 statuses) and fails on any page error, any unstubbed route or any
`alert()`. It caught a real defect: dimension `criteria` is a single sentence,
and iterating it as an array rendered one character per line.

---

## 13. Known limits — what this gate does not claim

* It measures artifacts and decoded pixels. It cannot judge whether an
  episode is *interesting*, whether a claim is true, or whether the narration
  sounds natural; those remain human decisions behind the two gates.
* 3 frames per scene plus boundary straddles: motion is measured as the
  maximum pairwise difference inside the art panel, so a motion that only
  exists between sampled instants can be under-measured (the relative floor
  against the episode's own static control is what keeps this honest).
* Depth is inferred from colour/edge/luminance structure, not from a real
  depth buffer.
* Demo agents produce drafts, and `delivery/fixture_takes` audio is not
  synthesised narration. In this sandbox there is no `DEPLOY_API_KEY`, no
  `pocket-tts`, and `api.openalex.org` / `api.crossref.org` /
  `api-cdn.deploy.com` are unreachable, so no run here can have live research
  or live TTS. The runbook in `docs/REAL_PRODUCTION_RUNBOOK.md` is the path to
  a fully live episode on WSL.
* Nothing publishes. `publication` APPROVED is a recorded human decision.
