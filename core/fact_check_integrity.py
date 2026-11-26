"""Fact-Check Integrity, Structured Claim Extraction & Source Identity Verification (Part C).

Enforces strict scientific verification without fabricating claims, DOIs, or verdicts:
  - Structured claim extraction with explicit `CLAIM_EXTRACTION_FAILED` gate when factual text yields 0 claims.
  - Independent source identity verification (`IDENTITY_VERIFIED` | `IDENTITY_MISMATCH` | `IDENTITY_UNVERIFIED`).
  - Strict evidence-to-claim matching (`VERIFIED` | `PARTIALLY_VERIFIED` | `UNVERIFIED` | `CONTRADICTED` | `NEEDS_HUMAN_REVIEW`).
  - Fail-closed zero-evidence behavior (never forces PASS on 0 claims or unverified sources).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

# Canonical claim verification statuses (Part C.11)
VERIFICATION_VERIFIED = "VERIFIED"
VERIFICATION_PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
VERIFICATION_UNVERIFIED = "UNVERIFIED"
VERIFICATION_CONTRADICTED = "CONTRADICTED"
VERIFICATION_NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"

# Canonical source identity statuses (Part C.9)
IDENTITY_VERIFIED = "IDENTITY_VERIFIED"
IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
IDENTITY_UNVERIFIED = "IDENTITY_UNVERIFIED"

_DOI_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)$", re.IGNORECASE)

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "your",
    "does", "what", "when", "where", "which", "about", "there", "their",
    "they", "them", "then", "than", "have", "been", "were", "will", "would",
    "could", "should", "just", "more", "most", "some", "such", "only", "very",
})

_FACTUAL_VERB_MARKERS = (
    "is ", "are ", "was ", "were ", "reacts", "forms", "causes", "transfers",
    "contains", "outlast", "corrode", "dissolves", "crystallizes", "heats",
    "cools", "moves", "carries", "creates", "produces", "absorbs", "releases",
    "strengthens", "reduces", "increases", "measured", "built", "discovered",
)


def _norm_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", str(text or "").lower()) if w not in _STOPWORDS}


def normalize_doi(raw: str | None) -> str | None:
    """Return canonical bare DOI (`10.xxxx/...`) or None if syntax is invalid."""
    if not raw:
        return None
    m = _DOI_RE.match(str(raw).strip())
    return m.group(1).lower() if m else None


# ---------------------------------------------------------------------------
# 1. Source Identity Verification (Part C.9)
# ---------------------------------------------------------------------------
def verify_source_identity(
    source: dict[str, Any],
    *,
    independent_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify source bibliographic identity against DOI syntax and independent metadata.

    Never fabricates DOIs or metadata. Rejects mismatched metadata as `IDENTITY_MISMATCH`
    and flags missing independent confirmation as `IDENTITY_UNVERIFIED`.
    """
    source_id = str(source.get("source_id") or source.get("doi") or "unknown")
    raw_doi = str(source.get("doi") or "").strip()
    norm_doi = normalize_doi(raw_doi) if raw_doi else None
    title = str(source.get("title") or "").strip()
    year = source.get("publication_year")
    authors = source.get("authors") or []
    journal = str(source.get("journal") or source.get("institution") or "").strip()
    abstract = str(source.get("abstract") or "").strip()
    url = str(source.get("source_url") or source.get("url") or source.get("oa_url") or "").strip()

    mismatches: list[str] = []
    if raw_doi and norm_doi is None:
        mismatches.append(f"Invalid DOI format: '{raw_doi}'")
    if not title:
        mismatches.append("Missing required source title")

    if mismatches:
        return {
            "source_id": source_id,
            "normalized_doi": norm_doi,
            "status": IDENTITY_MISMATCH,
            "can_support_claims": False,
            "mismatches": mismatches,
            "human_review_required": True,
        }

    if independent_record is None:
        return {
            "source_id": source_id,
            "normalized_doi": norm_doi,
            "status": IDENTITY_UNVERIFIED,
            "can_support_claims": False,
            "mismatches": [],
            "reason": "No independent Crossref/OpenAlex/publisher metadata record supplied to confirm identity.",
            "human_review_required": True,
        }

    # Cross-check independent metadata record (title, DOI, year)
    ind_doi = normalize_doi(str(independent_record.get("doi") or ""))
    if norm_doi and ind_doi and norm_doi != ind_doi:
        mismatches.append(f"DOI mismatch: claimed '{norm_doi}' vs independent '{ind_doi}'")

    ind_title = str(independent_record.get("title") or "").strip()
    if ind_title:
        t_a, t_b = _norm_tokens(title), _norm_tokens(ind_title)
        sim = (len(t_a & t_b) / max(1, len(t_a | t_b))) if (t_a and t_b) else 0.0
        if sim < 0.45:
            mismatches.append(f"Title mismatch (overlap={sim:.2f}): claimed '{title[:60]}' vs independent '{ind_title[:60]}'")

    ind_year = independent_record.get("publication_year")
    if year and ind_year:
        try:
            if abs(int(year) - int(ind_year)) > 1:
                mismatches.append(f"Publication year mismatch: claimed {year} vs independent {ind_year}")
        except (TypeError, ValueError):
            pass

    if mismatches:
        return {
            "source_id": source_id,
            "normalized_doi": norm_doi,
            "status": IDENTITY_MISMATCH,
            "can_support_claims": False,
            "mismatches": mismatches,
            "human_review_required": True,
        }

    return {
        "source_id": source_id,
        "normalized_doi": norm_doi,
        "status": IDENTITY_VERIFIED,
        "can_support_claims": True,
        "mismatches": [],
        "has_abstract": bool(abstract),
        "has_authors": bool(authors),
        "has_journal": bool(journal),
        "has_url": bool(url),
        "human_review_required": False,
    }


# ---------------------------------------------------------------------------
# 2. Structured Claim Extraction (Part C.10)
# ---------------------------------------------------------------------------
@dataclass
class ExtractedClaim:
    claim_id: str
    exact_claim: str
    script_location: str
    factual_category: str
    supporting_source_ids: list[str] = field(default_factory=list)
    verification_status: str = VERIFICATION_UNVERIFIED
    evidence_excerpt: str = ""
    source_identity_status: str = IDENTITY_UNVERIFIED

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _classify_factual_category(sentence: str) -> str:
    low = sentence.lower()
    if any(k in low for k in ("percent", "%", "years", "meters", "kilometers", "degrees", "tons", "million")):
        return "quantitative_measurement"
    if any(k in low for k in ("roman", "century", "ancient", "empire", "historical", "discovered")):
        return "historical_engineering"
    if any(k in low for k in ("reacts", "chemical", "mineral", "calcium", "lime", "seawater", "steel", "corrode", "heat", "current", "pressure")):
        return "physical_or_chemical_mechanism"
    return "scientific_statement"


def extract_structured_claims(
    *,
    script_scenes: list[dict[str, Any]] | list[str] | None = None,
    narration: str = "",
    existing_claims: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Extract structured factual claims from script scenes or narration.

    Fail-closed rule (Part C.10):
      If the script contains factual declarative statements yet extraction yields 0 claims,
      returns `status = "CLAIM_EXTRACTION_FAILED"` (NEVER `PASS`, NEVER fabricates claims!).
    """
    claims: list[ExtractedClaim] = []
    seen_norm: set[str] = set()

    # 1. Preserve valid structured claims if already supplied
    for idx, item in enumerate(existing_claims or [], start=1):
        txt = str(item.get("exact_claim") or item.get("claim") or "").strip() if isinstance(item, dict) else str(item).strip()
        if not txt or txt.endswith("?"):
            continue
        # Reject meta-commentary masquerading as a claim (e.g. Roman Concrete "No supplied candidate sources...")
        if txt.lower().startswith(("no supplied candidate sources", "insufficient evidence", "no verified source")):
            continue
        norm = " ".join(txt.lower().split())
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        claims.append(ExtractedClaim(
            claim_id=f"claim_{len(claims) + 1:03d}",
            exact_claim=txt,
            script_location=str(item.get("script_location") or "research_summary") if isinstance(item, dict) else "research_summary",
            factual_category=_classify_factual_category(txt),
            supporting_source_ids=list(item.get("supporting_source_ids") or item.get("evidence_source_ids") or []) if isinstance(item, dict) else [],
        ))

    # 2. Extract factual declarative sentences from script scenes / narration
    scene_texts: list[tuple[str, str]] = []
    if script_scenes:
        for i, sc in enumerate(script_scenes, start=1):
            t = str(sc.get("narration") or sc.get("text") or "").strip() if isinstance(sc, dict) else str(sc).strip()
            if t:
                scene_texts.append((f"scene_{i:02d}", t))
    elif narration.strip():
        scene_texts.append(("narration", narration.strip()))

    factual_sentences_present = False
    for loc, txt in scene_texts:
        for sent in re.split(r"(?<=[.!?])\s+", txt):
            s = sent.strip()
            if not s or s.endswith("?") or len(s.split()) < 6:
                continue
            low = s.lower()
            if any(m in low for m in _FACTUAL_VERB_MARKERS):
                factual_sentences_present = True
                norm = " ".join(low.split())
                if norm not in seen_norm:
                    seen_norm.add(norm)
                    claims.append(ExtractedClaim(
                        claim_id=f"claim_{len(claims) + 1:03d}",
                        exact_claim=s,
                        script_location=loc,
                        factual_category=_classify_factual_category(s),
                    ))

    if not claims:
        if factual_sentences_present or (existing_claims is not None and (len(existing_claims) > 0 or narration or script_scenes)):
            return {
                "status": "CLAIM_EXTRACTION_FAILED",
                "claim_count": 0,
                "claims": [],
                "reason": "Script/research contains factual content but 0 verifiable claims were extracted; fact-check cannot PASS.",
            }
        return {
            "status": "NO_FACTUAL_CLAIMS_DETECTED",
            "claim_count": 0,
            "claims": [],
            "reason": "No declarative factual statements found in input text.",
        }

    return {
        "status": "EXTRACTED",
        "claim_count": len(claims),
        "claims": [c.to_dict() for c in claims],
        "reason": f"Extracted {len(claims)} structured factual claim(s).",
    }


# ---------------------------------------------------------------------------
# 3. Strict Evidence Matching (Part C.11)
# ---------------------------------------------------------------------------
_CONTRADICTION_MARKERS = ("contradicts", "disproves", "refutes", "false that", "not true that", "contrary to")


def match_claim_to_evidence(
    claim: dict[str, Any],
    verified_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Match one structured claim strictly against IDENTITY_VERIFIED sources with abstracts.

    Topical similarity alone is NOT direct proof: requires substantial proposition-term
    overlap in a verified source's abstract/excerpt.
    """
    claim_text = str(claim.get("exact_claim") or claim.get("claim") or "").strip()
    claim_tok = _norm_tokens(claim_text)

    eligible_sources = [
        s for s in verified_sources
        if s.get("identity_status") == IDENTITY_VERIFIED and str(s.get("abstract") or "").strip()
    ]
    if not eligible_sources:
        return {
            **claim,
            "supporting_source_ids": [],
            "verification_status": VERIFICATION_UNVERIFIED,
            "evidence_excerpt": "",
            "source_identity_status": IDENTITY_UNVERIFIED,
            "reason": "Zero IDENTITY_VERIFIED sources with abstracts available.",
        }

    best_overlap = 0.0
    best_src: dict[str, Any] | None = None
    best_excerpt = ""
    contradicted = False

    for src in eligible_sources:
        abstract = str(src.get("abstract") or "").strip()
        abs_low = abstract.lower()
        abs_tok = _norm_tokens(abstract)
        overlap = len(claim_tok & abs_tok) / max(1, len(claim_tok))
        if overlap > best_overlap:
            best_overlap = overlap
            best_src = src
            best_excerpt = abstract[:280]
            if any(cm in abs_low for cm in _CONTRADICTION_MARKERS) and overlap >= 0.35:
                contradicted = True

    sid = str(best_src.get("source_id") or "") if best_src else ""
    if contradicted:
        status = VERIFICATION_CONTRADICTED
        reason = f"Verified source '{sid}' contains explicit contradiction markers for this claim."
    elif best_overlap >= 0.55:
        status = VERIFICATION_VERIFIED
        reason = f"Direct abstract proposition overlap ({best_overlap:.2f}) in verified source '{sid}'."
    elif best_overlap >= 0.32:
        status = VERIFICATION_PARTIALLY_VERIFIED
        reason = f"Partial abstract support ({best_overlap:.2f}) in verified source '{sid}'; qualification recommended."
    elif best_overlap >= 0.18:
        status = VERIFICATION_NEEDS_HUMAN_REVIEW
        reason = f"Topical overlap only ({best_overlap:.2f}) in '{sid}'; abstract does not directly substantiate full claim."
    else:
        status = VERIFICATION_UNVERIFIED
        reason = f"Insufficient direct evidence in verified abstracts (max overlap={best_overlap:.2f})."

    return {
        **claim,
        "supporting_source_ids": [sid] if (sid and status in (VERIFICATION_VERIFIED, VERIFICATION_PARTIALLY_VERIFIED)) else [],
        "verification_status": status,
        "evidence_excerpt": best_excerpt if status != VERIFICATION_UNVERIFIED else "",
        "source_identity_status": IDENTITY_VERIFIED if best_src else IDENTITY_UNVERIFIED,
        "evidence_overlap_score": round(best_overlap, 4),
        "reason": reason,
    }


def evaluate_episode_fact_check(
    *,
    claims_result: dict[str, Any],
    verified_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate strict fact-check verdict. Never forces PASS on 0 claims or 0 verified evidence."""
    if claims_result.get("status") == "CLAIM_EXTRACTION_FAILED" or int(claims_result.get("claim_count") or 0) == 0:
        return {
            "status": "FACT_CHECK_FAILED",
            "verdict": "CLAIM_EXTRACTION_FAILED" if claims_result.get("status") == "CLAIM_EXTRACTION_FAILED" else "INSUFFICIENT_EVIDENCE",
            "claim_count": 0,
            "verified_count": 0,
            "partially_verified_count": 0,
            "unverified_count": 0,
            "contradicted_count": 0,
            "needs_human_review_count": 0,
            "assessments": [],
            "reason": claims_result.get("reason") or "Zero claims available for fact-checking.",
        }

    assessments = [match_claim_to_evidence(c, verified_sources) for c in (claims_result.get("claims") or [])]
    v_cnt = sum(1 for a in assessments if a["verification_status"] == VERIFICATION_VERIFIED)
    pv_cnt = sum(1 for a in assessments if a["verification_status"] == VERIFICATION_PARTIALLY_VERIFIED)
    uv_cnt = sum(1 for a in assessments if a["verification_status"] == VERIFICATION_UNVERIFIED)
    ct_cnt = sum(1 for a in assessments if a["verification_status"] == VERIFICATION_CONTRADICTED)
    hr_cnt = sum(1 for a in assessments if a["verification_status"] == VERIFICATION_NEEDS_HUMAN_REVIEW)

    if ct_cnt > 0:
        status, verdict = "FACT_CHECK_FAILED", "CONTRADICTED_BLOCKED"
    elif (v_cnt + pv_cnt) == 0:
        status, verdict = "FACT_CHECK_FAILED", "INSUFFICIENT_EVIDENCE"
    elif uv_cnt > 0 or hr_cnt > 0:
        status, verdict = "NEEDS_HUMAN_REVIEW", "PARTIALLY_SUPPORTED_REVIEW_REQUIRED"
    else:
        status, verdict = "PASSED", "VERIFIED"

    return {
        "status": status,
        "verdict": verdict,
        "claim_count": len(assessments),
        "verified_count": v_cnt,
        "partially_verified_count": pv_cnt,
        "unverified_count": uv_cnt,
        "contradicted_count": ct_cnt,
        "needs_human_review_count": hr_cnt,
        "assessments": assessments,
    }
