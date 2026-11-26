# TerraMind Studio — Agent Contracts & Failure Taxonomy (`docs/AGENT_CONTRACTS.md`)

**Module:** `core/agent_contract.py`  
**Enforcement Hook:** `production/water/pipeline.py:_execute_agent()`

## 1. Active Canonical Agent Registry (`CANONICAL_AGENT_CONTRACTS`)

| Agent | Version | Capability | Required Input Keys | Required Output (Any-Of) | Timeout | Retry Limit | Primary Provider | Local Fallback | Checkpoint Stage |
|---|---|---|---|---|---|---|---|---|---|
| `StudioManager` | 1.1 | `production_brief` | `topic`, `pillar` | `production_goal`, `creative_principle`, `audience`, `angle` | 60s | 3 | `gemini` | Yes (Ollama) | `00_studio_brief` |
| `TrendScout` | 1.1 | `topic_framing` | `topic`, `pillar` | `topic`, `working_title`, `hook`, `angle` | 60s | 3 | `gemini` | Yes (Ollama) | `01_idea` |
| `Researcher` | 2.0 | `scholarly_retrieval_and_claim_mapping` | `topic` | `key_claims`, `scholarly_sources`, `research_question`, `key_facts` | 180s | 3 | `gemini+openalex+crossref` | Yes (Ollama, no citation fabrication) | `02_research` |
| `FactChecker` | 2.0 | `claim_and_evidence_verification` | `research` | `verdict`, `claim_assessments`, `evidence_gate_status` | 120s | 3 | `gemini+deterministic_gate` | Yes (Ollama + deterministic integrity) | `03_fact_check` |
| `Scriptwriter` | 1.5 | `narration_scriptwriting` | `topic`, `research` | `scenes`, `narration`, `title`, `hook` | 120s | 3 | `gemini` | Yes (Ollama) | `04_script_agent` |
| `CreativeDirector` | 2.0 | `storyboarding_and_scene_graph` | `topic`, `script` | `scenes`, `visual_style`, `storyboard`, `shots` | 120s | 3 | `gemini+asset_intelligence` | Yes (Ollama) | `05_storyboard_agent` |
| `VoiceDirector` | 1.2 | `narration_pacing_and_tts` | `topic`, `script` | `voice_profile`, `delivery_map`, `pacing_notes`, `scenes`, `pacing`, `tone` | 180s | 2 | `gemini+pocket_tts` | Yes (Ollama + CPU Pocket TTS) | `06_voice_plan` |

## 2. Legacy Agents (Used Only in `core/director.py`)
- `Animator` (`agents/animator.py`), `VideoEditor` (`agents/editor.py`), `QualityController` (`agents/quality_controller.py`), `Publisher` (`agents/publisher.py` — draft-only), `GrowthAnalyst` (`agents/analyst.py`). Replaced in canonical `ScreeningRoomPipeline` by deterministic rendering (`render.py`), deterministic QA (`technical_qa.py`, `creative_qa.py`, `semantic_qa.py`), and `PublishingManager`.

## 3. Output Schema Boundary
- Every live agent output passes BOTH `HandoffValidator.validate()` AND `validate_agent_output(stage_key, output)` before reaching downstream stages.
- Invalid or empty outputs raise `ProductionError(..., error_type="SchemaValidationError")` and never silently propagate.

## 4. 10-Category Failure Taxonomy (`FAILURE_TAXONOMY`)

| Failure Class | Auto-Retry? | Operator Status | Triggers / Examples |
|---|---|---|---|
| `TRANSIENT_NETWORK` | **YES** | `PROVIDER_UNAVAILABLE` | Timeouts, connection resets, DNS errors, transient DB lock |
| `RATE_LIMIT` | **YES** (or immediate failover on daily quota) | `PROVIDER_UNAVAILABLE` | HTTP 429 (`limit: 20` daily quota, RPM/TPM rate limit) |
| `PROVIDER_UNAVAILABLE` | **YES** | `PROVIDER_UNAVAILABLE` | HTTP 502/503/504, circuit breaker open |
| `AUTH_FAILURE` | **NO** | `PRODUCTION_PAUSED` | HTTP 401/403, missing/invalid API key |
| `INVALID_RESPONSE` | **NO** | `PRODUCTION_FAILED` | Unparseable JSON, empty model output |
| `SCHEMA_VALIDATION_FAILURE` | **NO** | `PRODUCTION_FAILED` | Missing required contract keys / handoff failure |
| `LOCAL_INFERENCE_FAILURE` | **NO** | `PROVIDER_UNAVAILABLE` | Ollama daemon crashed or model load error |
| `OUT_OF_MEMORY` | **NO** | `PRODUCTION_FAILED` | WSL2 7.7 GiB OOM / memory allocation error |
| `RENDERING_FAILURE` | **NO** | `PRODUCTION_FAILED` | FFmpeg/Pocket TTS/Duration gate error |
| `PERMANENT_CONTENT_OR_EVIDENCE_FAILURE` | **NO** | `EVIDENCE_INSUFFICIENT` / `QA_FAILED` | Zero claims, insufficient evidence, contradiction, QA failure |
