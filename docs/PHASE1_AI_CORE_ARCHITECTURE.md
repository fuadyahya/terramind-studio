# TerraMind — Phase 1 AI Core Architecture & Provider Operating Guide

**Last Updated:** 2026-11-22  
**Baseline:** `TerraMind-ScreeningRoom-v1.2.0` (verified via `MANIFEST.sha256`, preserved untouched)  
**Scope:** Core AI architecture, explicit multi-provider selection, agent contracts & provenance, scholarly evidence integrity, and live validation procedures.

---

## 1. Architecture Map

```text
TOPIC + PILLAR
  │
  ▼
[00 Studio Director / StudioManager]     (agents/director.py)         -> 00_studio_brief.json
  │  topic-locked via core/director.py:_lock_manager_brief
  ▼
[01 Trend Scout]                         (agents/trend_scout.py)      -> 01_idea.json
  │
  ▼
[02 Researcher + Evidence Relevance]     (agents/researcher.py)       -> 02_research.json
  │  ├── integrations/research_engine.py    (OpenAlex + Crossref, bounded retry/Retry-After)
  │  ├── integrations/source_verifier.py    (Crossref DOI publication identity check)
  │  ├── integrations/full_text_retriever.py (Open-access PDF/text extraction)
  │  └── Semantic Relevance Gate + Compound Claim Splitter + Provision Classification
  ▼
[03 Fact Checker (Two-Evaluator Gate)]   (agents/fact_checker.py)     -> 03_fact_check.json
  │  ├── CLAIM_PROMPT (scientific claim accuracy + safe_wording)
  │  └── EVIDENCE_PROMPT (source-claim pair SUPPORTS / CONTRADICTS / INSUFFICIENT)
  │  FAIL-CLOSED: blocks unsupported/contradicted/unqualified claims
  ▼
[04 Scriptwriter]                        (agents/scriptwriter.py)     -> 04_script.json + narration.txt
  │  ├── _ensure_usable_evidence (refuses to invent narration if all claims UNRESOLVED)
  │  ├── _ensure_qualification_safe_wordings (verbatim qualified wording guard)
  │  └── Bounded single-shot truncation recovery across Ollama, Gemini, and Deploy
  ▼
[05 Creative Director]                   (agents/creative_director.py)-> 05_storyboard.json
  │  6 scenes, verbatim narration restoration, V2.1 subject/motif discipline
  ▼
[06–11 Downstream Production & QA]
  ├── 06 Animator / 07 Voice Director / 08 Editor / 09 Quality Controller
  ├── 10 SEO & Publisher (metadata only — auto_publish_enabled=false)
  ├── 11 Growth Analyst
  └── Screening Room Pipeline (production/water/pipeline.py + site.py)
```

### Cross-Cutting Core Modules

| Module | Responsibility |
|---|---|
| `core/llm.py` | Centralized provider selection (`resolve_llm_selection`), `GeminiClient`, `DeployClient`, `OllamaClient`, `MockLLMClient`, `HybridLLMClient`, unified `TruncatedResponseError` hierarchy, credential redaction, structured logging, `list_models()`, and `check_health()`. |
| `core/director.py` | 12-agent orchestrator (`StudioDirector`), topic locking, SQLite execution logging, bounded 1-revision handoff loop, and per-stage provenance persistence in `handoff_validation.json`. |
| `core/handoff_validator.py` | Deterministic contract validator across all 12 agent stages (topic overlap, claim-source traceability, safe wording, unresolved-claim guard, schema completeness). |
| `core/production_readiness.py` | Pre-flight dependency gate (active provider policy, credentials, binaries, network reachability, writable storage) enforced before any job directory or DB row is created. |
| `core/production_record.py` | Artifact-derived `provenance.json` builder and single-rule `classify_record()` (`LIVE` vs `DEMO`) with provider-consistency enforcement. |
| `core/doctor.py` | Operator environment diagnostic CLI (`python studio.py doctor [--production]`). |
| `core/utils.py` | Config loading, word count, numeric coercion, and hardened `parse_json_response()` (handles plain JSON, embedded Markdown fences, and trailing commentary with braces). |

### Evidence Analyst Architecture Note

Evidence analysis is implemented as an integrated two-stage capability rather than a redundant standalone agent:
1. **Candidate filtering & semantic relevance assessment** inside `agents/researcher.py` (`SEMANTIC_RELEVANCE_PROMPT`, domain lexicon gate, `SourceVerifier` identity verification, `FullTextRetriever`).
2. **Evidence-claim support assessment & claim accounting** inside `agents/fact_checker.py` (`EVIDENCE_PROMPT` + `CLAIM_PROMPT` dual-evaluator architecture).

---

## 2. Explicit Multi-Provider LLM Configuration

TerraMind supports three explicitly selectable real LLM providers with **zero silent switching** (`llm.allow_fallback = false` in `config/settings.json`):

| Priority / Role | Provider ID | Auth / Endpoint | Default Model(s) |
|---|---|---|---|
| **Preferred Cloud Option** | `gemini` | `GEMINI_API_KEY` → `https://generativelanguage.googleapis.com/v1beta` | `gemini-3.8-flash` (standard), `gemini-3.5-flash-lite` (lite) |
| **Selectable Cloud Alternative** | `deploy` | `DEPLOY_API_KEY` → `https://api-cdn.deploy.com/api/v1` | `deepseek-ai/deepseek-v4.1-flash-1017` |
| **Selectable Local Option** | `ollama` | Local daemon → `http://127.0.0.1:11434` (no key) | `qwen2.5:3b` (override via `OLLAMA_MODEL`) |

### Provider Selection Precedence

1. **Explicit environment override (highest precedence):**
   ```bash
   export TERRAMIND_LLM_PROVIDER=gemini   # or deploy | ollama
   ```
   (`LLM_PROVIDER` is also accepted as an alias.)
2. **Configuration file (`config/settings.json`):**
   - `llm.provider: "hybrid"` + `llm.primary: "gemini"` (default) → Gemini API Free Tier.
   - `llm.provider: "gemini"` / `"deploy"` / `"ollama"` → explicitly pins that provider (never overridden by `llm.primary`).
   - Unknown `provider` or `primary` values raise `LLMError` immediately (fail-closed).
3. **No silent fallback:**
   - `llm.allow_fallback` is `false` in production. Missing credentials, rate limits (HTTP 429), or outages fail loudly with structured error categories (`configuration`, `authentication`, `permission`, `rate_limit`, `model_not_found`, `truncated`, `safety_blocked`, `network`, `service_unavailable`).

### Environment Variables (Never Commit Secrets)

```bash
# Option 1: Gemini API Free Tier (default preferred cloud)
export GEMINI_API_KEY="your-gemini-key"
# Optional model overrides (verify active IDs first with --list-models):
export GEMINI_MODEL="gemini-3.8-flash"
export GEMINI_LITE_MODEL="gemini-3.5-flash-lite"

# Option 2: DeepSeek via Deploy Models (explicit alternative)
export TERRAMIND_LLM_PROVIDER=deploy
export DEPLOY_API_KEY="your-deploy-key"
export DEPLOY_MODEL="deepseek-ai/deepseek-v4.1-flash-1017"

# Option 3: Local Ollama (explicit local option)
export TERRAMIND_LLM_PROVIDER=ollama
export OLLAMA_BASE_URL="http://127.0.0.1:11434"
export OLLAMA_MODEL="qwen2.5:3b"
```

---

## 3. Verification & Live Validation Commands

All commands run from the workspace root with the virtual environment activated:

```bash
# 1. Environment & provider policy check
.venv/bin/python studio.py doctor

# 2. Provider health & live structured-JSON smoke tests
.venv/bin/python scripts/llm_smoke.py --provider ollama --list-models
.venv/bin/python scripts/llm_smoke.py --provider gemini --list-models     # requires GEMINI_API_KEY
.venv/bin/python scripts/llm_smoke.py --provider deploy --list-models     # requires DEPLOY_API_KEY

# 3. Live scholarly research retrieval probe (OpenAlex + Crossref)
.venv/bin/python scripts/live_research_probe.py --topic "Why Is Space Silent?"

# 4. Live multi-agent research + fact-check + handoff gate probe
TERRAMIND_LLM_PROVIDER=ollama .venv/bin/python scripts/live_research_probe.py \
    --topic "Why Is Space Silent?" --with-llm

# 5. Full automated test suite
.venv/bin/python -m pytest tests/ -q
```
