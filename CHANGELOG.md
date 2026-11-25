# Changelog

## v0.10 — 2026-11-16

### Fixed: Scriptwriter
- UNRESOLVED research claims can no longer reach the Scriptwriter payload as facts.
  (job 20261117T064104Z: genetic-claim leakage blocked twice by the handoff gate.)
- The compact research payload now separates factual material into
  verified (EVIDENCE_BACKED) / contextual (qualification required)
  buckets, and moves UNRESOLVED claims into a separate `unresolved_claims`
  list that is never merged into `key_claims`. Open questions are exposed
  separately and may be used only as genuinely open questions.
- `_ensure_usable_evidence` fails closed BEFORE any LLM call when research
  yields zero claims, or every claim is UNRESOLVED. No replacement claims
  are invented; the run stops with a clear error.
- Validation revision requirements now include `mandatory_unresolved_claims`:
  each banned claim is paired with its UNRESOLVED classification and an
  explicit remove-or-reframe-as-open-question instruction. Paraphrasing is
  called out as unacceptable.
- The handoff validator's UNRESOLVED assertion message now states the
  classification (UNRESOLVED, no verified evidence) and instructs the model
  to remove or reframe the claim as an explicit open question — paraphrase
  is not a fix. Validator strictness is unchanged.
- `_partition_claims` additionally treats an EVIDENCE_BACKED claim with
  no traceable source ids (evidence_source_ids and direct_evidence_source_ids
  both empty) as unusable; it is never promoted into factual narration.
- 15 regression tests (tests/test_unresolved_claim_guard.py) reconstruct the
  production failure as deterministic fixtures. Production artifacts remain
  on the WSL host; these fixtures are faithful analogs, not pipeline output.
- EVIDENCE_BACKED stays usable; CONTEXTUAL claims still flow with
  qualification requirements; NEEDS_QUALIFICATION safe-wording contract is
  unchanged and composes with the new guard.

- Fact Checker verdicts, NEEDS_HUMAN_SOURCE_REVIEW, and all safety gates
  are unchanged. Production validation pending WSL run by the owner.

## v0.9 — Researcher topic-contamination and evidence-mapping reliability (llm-reliability)

- Root-caused job 20261117T055800Z ("Why Do Languages Around the World
  Differ?"): the Researcher emitted off-domain and fused claims
  (management-forecast/FTR studies, urban bird tolerance, relational IR),
  a single HIGH rating stood in for whole-claim support, lexical overlap
  reached candidate coverage COVERED, and one claim carried an IMF DOI as
  its `source_name` while its evidence ids pointed elsewhere.
- agents/researcher.py:
  * Candidate gate BEFORE claim generation: retrieved candidates sharing
    no domain-bearing term with the research question (matching only
    generic interrogative words like "world"/"around"/"differ" is not
    enough) are excluded and recorded in `dropped_candidates`.
  * Deterministic claim gate BEFORE evidence mapping: off-topic claims
    are excluded and recorded in `dropped_claims`; duplicates removed.
  * Compound-claim detection: "X and affects/influences Y" composites are
    flagged, can never reach COVERED or EVIDENCE_BACKED, and direct
    evidence downgrades to contextual ("split the claim" required).
  * Lexical floor (0.4 claim-term coverage): a semantic HIGH rating is
    capped to MEDIUM (original kept as `raw_relevance_level`, limitation
    recorded) when the abstract grounds less than 40% of the claim.
  * Candidate coverage requires the FULL triple (HIGH + DIRECT scope +
    ADEQUATE abstract, compound-free) for COVERED; anything less yields
    PARTIALLY_COVERED/NOT_COVERED. `relevant_source_ids` = the triple set.
  * Referential integrity repair: `evidence_source_ids` are filtered to
    ids present in this run's scholarly_sources; `primary_source_id`,
    `source_name` and `source_url` are rewritten from the mapped source —
    a model-invented DOI can never persist as attribution. Claims without
    valid evidence get an explicit "No verified source" attribution.
  * Prompts hardened: one claim = one proposition; HIGH requires
    whole-claim investigation; fewer claims allowed when evidence is thin.
  * No new LLM calls; retrieval 429/429-retry path (a822c1c) untouched.
- No schema fields removed; new additive keys: dropped_candidates,
  dropped_claims, compound_claim, raw_relevance_level, claim_token_coverage,
  primary_source_id. Fact Checker consumes the same structure; factual
  safety gates unchanged — insufficient evidence still yields UNRESOLVED /
  NEEDS_HUMAN_SOURCE_REVIEW.
- Added 21 regression tests (`tests/test_researcher_contamination.py`).
  Full suite: 282 passed on Python 3.11.

## v0.8 — Compact Storyboard generation (llm-reliability)

- Root-caused job 20261116T201911Z (Creative Director BLOCKED at
  num_predict=1600 after 1600 tokens; 254.7 s). Verified from code:
  the model was asked to reproduce the full narration verbatim inside
  narration_segment (~350-475 duplicated tokens) — text that
  `_preserve_script_narration()` then overwrites deterministically —
  with no per-field verbosity caps, 6-8 scenes, a payload carrying
  the scout brief + hook + closing line + word-count telemetry the
  visuals never use, and no Creative Director entry in generation_limits
  (i.e. the 1600 global).
- agents/creative_director.py: compact payload (`topic`, `narration`,
  `target_duration_seconds`, `visual_style`) for the LLM call; prompt
  now requests exactly 6 scenes, verbose-field caps, and explicitly
  forbids emitting narration_segment (restored deterministically).
  New `_normalize_scenes()`: scene_number coerced/renumbered 1..N,
  durations coerced and rescaled proportionally to the target
  (last scene absorbs the remainder) — structural repair only, never
  fabricates creative text; anomalies recorded in `schema_issues`.
  Narration preservation unchanged (verbatim, fail-safe).
- core/handoff_validator.py: storyboard stage surfaces
  `schema_issues` as non-blocking warnings. Validation semantics
  unchanged — factual safety untouched.
- No num_predict change: global 1600 stays; the compact reply is
  ~500-800 tokens of workload. Zero new LLM calls; bounded generation
  unchanged (LLMTruncatedError still propagates, no retry).
- Measured: request 2960 -> 2115 chars; compliant reply ~3023 -> ~2066
  chars (narration duplication eliminated structurally).
- Added 16 regression tests (`tests/test_storyboard_compact.py`).
  261 passed on Python 3.11. Animator/Editor compatibility pinned by tests.

## v0.7 — Safe-wording payload contract fix (llm-reliability)

- Root-caused job 20261116T192425Z's Scriptwriter BLOCK after one
  revision (required safe wording for the language-diversity claim).
  Verified: the approved safe wording survives
  `_compact_payload()` unchanged and reaches the model in two places
  (compacted claim_assessments and mandatory_verbatim_phrases). The
  failure was in the revision interaction, not in data loss: the
  revision feedback named only the raw claim, the mandatory list was
  unpaired with claims and carried no remove-or-replace instruction
  for the unqualified claim sentence, and a 1.5B CPU-bound model could
  not reliably copy the approved sentence character-for-character.
- agents/scriptwriter.py: mandatory_safe_wording is now built from the
  ORIGINAL (uncompacted) fact_check payload (never the compact copy),
  pairing each NEEDS_QUALIFICATION claim with its approved
  required_verbatim_sentence and explicit remove-or-replace
  instruction; a fail-fast `_ensure_qualification_safe_wordings` check
  raises ScriptSchemaError BEFORE any LLM call when an approved safe
  wording is absent (instead of asking the model to guess one).
- core/handoff_validator.py: NEEDS_QUALIFICATION/INACCURATE/forbidden
  issue messages now carry the approved replacement sentence and a
  remove-or-replace instruction. Validation semantics
  (normalized containment; unqualified-claim-outside rule) are
  unchanged — factual safety is not weakened.
- Added 12 regression tests (`tests/test_safe_wording_contract.py`).
  245 passed on Python 3.11. No new LLM calls; bounded retry preserved.

## v0.6 — Compact Scriptwriter & bounded truncation recovery (llm-reliability)

- Root-caused job 20261116T184201Z's Scriptwriter LLMTruncatedError:
  the ~4.6k-char system prompt was repetitive, never bounded the reply's
  output budget, and small CPU-bound Ollama models respond to it by
  writing far past what a 270-350-word narration needs. Generation cap
  (2304) was hit at ~560 s; limits were NOT raised to work around it.
- Agents/scriptwriter.py: compact system prompt (~2.9k chars, ~37%
  smaller) with an explicit whole-reply token budget and a request for
  only the six required fields; input compaction caps claims/notes; new
  `_validate_script` schema validation (required fields and types are
  recorded as `schema_issues`, never fabricated); one bounded TRUNCATION
  RECOVERY rewrite (tighter prompt + smaller payload) on
  LLMTruncatedError — never a loop, never a retry of the identical
  request; invalid JSON is not retried at agent level.
- core/handoff_validator.py: script-stage `schema_issues` surface as
  non-blocking warnings; title/narration remain hard gates (BLOCKED).
- core/director.py: FAILED stage errors now include the error type and,
  for LLMTruncatedError, a metrics hint. No gates or publishing behavior
  changed; auto-publish remains disabled; human review remains mandatory.
- Added 13 regression tests (`tests/test_scriptwriter_compact.py`).
  233 passed on Python 3.11; WSL/Python 3.10 validation pending user.

## v0.5 — VideoEditor timeline contract repair (llm-reliability)

- Fixed the VideoEditor handoff failure from job 20261116T171043Z
  ("timeline does not match storyboard scene count", 8 storyboards
  scenes, LLM production path, two strikes): the editor stage validated
  timeline length only and the agent had no deterministic guarantee, so
  an LLM that omitted/merged scenes always failed, and the revision
  feedback carried no actionable numbers.
- `agents/editor.py`: the system prompt now pins the contract (one
  timeline entry per storyboard scene, scene_number/duration_seconds
  verbatim, storyboard order, no omit/merge/duplicate/invent). A
  deterministic `_normalize_timeline` post-processor fills missing or
  empty timelines from the storyboard, forces storyboard durations,
  restores storyboard order, preserves all usable LLM editing details
  (transitions, notes, overlays), and records everything it did in
  `timeline_normalization`. Unresolvable conflicts (duplicate,
  unexpected, or unnumbered entries) are kept verbatim and flagged,
  never silently resolved or discarded.
- `core/handoff_validator.py`: the editor check now reports expected
  vs actual counts, missing/duplicate/unexpected scene numbers and
  unnumbered entries, enforces storyboard order and storyboard
  duration_seconds, and BLOCKS on unresolved normalization conflicts.
  A timeline repaired deterministically (REPAIRED) passes with a
  warning; other stages are unchanged.
- Added `tests/test_editor_timeline.py` (15 tests). 220 passed on
  Python 3.11.

## v0.4 — Ollama generation limits & research-API retry hardening (llm-reliability)

- Fixed the root cause of production job 20261116T162707Z's Scriptwriter
  failure: the Ollama request carried no `num_predict`/`num_ctx`, so a
  CPU-only `qwen2.5:3b` generated unbounded (~5.7 tok/s x 900 s budget,
  default context 2048, context shifting) until the client timed out and
  cancelled, surfacing server-side as HTTP 500. Timeouts are now handled
  as symptoms; generation budgets are the fix. The timeout was NOT raised.
- Ollama requests now send explicit, configurable `num_predict` and
  `num_ctx` (default 1600/8192) plus per-agent `generation_limits`
  (Scriptwriter 2304, Researcher 1920, Fact Checker 2304, Quality
  Controller 1280, all with num_ctx 8192). Unlisted agents fall back to
  the defaults. Config keys are additive; existing setups keep working.
- `done_reason == "length"` now raises `LLMTruncatedError`: an incomplete
  generation is rejected explicitly and never parsed or accepted, even if
  the buffer happens to hold valid-looking JSON. Empty output, malformed
  JSON, HTTP errors, and client timeouts get distinct, identifiable error
  messages. Metrics now include `done_reason`, `tokens_per_second`,
  `total_duration_s`, `num_predict`, and `num_ctx`.
- Research providers (OpenAlex, Crossref) are now retried a bounded number
  of times on 429/5xx with exponential backoff + jitter, honouring the
  `Retry-After` header (seconds or HTTP-date), so a rate limit can no
  longer consume the whole run or abort both providers. One provider
  failing no longer sinks the other; results carry `provider_errors`
  diagnostics. If ALL providers fail, a summarized `RuntimeError` is
  raised and the Researcher keeps its fail-closed path:
  `scholarly_search_status=FAILED`, zero sources, no invented abstracts,
  `source_status=candidate_not_checked`, Fact Checker stays
  NEEDS_HUMAN_SOURCE_REVIEW, publication stays blocked, auto-publish
  stays disabled.
- Added 23 regression tests (`tests/test_ollama_limits.py`,
  `tests/test_research_retry.py`). 205 passed on Python 3.11.

## v0.3 — Reliability fixes (llm-reliability)

- Fixed a false-negative in the handoff topic-keyword gate that blocked the
  Scriptwriter on fluent, on-topic narration (job 20261116T143458Z,
  "Why Do Languages Around the World Differ?"). Topic matching now compares
  morphological token variants (singular/plural, -ing/-ed, common derivational
  suffixes) and the stop list now covers function words ("around", "across",
  ...). The 0.5 overlap threshold and the blocking behavior are unchanged.
- Validation reports for the scout/research/script stages now include an
  additive `topic_overlap` detail (required/matched/missing terms), and the
  revision feedback names the missing topic terms so the single allowed
  revision is actionable. Pass/fail semantics are unchanged.
- FactChecker safeguards, narration-preservation handoffs, and all release
  gates are untouched.
- Review-hardened the morphology matcher: final silent "e" variants
  (Porter 5a), a "-tion" nominalization bridge ("migration"↔"migrate",
  "pollute"↔"pollution"), "-ant" removed ("important" no longer matches
  "import"), stricter "-ance" guard, and a blocklist so "sentence" cannot
  collapse onto "sent". Stop list also gained auxiliaries and temporal
  connectives ("did", "been", "before", "since", ...). Added boundary
  regression tests (`tests/test_stemming_boundaries.py`).
- Fixed a duplicated sentence fragment in the deterministic Studio Manager
  brief lock ("not established facts.not established facts.").
- Aligned word-count defaults (270/350) and duration/model documentation
  with `config/settings.json`; added `requirements-dev.txt`; added
  regression tests (`tests/test_topic_overlap.py`).

## v0.2 — GitHub integrations

- Added a curated GitHub integration registry and installation guide.
- Added optional Pocket TTS wrapper and CLI command (`python studio.py tts`).
- Added optional faster-whisper subtitle/transcription helper.
- Added opt-in installer for TTS, ASR, and future YouTube API dependencies.
- Documented MCP for Blender as manual opt-in with explicit telemetry controls.
- Kept full rendering and YouTube publishing behind release gates.

## v0.1 — Initial studio foundation

- Added Studio Director and 11 specialist agent roles.
- Added content package generation, demo mode, local Ollama interface, and Blender preview scene.
