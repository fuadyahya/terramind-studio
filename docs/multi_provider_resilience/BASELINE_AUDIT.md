# TerraMind Multi-Provider Resilience — Phase 0 Baseline & Audit

**Date:** 2026-11-25  
**Repository:** `/home/fuadyahya/terramind-phase1`  
**Active Branch:** `multi-provider-resilience` (branched from `959caba`)  
**Rollback Tag:** `pre-multi-provider-resilience` @ `959caba`  
**Prior Preserved Rollbacks:** `pre-ultimate-readiness` (`56ce1f5`), `pre-animation-upgrade` (`63bccf1`), `pre-post-production-quality` (`c417faf`), `phase2-final-refinement` (`3c44f26`, `main`)  
**V2.1 Golden Reference SHA-256:** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11` (verified unchanged)

---

## 1. Root Cause of Production Failure
- **Failed Stage:** `00 Studio Director — production brief` (`manager` agent)
- **Provider / Model:** Gemini (`gemini-3.8-flash`)
- **Error:** HTTP `503 UNAVAILABLE` (high demand)
- **Architectural Cause:**
  1. `core/llm.py` (`HybridLLMClient`) supported only `gemini`, `deploy`, and `ollama` — no `openai` or `groq` adapters, no ordered multi-provider failover chain (`OpenAI → Groq → Gemini → Ollama`), no per-provider circuit breaker, and no `Retry-After` + jitter retry engine.
  2. `config/settings.json` pinned `primary: "gemini"` and `allow_fallback: false`, causing any transient Gemini HTTP 503 to immediately abort the episode job without failover or persistent stage checkpointing into `WAITING_FOR_PROVIDER`.

## 2. Environment & Local Infrastructure Audit (Zero Secrets Logged)
- `.env` configured keys: `GEMINI_API_KEY=<SET>`, `YOUTUBE_CLIENT_ID=<SET>`, `YOUTUBE_CLIENT_SECRET=<SET>`.
- Missing cloud keys (to be documented clearly for operator configuration): `OPENAI_API_KEY` (not set), `GROQ_API_KEY` (not set).
- Local Ollama daemon: **ONLINE** at `http://127.0.0.1:11434` with model `qwen2.5:3b` (`1.9 GB`).
- Database: `database/terramind.db` (SQLite, `716 KB`) managed by `database/manager.py` & `database/schema.py`.
- Screening Room API: `production/water/site.py` already exposes `/api/providers`, `/api/episodes`, `/api/episodes/<job_id>/resume`, and `/api/production-readiness`.
