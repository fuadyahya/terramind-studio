"""Canonical shared evidence model for Researcher -> Fact Checker -> Scriptwriter.

Design invariants:
  1. Single source of truth for claim verification states:
       VERIFIED | PARTIALLY_VERIFIED | UNRESOLVED | CONTRADICTED | NOT_REQUIRED
  2. Strict separation between:
       - `evidence_gate_status`: whether evidence is sufficient for scriptwriting
         (PASSED_VERIFIED | PASSED_WITH_QUALIFICATIONS | INSUFFICIENT_EVIDENCE | CONTRADICTED_BLOCKED)
       - `publication_approval_status`: whether human publication review is needed/cleared
         (PENDING_HUMAN_REVIEW | HUMAN_SOURCE_REVIEW_REQUIRED | BLOCKED_EVIDENCE)
  3. Fail-closed honesty:
       - An UNRESOLVED or unsourced claim can NEVER be silently promoted to VERIFIED.
       - Zero usable claims is ALWAYS INSUFFICIENT_EVIDENCE (never a passing gate).
       - CONTRADICTED claims are always blocked from script assertions.
"""
from __future__ import annotations

from typing import Any

# Canonical claim-level verification statuses
STATUS_VERIFIED = "VERIFIED"
STATUS_PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
STATUS_UNRESOLVED = "UNRESOLVED"
STATUS_CONTRADICTED = "CONTRADICTED"
STATUS_NOT_REQUIRED = "NOT_REQUIRED"

CANONICAL_VERIFICATION_STATUSES: frozenset[str] = frozenset({
    STATUS_VERIFIED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_UNRESOLVED,
    STATUS_CONTRADICTED,
    STATUS_NOT_REQUIRED,
})

# Separate stage-level evidence gate statuses (controls Researcher/FactChecker -> Scriptwriter)
GATE_PASSED_VERIFIED = "PASSED_VERIFIED"
GATE_PASSED_WITH_QUALIFICATIONS = "PASSED_WITH_QUALIFICATIONS"
GATE_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
GATE_CONTRADICTED_BLOCKED = "CONTRADICTED_BLOCKED"

PASSING_EVIDENCE_GATES: frozenset[str] = frozenset({
    GATE_PASSED_VERIFIED,
    GATE_PASSED_WITH_QUALIFICATIONS,
})

# Separate publication approval statuses (controls human release review — never auto-publishes)
PUB_PENDING_HUMAN_REVIEW = "PENDING_HUMAN_REVIEW"
PUB_HUMAN_SOURCE_REVIEW_REQUIRED = "HUMAN_SOURCE_REVIEW_REQUIRED"
PUB_BLOCKED_EVIDENCE = "BLOCKED_EVIDENCE"

# Structured failure categories for diagnostics and Screening Room UI
FAILURE_NONE = "NONE"
FAILURE_SOURCE_RETRIEVAL = "SOURCE_RETRIEVAL_FAILURE"
FAILURE_SCHEMA_VALIDATION = "SCHEMA_VALIDATION_FAILURE"
FAILURE_UNSUPPORTED_CLAIM = "UNSUPPORTED_CLAIM"
FAILURE_CONTRADICTORY_EVIDENCE = "CONTRADICTORY_EVIDENCE"
FAILURE_FACT_CHECKER_REJECTION = "FACT_CHECKER_REJECTION"


def _source_url(source: dict[str, Any]) -> str | None:
    url = str(source.get("source_url") or source.get("landing_page") or "").strip()
    if url:
        return url
    doi = str(source.get("doi") or "").strip()
    if doi:
        return f"https://doi.org/{doi}"
    return None


def _index_sources(research: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = research.get("scholarly_sources")
    if not isinstance(raw, list):
        return {}
    indexed: dict[str, dict[str, Any]] = {}
    for item in raw:
        if isinstance(item, dict):
            sid = str(item.get("source_id") or "").strip()
            if sid:
                indexed[sid] = item
    return indexed


def _infer_claim_type(claim_item: dict[str, Any]) -> str:
    explicit = str(claim_item.get("claim_type") or "").strip().lower()
    if explicit in {"factual", "contextual", "causal", "framing"}:
        return explicit
    rclass = str(claim_item.get("research_classification") or "").upper().strip()
    if rclass == "CONTEXTUAL":
        return "contextual"
    text = str(claim_item.get("claim") or claim_item.get("claim_text") or "").lower()
    if any(cue in text for cue in ("because ", "causes ", "caused by", "due to ", "results in", "leads to", "bends ")):
        return "causal"
    return "factual"


def _norm_claim_key(text: Any) -> str:
    """Case-insensitive, whitespace-collapsed key for reliable cross-stage claim matching."""
    return " ".join(str(text or "").strip().lower().split())


def _normalize_id_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        val = raw.strip()
        return [val] if val else []
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def normalize_claim_record(item: Any, *, index: int = 1) -> dict[str, Any] | None:
    """Normalize string-form or dict-form claims into one consistent structured contract.

    Shared by Researcher, Fact Checker, Canonical Evidence, and Scriptwriter so
    string-form claims are never silently dropped during stage handoffs.
    """
    if isinstance(item, str):
        text = " ".join(item.strip().split())
        if not text:
            return None
        return {
            "claim_id": f"clm_{index:02d}",
            "claim": text,
            "claim_text": text,
            "claim_type": _infer_claim_type({"claim": text}),
            "research_classification": "UNCLASSIFIED",
            "evidence_source_ids": [],
            "direct_evidence_source_ids": [],
            "contextual_evidence_source_ids": [],
            "verification_status": STATUS_UNRESOLVED,
            "safe_wording": "",
            "limitations": [],
        }
    if not isinstance(item, dict):
        return None

    text = " ".join(str(item.get("claim") or item.get("claim_text") or "").strip().split())
    if not text:
        return None

    rec = dict(item)
    rclass = str(rec.get("research_classification") or "UNCLASSIFIED").upper().strip()
    if rclass not in {"EVIDENCE_BACKED", "CONTEXTUAL", "UNRESOLVED", "UNCLASSIFIED"}:
        rclass = "UNCLASSIFIED"

    direct_ids = _normalize_id_list(rec.get("direct_evidence_source_ids"))
    context_ids = _normalize_id_list(rec.get("contextual_evidence_source_ids"))
    primary_ids = _normalize_id_list(rec.get("primary_source_id"))
    all_ids = _normalize_id_list(rec.get("evidence_source_ids"))
    for sid in direct_ids + context_ids + primary_ids:
        if sid not in all_ids:
            all_ids.append(sid)

    raw_status = str(rec.get("verification_status") or "").upper().strip()
    vstatus = raw_status if raw_status in CANONICAL_VERIFICATION_STATUSES else STATUS_UNRESOLVED

    raw_lims = rec.get("limitations")
    limitations = [str(x).strip() for x in raw_lims if str(x).strip()] if isinstance(raw_lims, list) else []

    rec["claim_id"] = str(rec.get("claim_id") or f"clm_{index:02d}").strip()
    rec["claim"] = text
    rec["claim_text"] = text
    rec["claim_type"] = _infer_claim_type(rec)
    rec["research_classification"] = rclass
    rec["evidence_source_ids"] = all_ids
    rec["direct_evidence_source_ids"] = direct_ids
    rec["contextual_evidence_source_ids"] = context_ids
    rec["verification_status"] = vstatus
    rec["safe_wording"] = str(rec.get("safe_wording") or "").strip()
    rec["limitations"] = limitations
    return rec


def _collect_source_identity_map(
    res: dict[str, Any],
    fc: dict[str, Any],
    sources_by_id: dict[str, dict[str, Any]],
) -> dict[str, str]:
    """Build conservative per-source identity verification status map.

    IDENTITY_MISMATCH from any source record or verification report takes strict precedence.
    """
    status_map: dict[str, str] = {}

    def _apply(sid: str, raw_st: Any) -> None:
        if not sid:
            return
        st = str(raw_st or "").upper().strip()
        if not st:
            return
        if status_map.get(sid) == "IDENTITY_MISMATCH":
            return
        if st == "IDENTITY_MISMATCH":
            status_map[sid] = "IDENTITY_MISMATCH"
        elif st in {"IDENTITY_VERIFIED", "VERIFIED"}:
            status_map[sid] = "IDENTITY_VERIFIED"
        elif sid not in status_map:
            status_map[sid] = st

    for sid, src in sources_by_id.items():
        _apply(sid, src.get("identity_verification_status"))

    for container in (res, fc):
        reports = container.get("source_verification_reports")
        if not isinstance(reports, list):
            continue
        for rep in reports:
            if not isinstance(rep, dict):
                continue
            sid = str(rep.get("source_id") or "").strip()
            ident = rep.get("identity_verification")
            st = ident.get("status") if isinstance(ident, dict) else rep.get("identity_verification_status")
            _apply(sid, st)

    return status_map


def build_canonical_claims(
    research: dict[str, Any] | None,
    fact_check: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build deterministic canonical claim records from Researcher + Fact Checker artifacts.

    Hard invariants:
      - Never promotes an UNRESOLVED or unsourced claim to VERIFIED.
      - Never accepts an IDENTITY_MISMATCH source as supporting evidence.
      - Never grants STATUS_VERIFIED unless at least one valid supporting source
        has confirmed IDENTITY_VERIFIED status (when scholarly sources exist).
      - Normalizes both string-form and dict-form claims without silent drops.
    """
    res = research if isinstance(research, dict) else {}
    fc = fact_check if isinstance(fact_check, dict) else {}

    sources_by_id = _index_sources(res)
    identity_by_sid = _collect_source_identity_map(res, fc, sources_by_id)

    fc_claims_by_key: dict[str, dict[str, Any]] = {}
    for item in (fc.get("claim_assessments") or []):
        if isinstance(item, dict):
            txt = str(item.get("claim") or "").strip()
            key = _norm_claim_key(txt)
            if key:
                fc_claims_by_key[key] = item

    ev_by_claim_key: dict[str, list[dict[str, Any]]] = {}
    for item in (fc.get("evidence_assessments") or []):
        if isinstance(item, dict):
            txt = str(item.get("claim") or "").strip()
            key = _norm_claim_key(txt)
            if key:
                ev_by_claim_key.setdefault(key, []).append(item)

    coverage_by_claim_key: dict[str, dict[str, Any]] = {}
    for cov in (res.get("candidate_coverage") or []):
        if isinstance(cov, dict):
            txt = str(cov.get("claim") or "").strip()
            key = _norm_claim_key(txt)
            if key:
                coverage_by_claim_key[key] = cov

    raw_claims = res.get("key_claims")
    if not isinstance(raw_claims, list):
        raw_claims = []

    # Deduplicate by normalized claim text while merging source IDs across duplicates
    ordered_by_key: dict[str, dict[str, Any]] = {}
    ordered_keys: list[str] = []

    def _merge_input(norm_rec: dict[str, Any]) -> None:
        key = _norm_claim_key(norm_rec["claim_text"])
        if not key:
            return
        if key not in ordered_by_key:
            ordered_by_key[key] = dict(norm_rec)
            ordered_keys.append(key)
        else:
            existing = ordered_by_key[key]
            for fld in ("evidence_source_ids", "direct_evidence_source_ids", "contextual_evidence_source_ids"):
                merged = list(existing.get(fld) or [])
                for sid in (norm_rec.get(fld) or []):
                    if sid not in merged:
                        merged.append(sid)
                existing[fld] = merged
            if existing.get("research_classification") in ("", "UNCLASSIFIED") and norm_rec.get("research_classification") not in ("", "UNCLASSIFIED"):
                existing["research_classification"] = norm_rec["research_classification"]

    for idx, item in enumerate(raw_claims, start=1):
        norm = normalize_claim_record(item, index=idx)
        if norm is not None:
            _merge_input(norm)

    # Include any Fact Checker assessed claims that did not appear in research.key_claims
    for key, fc_item in fc_claims_by_key.items():
        if key not in ordered_by_key:
            txt = " ".join(str(fc_item.get("claim") or "").strip().split())
            norm = normalize_claim_record({
                "claim": txt,
                "research_classification": fc_item.get("research_classification") or "UNCLASSIFIED",
                "evidence_source_ids": fc_item.get("evidence_source_ids") or [],
                "direct_evidence_source_ids": fc_item.get("direct_evidence_source_ids") or [],
                "contextual_evidence_source_ids": fc_item.get("contextual_evidence_source_ids") or [],
            }, index=len(ordered_keys) + 1)
            if norm is not None:
                _merge_input(norm)

    canonical: list[dict[str, Any]] = []
    for idx, key in enumerate(ordered_keys, start=1):
        raw = ordered_by_key[key]
        claim_text = raw["claim_text"]
        claim_id = str(raw.get("claim_id") or f"clm_{idx:02d}")
        claim_type = _infer_claim_type(raw)
        rclass = str(raw.get("research_classification") or "").upper().strip()
        fc_item = fc_claims_by_key.get(key)
        fc_assessment = str(fc_item.get("assessment") or "").upper().strip() if fc_item else ""
        fc_reason = str(fc_item.get("reason") or "").strip() if fc_item else ""
        safe_wording = str(fc_item.get("safe_wording") or raw.get("safe_wording") or "").strip() if fc_item else str(raw.get("safe_wording") or "").strip()
        cov = coverage_by_claim_key.get(key) or {}
        ev_items = ev_by_claim_key.get(key, [])

        # Gather candidate linked source IDs
        raw_sids: list[str] = []
        for field in ("direct_evidence_source_ids", "contextual_evidence_source_ids", "evidence_source_ids", "primary_source_id"):
            for sid in _normalize_id_list(raw.get(field)):
                if sid not in raw_sids:
                    raw_sids.append(sid)
        for ev in ev_items:
            s = str(ev.get("source_id") or "").strip()
            if s and s not in raw_sids:
                raw_sids.append(s)

        # Keep only sources that genuinely exist when scholarly_sources is populated
        if sources_by_id:
            existing_sids = [sid for sid in raw_sids if sid in sources_by_id]
        else:
            existing_sids = list(raw_sids)

        # Hard invariant (Issue A): IDENTITY_MISMATCH sources are NEVER accepted as supporting evidence
        mismatched_sids = [sid for sid in existing_sids if identity_by_sid.get(sid) == "IDENTITY_MISMATCH"]
        valid_sids = [sid for sid in existing_sids if identity_by_sid.get(sid) != "IDENTITY_MISMATCH"]
        valid_sid_set = set(valid_sids)

        source_urls: list[str] = []
        supporting_evidence: list[dict[str, Any]] = []
        ev_by_sid = {str(e.get("source_id") or "").strip(): e for e in ev_items}
        for sid in valid_sids:
            src = sources_by_id.get(sid) or {}
            url = _source_url(src)
            if url and url not in source_urls:
                source_urls.append(url)
            ev = ev_by_sid.get(sid) or {}
            supporting_evidence.append({
                "source_id": sid,
                "title": str(src.get("title") or ev.get("source_title") or "").strip(),
                "doi": str(src.get("doi") or ev.get("source_doi") or "").strip(),
                "source_url": url,
                "identity_verification_status": identity_by_sid.get(sid, "IDENTITY_UNVERIFIED"),
                "classification": str(ev.get("classification") or ("DIRECT" if sid in (raw.get("direct_evidence_source_ids") or []) else "CONTEXTUAL")).upper(),
                "evidence_scope": str(ev.get("evidence_scope") or "").upper(),
                "reason": str(ev.get("reason") or raw.get("evidence_basis") or "").strip(),
            })

        # Preserve direct single source_url ONLY if no scholarly_sources catalog exists and no mismatch occurred
        if not source_urls and not sources_by_id and not mismatched_sids and raw.get("source_url"):
            source_urls.append(str(raw["source_url"]).strip())

        limitations: list[str] = []
        if mismatched_sids:
            limitations.append(
                f"Excluded {len(mismatched_sids)} source(s) with IDENTITY_MISMATCH: {', '.join(mismatched_sids[:4])}."
            )

        # Only evaluate SUPPORTS from valid, non-mismatched sources!
        valid_ev_items = [
            e for e in ev_items
            if (not sources_by_id or str(e.get("source_id") or "").strip() in valid_sid_set)
            and identity_by_sid.get(str(e.get("source_id") or "").strip()) != "IDENTITY_MISMATCH"
        ]
        has_contradicting_ev = any(
            str(e.get("classification") or "").upper() == "CONTRADICTS"
            for e in valid_ev_items
        )
        supporting_ev_sids = [
            str(e.get("source_id") or "").strip()
            for e in valid_ev_items
            if str(e.get("classification") or "").upper() == "SUPPORTS"
        ]
        has_supporting_ev = bool(supporting_ev_sids)
        # Identity-verified supporting sources (required to award STATUS_VERIFIED!)
        verified_id_sids = [sid for sid in valid_sids if identity_by_sid.get(sid) == "IDENTITY_VERIFIED"]
        has_identity_verified_support = (
            any(identity_by_sid.get(sid) == "IDENTITY_VERIFIED" for sid in supporting_ev_sids)
            if supporting_ev_sids
            else bool(verified_id_sids)
        )

        has_direct_ids = any(sid in valid_sid_set for sid in (raw.get("direct_evidence_source_ids") or [])) if sources_by_id else bool(raw.get("direct_evidence_source_ids"))
        has_context_ids = any(sid in valid_sid_set for sid in (raw.get("contextual_evidence_source_ids") or [])) if sources_by_id else bool(raw.get("contextual_evidence_source_ids"))
        cov_status = str(cov.get("candidate_coverage_status") or "").upper()

        # Deterministic, fail-closed canonical status resolution
        if claim_type == "framing":
            verification_status = STATUS_NOT_REQUIRED
            confidence = 1.0
        elif fc_assessment == "INACCURATE" or has_contradicting_ev:
            verification_status = STATUS_CONTRADICTED
            confidence = 0.0
            limitations.append("Claim was flagged as inaccurate or contradicted by evidence.")
        elif rclass == "UNRESOLVED":
            verification_status = STATUS_UNRESOLVED
            confidence = 0.0
            limitations.append("Researcher classified claim as UNRESOLVED with no verified scholarly support.")
        elif fc_assessment == "UNCERTAIN":
            verification_status = STATUS_UNRESOLVED
            confidence = 0.15
            limitations.append("Fact Checker marked claim UNCERTAIN.")
        elif fc_assessment == "NEEDS_QUALIFICATION":
            if safe_wording:
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.65 if (has_supporting_ev or valid_sids) else 0.55
                limitations.append("Requires Fact Checker approved safe wording / explicit qualification.")
            else:
                verification_status = STATUS_UNRESOLVED
                confidence = 0.2
                limitations.append("Requires qualification but no approved safe_wording was supplied.")
        elif fc_assessment == "ACCURATE":
            if mismatched_sids and not valid_sids:
                verification_status = STATUS_UNRESOLVED
                confidence = 0.1
                limitations.append("All linked sources failed identity verification (IDENTITY_MISMATCH).")
            elif has_supporting_ev and cov_status == "COVERED":
                if not sources_by_id or has_identity_verified_support:
                    verification_status = STATUS_VERIFIED
                    confidence = 0.92
                else:
                    verification_status = STATUS_PARTIALLY_VERIFIED
                    confidence = 0.72
                    limitations.append("Supporting source identity is not IDENTITY_VERIFIED; capped at PARTIALLY_VERIFIED.")
            elif rclass == "EVIDENCE_BACKED" and valid_sids:
                if has_supporting_ev and (not sources_by_id or has_identity_verified_support):
                    verification_status = STATUS_VERIFIED
                    confidence = 0.88
                elif has_supporting_ev:
                    verification_status = STATUS_PARTIALLY_VERIFIED
                    confidence = 0.70
                    limitations.append("Supporting source identity is not IDENTITY_VERIFIED; capped at PARTIALLY_VERIFIED.")
                else:
                    verification_status = STATUS_PARTIALLY_VERIFIED
                    confidence = 0.72
                    limitations.append("Claim marked ACCURATE with scholarly candidate links; human source review recommended.")
            elif rclass == "CONTEXTUAL" and valid_sids:
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.68
                limitations.append("Backed by contextual scholarly sources rather than direct primary experiment proof.")
            elif valid_sids:
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.65
                limitations.append("Claim marked ACCURATE with linked sources; requires human source review.")
            elif not sources_by_id and not rclass and not mismatched_sids:
                # Minimal unit-test fixture where Fact Checker directly evaluated a claim without Researcher sources
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.6
                limitations.append("Claim assessed ACCURATE without linked source list; human source review required.")
            else:
                verification_status = STATUS_UNRESOLVED
                confidence = 0.2
                limitations.append("No valid scholarly sources linked to claim.")
        else:
            # Pre-Fact-Checker (Researcher stage only) or unassessed claim
            if mismatched_sids and not valid_sids:
                verification_status = STATUS_UNRESOLVED
                confidence = 0.0
                limitations.append("All linked sources failed identity verification (IDENTITY_MISMATCH).")
            elif rclass == "EVIDENCE_BACKED" and (valid_sids or has_direct_ids):
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.6
                limitations.append("Provisional researcher evidence backing — pending Fact Checker verification.")
            elif rclass == "CONTEXTUAL" and (valid_sids or has_context_ids):
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.5
                limitations.append("Contextual scholarly backing only — pending Fact Checker verification.")
            elif not fc and source_urls:
                verification_status = STATUS_PARTIALLY_VERIFIED
                confidence = 0.45
                limitations.append("Provisional claim with source URL — pending Fact Checker verification.")
            else:
                verification_status = STATUS_UNRESOLVED
                confidence = 0.0
                limitations.append("Claim has not been verified against supporting scholarly evidence.")

        # Annotate abstract-only / unverified identity limitations honestly
        if valid_sids and sources_by_id:
            all_abstract_only = all(
                not str(sources_by_id[sid].get("full_text") or "").strip()
                for sid in valid_sids
                if sid in sources_by_id
            )
            if all_abstract_only and verification_status in (STATUS_VERIFIED, STATUS_PARTIALLY_VERIFIED):
                limitations.append("Supported via scholarly abstract metadata (open-access full text unavailable).")
            any_unverified_id = any(
                identity_by_sid.get(sid) != "IDENTITY_VERIFIED"
                for sid in valid_sids
                if sid in sources_by_id
            )
            if any_unverified_id and verification_status in (STATUS_VERIFIED, STATUS_PARTIALLY_VERIFIED):
                limitations.append("One or more linked sources await human identity confirmation.")

        notes = fc_reason or str(raw.get("evidence_basis") or "").strip()
        if not notes and verification_status == STATUS_UNRESOLVED:
            notes = "No verified supporting evidence linked to this claim."

        canonical.append({
            "claim_id": claim_id,
            "claim_text": claim_text,
            "claim_type": claim_type,
            "source_ids": valid_sids,
            "excluded_mismatch_source_ids": mismatched_sids,
            "source_urls": source_urls,
            "supporting_evidence": supporting_evidence,
            "verification_status": verification_status,
            "fact_checker_notes": notes,
            "safe_wording": safe_wording,
            "confidence": round(confidence, 2),
            "limitations": limitations,
            "research_classification": rclass or "UNCLASSIFIED",
            "fact_checker_assessment": fc_assessment or "UNASSESSED",
        })

    return canonical


def evaluate_evidence_gate(
    research: dict[str, Any] | None,
    fact_check: dict[str, Any] | None,
) -> dict[str, Any]:
    """Evaluate separate `evidence_gate_status` vs `publication_approval_status`.

    Returns complete structured diagnostics for pipeline orchestration, bounded
    recovery, and transparent Screening Room failure reporting.
    """
    res = research if isinstance(research, dict) else {}
    fc = fact_check if isinstance(fact_check, dict) else {}

    canonical_claims = build_canonical_claims(res, fc)
    verified = [c for c in canonical_claims if c["verification_status"] == STATUS_VERIFIED]
    partially_verified = [c for c in canonical_claims if c["verification_status"] == STATUS_PARTIALLY_VERIFIED]
    unresolved = [c for c in canonical_claims if c["verification_status"] == STATUS_UNRESOLVED]
    contradicted = [c for c in canonical_claims if c["verification_status"] == STATUS_CONTRADICTED]
    usable = verified + partially_verified

    fc_verdict = str(fc.get("verdict") or "").upper().strip()
    fc_insufficient = bool(fc.get("insufficient_evidence"))
    source_review_required = bool(fc.get("source_review_required", True))
    search_status = str(res.get("scholarly_search_status") or "").upper().strip()
    sources = res.get("scholarly_sources") or []
    sources_count = len(sources) if isinstance(sources, list) else 0

    affected_claims = [c["claim_text"] for c in (contradicted + unresolved)]
    missing_evidence: list[str] = []
    failure_category = FAILURE_NONE
    recommended_action = "Proceed to Scriptwriter using only VERIFIED and qualified PARTIALLY_VERIFIED claims."

    # Check hard rejection / contradiction first
    if contradicted or fc_verdict == "NEEDS_REVISION":
        evidence_gate_status = GATE_CONTRADICTED_BLOCKED
        publication_approval_status = PUB_BLOCKED_EVIDENCE
        if contradicted:
            failure_category = FAILURE_CONTRADICTORY_EVIDENCE
            missing_evidence.append(
                f"{len(contradicted)} claim(s) were contradicted or marked INACCURATE by Fact Checker."
            )
            recommended_action = (
                "Remove contradicted claims, refine claims to verified physical mechanisms, "
                "or re-run targeted scholarly verification."
            )
        else:
            failure_category = FAILURE_FACT_CHECKER_REJECTION
            missing_evidence.append(
                "Fact Checker returned NEEDS_REVISION (e.g., claim needing qualification lacks safe_wording)."
            )
            recommended_action = (
                "Supply verified safe_wording for qualified claims or narrow unsupported claims."
            )
    elif fc_insufficient or len(usable) == 0:
        evidence_gate_status = GATE_INSUFFICIENT_EVIDENCE
        publication_approval_status = PUB_BLOCKED_EVIDENCE
        if search_status in {"FAILED", "NO_RELEVANT_SOURCES"} or sources_count == 0:
            failure_category = FAILURE_SOURCE_RETRIEVAL
            missing_evidence.append(
                f"Scholarly retrieval yielded {sources_count} relevant source(s) (status={search_status or 'UNKNOWN'})."
            )
            recommended_action = (
                "Run targeted mechanism-specific scholarly retrieval (domain physics/concept queries) "
                "and re-verify claims before scriptwriting."
            )
        else:
            failure_category = FAILURE_UNSUPPORTED_CLAIM
            missing_evidence.append(
                f"{sources_count} source(s) were retrieved, but 0 of {len(canonical_claims)} claim(s) "
                "achieved VERIFIED or PARTIALLY_VERIFIED support."
            )
            recommended_action = (
                "Re-query with focused scientific mechanism keywords and regenerate claims grounded "
                "directly in high-relevance scholarly abstracts."
            )
    else:
        # At least one usable VERIFIED or PARTIALLY_VERIFIED claim exists!
        if fc_verdict == "PASS_WITH_SOURCES" and len(verified) >= 1 and not source_review_required:
            evidence_gate_status = GATE_PASSED_VERIFIED
            publication_approval_status = PUB_PENDING_HUMAN_REVIEW
        elif fc_verdict == "PASS_WITH_SOURCES" and len(verified) >= 1:
            evidence_gate_status = GATE_PASSED_VERIFIED
            publication_approval_status = PUB_HUMAN_SOURCE_REVIEW_REQUIRED
        else:
            evidence_gate_status = GATE_PASSED_WITH_QUALIFICATIONS
            publication_approval_status = (
                PUB_HUMAN_SOURCE_REVIEW_REQUIRED
                if source_review_required
                else PUB_PENDING_HUMAN_REVIEW
            )

    return {
        "evidence_gate_status": evidence_gate_status,
        "evidence_gate_passed": evidence_gate_status in PASSING_EVIDENCE_GATES,
        "publication_approval_status": publication_approval_status,
        "fact_checker_verdict": fc_verdict or "UNASSESSED",
        "source_review_required": source_review_required,
        "total_claims": len(canonical_claims),
        "usable_claim_count": len(usable),
        "verified_count": len(verified),
        "partially_verified_count": len(partially_verified),
        "unresolved_count": len(unresolved),
        "contradicted_count": len(contradicted),
        "scholarly_source_count": sources_count,
        "failure_category": failure_category,
        "affected_claims": affected_claims,
        "missing_evidence": missing_evidence,
        "recommended_recovery_action": recommended_action,
        "canonical_claims": canonical_claims,
    }


def classify_research_warnings(research: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return explicit, actionable warning codes instead of opaque 'WARNING' labels."""
    res = research if isinstance(research, dict) else {}
    warnings: list[dict[str, Any]] = []

    sources = res.get("scholarly_sources") or []
    if not isinstance(sources, list):
        sources = []
    claims = res.get("key_claims") or []
    if not isinstance(claims, list):
        claims = []
    dropped_candidates = res.get("dropped_candidates") or []
    dropped_claims = res.get("dropped_claims") or []
    provider_errors = res.get("research_provider_errors") or {}
    split_claims = res.get("split_claims") or []

    if provider_errors:
        warnings.append({
            "code": "SOURCE_RETRIEVAL_TIMEOUT",
            "severity": "warning",
            "summary": f"{len(provider_errors)} scholarly provider(s) reported errors or timeouts.",
            "details": dict(provider_errors),
        })

    if dropped_candidates:
        warnings.append({
            "code": "OFF_TOPIC_CANDIDATES_FILTERED",
            "severity": "info",
            "summary": f"{len(dropped_candidates)} off-topic candidate(s) were filtered before claim generation.",
            "details": {"dropped_count": len(dropped_candidates)},
        })

    if len(sources) == 0:
        warnings.append({
            "code": "MISSING_SECONDARY_SOURCE",
            "severity": "error",
            "summary": "Zero relevant scholarly sources survived domain relevance filtering.",
            "details": {"scholarly_source_count": 0},
        })
    elif len(sources) < 2:
        warnings.append({
            "code": "MISSING_SECONDARY_SOURCE",
            "severity": "warning",
            "summary": "Only one relevant scholarly source was retrieved; secondary corroborating source missing.",
            "details": {"scholarly_source_count": len(sources)},
        })

    incomplete_meta = [
        str(s.get("source_id") or s.get("title") or "unknown")
        for s in sources
        if isinstance(s, dict) and (
            not str(s.get("abstract") or "").strip()
            or not str(s.get("doi") or "").strip()
            or str(s.get("identity_verification_status") or "") != "IDENTITY_VERIFIED"
        )
    ]
    if incomplete_meta:
        warnings.append({
            "code": "INCOMPLETE_SOURCE_METADATA",
            "severity": "warning",
            "summary": f"{len(incomplete_meta)} source(s) have incomplete DOI/abstract metadata or unverified identity.",
            "details": {"source_ids": incomplete_meta[:8]},
        })

    distinct_evidence_sources: set[str] = set()
    contextual_or_unresolved = 0
    for c in claims:
        if not isinstance(c, dict):
            continue
        for sid in (c.get("evidence_source_ids") or []):
            if sid:
                distinct_evidence_sources.add(str(sid))
        rclass = str(c.get("research_classification") or "").upper()
        if rclass in {"CONTEXTUAL", "UNRESOLVED"}:
            contextual_or_unresolved += 1

    if len(claims) >= 2 and len(distinct_evidence_sources) == 1:
        warnings.append({
            "code": "INSUFFICIENT_EVIDENCE_DIVERSITY",
            "severity": "warning",
            "summary": "All supported claims rely on a single scholarly source.",
            "details": {"distinct_source_ids": sorted(distinct_evidence_sources)},
        })

    if contextual_or_unresolved > 0:
        warnings.append({
            "code": "PARTIALLY_SUPPORTED_CLAIM",
            "severity": "warning",
            "summary": f"{contextual_or_unresolved} of {len(claims)} claim(s) are contextual-only or unresolved.",
            "details": {"partially_supported_count": contextual_or_unresolved, "total_claims": len(claims)},
        })

    if len(dropped_claims) >= 2 or len(split_claims) >= 2:
        warnings.append({
            "code": "TOPIC_SCOPE_TOO_BROAD",
            "severity": "warning",
            "summary": "Multiple compound or off-topic claims were detected; topic angle may be overly broad.",
            "details": {
                "dropped_claims_count": len(dropped_claims),
                "split_claims_count": len(split_claims),
            },
        })

    return warnings
