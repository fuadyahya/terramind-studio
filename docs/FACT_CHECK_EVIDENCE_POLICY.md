# TerraMind Studio — Fact-Check & Evidence Governance Policy (`docs/FACT_CHECK_EVIDENCE_POLICY.md`)

**Modules:** `core/fact_check_integrity.py`, `agents/fact_checker.py`, `core/evidence.py`, `production/water/pipeline.py`

## 1. Live Pipeline Integration
Previously, `core/fact_check_integrity.py` existed as an isolated module with 0 runtime callers. In Phase 1:
- `agents/fact_checker.py:FactChecker.execute()` now invokes `audit_fact_check_integrity(research, output, pillar=...)` on every live fact-check execution.
- Results are persisted directly into `03_fact_check.json` under `fact_check_integrity` and `evidence_contract_records`.
- **Fail-Closed Guarantee:** Whenever `integrity["claim_count"] == 0`, `FactChecker` enforces `evidence_gate_passed = False`, `insufficient_evidence = True`, and `evidence_gate_status = "INSUFFICIENT_EVIDENCE"`. Zero claims can never pass.

## 2. Canonical Evidence Contract (`build_evidence_contract_records`)
Every assessed claim emits a standardized record containing:
1. `claim_id`
2. `claim_text`
3. `source_title`
4. `source_url`
5. `author_or_organization`
6. `publication_date`
7. `doi`
8. `retrieved_timestamp`
9. `verification_status` (`VERIFIED`, `PARTIALLY_VERIFIED`, `UNVERIFIED`, `CONTRADICTED`, `NEEDS_HUMAN_REVIEW`)
10. `supporting_passage`
11. `contradictory_evidence`
12. `confidence` (`HIGH`, `MEDIUM`, `LOW`)
13. `reviewer_decision` (`PENDING_HUMAN_REVIEW`, human-updated)
14. `narrative_classification` (`SCIENTIFIC_STATEMENT`, `VERIFIED_HISTORICAL_FACT`, `TRADITIONAL_ACCOUNT_OR_FOLKLORE`, `FICTIONAL_RECONSTRUCTION`)

## 3. Source Count Reconciliation
To resolve the discrepancy observed in the Roman Concrete audit (where DB reported `37` cumulative retrieved entries vs `17` final deduplicated sources in `02_research.json`), `production/water/pipeline.py` now tracks and persists both `deduplicated_source_count` and `cumulative_source_count` in `evidence_recovery.json` and stage telemetry.

## 4. History & Story Content Epistemology
For `history` and `story` topics (`classify_narrative_epistemology`):
- Traditional accounts/legends (`folklore`, `myth`, `oral tradition`) are explicitly classified as `TRADITIONAL_ACCOUNT_OR_FOLKLORE`.
- Imagined/dramatized/dialogue elements are explicitly classified as `FICTIONAL_RECONSTRUCTION`.
- Unverified statements in History/Story runs are **prohibited** from receiving `VERIFIED_HISTORICAL_FACT`. Neither cloud nor local LLMs may fabricate citations or present disputed accounts as settled historical fact.
