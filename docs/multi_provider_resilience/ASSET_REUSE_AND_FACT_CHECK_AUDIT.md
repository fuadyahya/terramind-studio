# TERRAMIND STUDIO — ASSET REUSE, VISUAL RELEVANCE & FACT-CHECK DATA FLOW AUDIT

**Branch:** `multi-provider-resilience`  
**Rollback Tag:** `pre-multi-provider-resilience` (`959caba`)  
**V2.1 Golden Reference SHA-256 (Verified Unchanged):** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11`  
**Human Review Status:** **`PENDING`** (no release tag created before human review)

---

## 1. Asset Reuse Audit (Part A)

### Existing Mechanism Audited Before Upgrade
- **`production/water/assets.py`:** Persisted per-job PNGs (`scene_01_plate.png`, `scene_01_art.png`) and `asset_manifest.json` (`asset_id`, `role`, `sha256`, `motif_family`), with no cross-episode classification, reuse counts, or semantic claim links.
- **`production/water/asset_library.py`:** Flat dictionaries (`ENVIRONMENT_ASSETS`, `SCIENTIFIC_OBJECTS`) matched primarily via keyword substrings, without distinguishing `RECURRING_CHARACTER` vs `REUSABLE_VISUAL_ASSET` vs `EPISODE_SPECIFIC_ASSET` vs `TRANSITION_ASSET`.
- **`production/water/semantic/asset_registry.py`:** Provided `SemanticAsset` and `GLOBAL_NEGATIVE_RULES` for single-episode semantic matching, but lacked persistent cross-episode `reuse_count`, `last_used`, `creation_job_id`, `source_episode`, and cross-episode duplicate classification.
- **`production/water/uniqueness.py`:** Audited within-episode perceptual collisions (`dHash`, `aHash`, spatial signature), but did not classify cross-episode reuse into legitimate vs unwanted/irrelevant categories.

### Upgraded Architecture (`core/asset_intelligence.py`)
- **4-Category Classification:** `RECURRING_CHARACTER`, `REUSABLE_VISUAL_ASSET`, `EPISODE_SPECIFIC_ASSET`, `TRANSITION_ASSET`.
- **17-Field Metadata (`AssetRecord` persisted in SQLite `asset_catalog` & `asset_usage_log`):** `asset_id`, `asset_type`, `title`, `description`, `semantic_tags`, `scientific_domain`, `related_topics`, `related_claims`, `visual_subject`, `visual_style`, `creation_job_id`, `source_episode`, `creation_timestamp`, `reuse_count`, `last_used`, `provenance`, `license_status` (+ `file_sha256`, hex `perceptual_hash`).
- **Cross-Episode Reuse Policy Enforced:**
  - `RECURRING_CHARACTER` (`char_aria_guide`): Allowed & consistent across Oceanography and Roman Engineering episodes.
  - `REUSABLE_VISUAL_ASSET`: Reused ONLY when `domains_compatible()` is true and 6-component score `>= 0.58`; increments `reuse_count` and logs `last_used`.
  - `EPISODE_SPECIFIC_ASSET`: Defaults to `GENERATE_NEW` unless score `>= 0.82` and unused in current episode.
  - `TRANSITION_ASSET`: Reused up to repetition cap.
- **Two-Domain Simulation Proof (`test_13`):** Oceanography episode registers & reuses `ocean_warm_current_map`; subsequent Roman Engineering episode (`"Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?"`) rejects all oceanography assets (`REJECT_IRRELEVANT`, `domain_compatible=False`) and triggers `GENERATE_NEW` for bespoke Roman concrete visuals while legitimately reusing `char_aria_guide`.

---

## 2. Visual Relevance Audit (Part B)

- **Narrative-to-Visual Specification (`SceneVisualSpec`):** Enforces explicit `narration_segment`, `factual_concept`, `visual_subject`, `visual_action`, `environment`, `camera_movement`, `composition`, `asset_selection`, and `expected_visual_message`.
- **6-Component Relevance Scoring (`score_visual_relevance`):** Combines `topic_relevance`, `narration_relevance`, `scientific_concept_relevance`, `scene_continuity`, `asset_similarity`, and `visual_diversity`, with hard domain-incompatibility cap (`<= 0.25`) and explicit rejection of generic 3-circle placeholder diagrams (`overall_score=0.12`, `REJECT_IRRELEVANT`).
- **Narration Alignment Guard (`evaluate_scene_narration_alignment`):** Detects warm-vs-cold ocean current polarity mismatches and generic placeholder fallbacks.
- **Cross-Episode Duplicate Detection (`detect_cross_episode_duplicates`):** Separates `LEGITIMATE_RECURRING_CHARACTER_REUSE`, `LEGITIMATE_BACKGROUND_REUSE`, `UNWANTED_VISUAL_REPETITION`, and `IRRELEVANT_CROSS_EPISODE_REUSE`.

---

## 3. Fact-Check Data Flow Audit (Part C — Roman Concrete Job)

### Audited Job: `20261126T021552Z_why-did-roman-concrete-outlast-modern-steel-reinforced-concr`
- **Observed Data Flow Breakdown:**
  1. **Attempt 1 (`02_research_original.json`):** 6 sources retrieved; LLM emitted 1 meta-commentary sentence (`"No supplied candidate sources provide direct chemical or structural evidence..."`) as `key_claims[0]`.
  2. **Attempt 2 & 3 (`evidence_recovery.json`):** 17 scholarly sources retrieved (`14` `IDENTITY_VERIFIED`, `2` `IDENTITY_UNVERIFIED`, `1` `IDENTITY_MISMATCH` `doi:10.18297/etd/3397`), but query narrowing appended historical keywords `(roman empire, republic, legion)` instead of materials-science terms, and LLM returned **`key_claims: []` (`0` claims)**.
  3. **Downstream Consequence:** `FactChecker` evaluated `0 of 0` claims (`INSUFFICIENT_EVIDENCE` / `NEEDS_HUMAN_SOURCE_REVIEW`) and stopped the job; however, the Screening Room dashboard previously displayed `technical_qa: PENDING`, `creative_qa: PENDING`, ambiguous `?` placeholders, and lacked structured diagnostics.

### Upgraded Integrity Controls (`core/fact_check_integrity.py` + `production/water/site.py`)
- **Independent Source Identity Verification (`verify_source_identity`):** Strict DOI syntax check + cross-check of title, DOI, and publication year against independent Crossref/OpenAlex/publisher records (`IDENTITY_VERIFIED` | `IDENTITY_MISMATCH` | `IDENTITY_UNVERIFIED`). Never fabricates DOIs or metadata.
- **Structured Claim Extraction (`extract_structured_claims`):** Rejects meta-commentary masquerading as claims; fails closed with **`CLAIM_EXTRACTION_FAILED`** whenever factual content yields `0` claims (never forces `PASS`).
- **Strict Evidence Matching (`match_claim_to_evidence` & `evaluate_episode_fact_check`):** Classifies claims into `VERIFIED`, `PARTIALLY_VERIFIED`, `UNVERIFIED`, `CONTRADICTED`, or `NEEDS_HUMAN_REVIEW` strictly against `IDENTITY_VERIFIED` abstracts; fails closed on zero verified evidence (`FACT_CHECK_FAILED`).
- **Dashboard 13-State Lifecycle & `NOT_RUN` Diagnostics (`production/water/site.py` + `index.html`):** Live verification against the real Roman Concrete job now accurately reports:
  - `lifecycle_state: "FACT_CHECK_FAILED"`
  - `stopped_at_stage: "fact_check"`
  - `technical_qa: "NOT_RUN"`, `creative_qa: "NOT_RUN"`, `creative_qa_status: "NOT_RUN"`
  - `film_sha256: ""`
  - `diagnostics: {stage: "fact_check", claim_count: 0, valid_source_count: 14, rejected_source_count: 3, recovery_attempts: 3, affected_artifact: "03_fact_check.json", next_recommended_action: "..."}`
