# TerraMind Studio — Publication Security & Approval Integrity (`docs/PUBLICATION_SECURITY.md`)

**Modules:** `core/approval_integrity.py`, `production/water/site.py`, `publishing/manager.py`  
**Verification Suite:** `tests/test_phase1_publication_security.py`, `tests/test_publishing_manager.py`, `tests/test_evidence_integrity_audit.py`, `tests/test_screening_room_review.py`

## 1. Remediated Phase 0 Critical Defects

### Defect A — Canonical Approval Filename Unification (`approvals.json`)
- **Prior Vulnerability:** `production/water/site.py` wrote `approvals.json` (plural), whereas `publishing/manager.py` checked `approval.json` (singular), silently skipping `film_sha256` verification and file/DB conflict checks.
- **Remediation:** Unified all persistence and validation inside `core/approval_integrity.py` (`CANONICAL_APPROVAL_FILENAME = "approvals.json"`). Every approval entry receives an `approval_id`, `job_id`, `expires_at` (30-day TTL), `film_sha256`, `actual_film_sha256`, `production_report_sha256`, and `artifact_hashes` across all QA/evidence artifacts, persisted atomically via `atomic_write_json()`. Legacy `approval.json` is still rejected on conflict or hash mismatch if present.

### Defect B — Strict Latest-Decision-Wins Policy (No `any()` Override)
- **Prior Vulnerability:** `site.py` checked `any(entry.get("gate") == "creative_review" and entry.get("decision") == "APPROVED" ...)`, allowing `publication` approval even after a newer `creative_review` `REJECTED` decision.
- **Remediation:** Both `site.py:record_approval()` and `PublishingManager.get_publication_approval()` / `validate_publication_eligibility()` call `get_latest_gate_decisions()`. A newer `REJECTED` decision on `creative_review` or `publication` immediately blocks both publication approval (`HTTP 409`) and dispatch (`HTTP 403`).

## 2. Fail-Closed 10-Point Publication Gate (`validate_publication_eligibility`)
`PublishingManager` independently refuses publication (raising `ApprovalRequiredError`) unless **all 10** checks pass:
1. Human `reviewer` identity is non-empty and not in `FORBIDDEN_AUTOMATED_REVIEWERS` (`bot`, `system`, `auto`, `agent`, etc. — also enforced at API write boundary in `site.py`).
2. Latest DB `publication` decision == `APPROVED` AND latest DB `creative_review` decision (if present) == `APPROVED`.
3. Canonical `approvals.json` exists (fails closed if missing), parses cleanly, matches `job_id`, matches `approval_id`, has valid `expires_at` (`now <= expires_at`), and `film_sha256` + `production_report_sha256` + `artifact_hashes` match current files on disk.
4. `technical_qa.json` exists, parses cleanly, `status == "PASSED"`, and `duration_seconds <= 90.00s`.
5. `creative_qa.json` exists, parses cleanly, and `status == "PASSED"`.
6. `semantic_qa.json` exists, parses cleanly, `blocking_defect_count == 0`, and status is not failed/blocked.
7. `03_fact_check.json` exists, parses cleanly, and neither `verdict` nor `evidence_gate_status` is failed/blocked.
8. `production_report.json` exists, matches `job_id`, `technical_qa_status == "PASSED"`, `creative_qa_status == "PASSED"`, duration `<= 90.00s`, and `film_sha256` equals `film.mp4` SHA-256.
9. `film.mp4` exists and is non-empty.
10. Thread-safe `self._lock` serialization in `PublishingManager.dispatch_publications()` guarantees repeated and concurrent dispatch requests produce strictly one publication job (`auto_publish_allowed = False` remains enforced everywhere).

## 3. Verified Negative & Concurrency Test Coverage
All 14 failure/edge cases in `tests/test_phase1_publication_security.py` passed (`0` failures): no approval, malformed JSON, wrong `job_id`, wrong `film_sha256`, modified `film.mp4`, modified `production_report.json`, missing/failed `technical_qa.json`, failed `03_fact_check.json`, missing/blocking `semantic_qa.json`, creative rejection after earlier approval, expired approval, automated reviewer strings, repeated dispatch, and 4-thread concurrent dispatch.
