from __future__ import annotations

from typing import Any

from agents.base import BaseAgent
from core.evidence import (
    GATE_INSUFFICIENT_EVIDENCE,
    PUB_HUMAN_SOURCE_REVIEW_REQUIRED,
    evaluate_evidence_gate,
    normalize_claim_record,
)
from core.fact_check_integrity import audit_fact_check_integrity
from core.utils import parse_json_response


class FactChecker(BaseAgent):
    role = "Fact Checker"

    CLAIM_PROMPT = """You are a rigorous scientific claim evaluator.

Evaluate whether each scientific claim is accurate using established
scientific knowledge. Evaluate the claim itself, not its sources.

Choose exactly one assessment:

- ACCURATE:
  The claim is scientifically correct within its stated scope.
  Do not demand unnecessary precision or qualifications.

- INACCURATE:
  The central proposition is scientifically false or directly
  contradicts established scientific knowledge.
  A false statement is not merely incomplete.
  Example: "P-waves cannot travel through liquids."
  This is INACCURATE because P-waves can propagate through liquids.

- NEEDS_QUALIFICATION:
  The claim has a scientifically correct core but omits a material
  condition, boundary, or context that is necessary to make it precise.
  Example: "Water boils at 100 degrees Celsius."
  This needs qualification because pure water boils at approximately
  100 degrees Celsius at standard atmospheric pressure.

- UNCERTAIN:
  Use only when the scientific accuracy genuinely cannot be determined
  confidently from established knowledge.

DECISION RULES:
1. First identify the central scientific proposition.
2. If the central proposition is false, choose INACCURATE.
3. If the proposition is correct only under a specific material
   condition that is omitted, choose NEEDS_QUALIFICATION.
4. If the claim is correct as written, choose ACCURATE.
5. Reserve UNCERTAIN for genuine scientific uncertainty or insufficient
   knowledge. Do not use it merely because a claim needs qualification.
6. Do not confuse false claims with incomplete claims.
7. Do not invent hypothetical exceptions to reject correct claims.
8. Do not introduce unsupported scientific explanations.
9. For NEEDS_QUALIFICATION, safe_wording MUST contain one complete,
   corrected sentence that preserves the valid core of the original claim
   and explicitly adds the missing material context.
10. Never leave safe_wording empty for NEEDS_QUALIFICATION.
11. For INACCURATE, provide corrected safe wording only if a scientifically
    supported replacement can be stated confidently. Otherwise leave it empty
    and list the original claim under claims_that_must_not_be_used.
12. For ACCURATE, safe_wording may be an empty string.
13. Explain the scientific reasoning briefly and directly.
14. Do not evaluate source quality or source verification.

Return one JSON object:
{
  "claim_assessments": [
    {
      "claim": "original claim",
      "assessment": "ACCURATE | INACCURATE | NEEDS_QUALIFICATION | UNCERTAIN",
      "reason": "scientific explanation",
      "safe_wording": "corrected wording or empty string"
    }
  ],
  "issues": [],
  "claims_that_must_not_be_used": [],
  "safe_wording": []
}
Return JSON only."""

    EVIDENCE_PROMPT = """You are a rigorous scientific evidence evaluator.

Evaluate the relationship between each scientific claim and the
provided scholarly source material.

When full_text is present, use it as the primary material and use the
abstract as supplementary context. When full_text is absent, evaluate
using the abstract only. Do not imply that an abstract is a full paper.

Do not independently decide whether the claim is scientifically true.
Do not decide the final verdict.

Choose exactly one classification for every source-claim pair:

- SUPPORTS:
  The abstract provides relevant evidence for the claim, including
  evidence that supports a more precise or conditional version of it.

- CONTRADICTS:
  The abstract explicitly presents findings or statements that conflict
  with the central proposition of the claim.

- INSUFFICIENT:
  The abstract is missing, irrelevant, ambiguous, or does not provide
  enough information to establish support or contradiction.

IMPORTANT CONDITIONAL EVIDENCE RULE:
If an abstract explains that a claim is true under a specific condition,
classify it as SUPPORTS when that condition provides a valid,
scientifically meaningful version of the claim.

Example:
Claim: "Water boils at 100 degrees Celsius."
Abstract: "Pure water boils at approximately 100 degrees Celsius
at standard atmospheric pressure."

Correct classification: SUPPORTS.

Explain that the support applies under standard atmospheric pressure.
Do not classify it as INSUFFICIENT merely because the original claim
omitted that condition.

ADDITIONAL RULES:
1. Evaluate the actual abstract, not its title alone.
2. Do not invent evidence absent from the abstract.
3. Do not require an abstract to reproduce the exact wording of a claim.
4. A relevant conditional result can support a qualified claim.
5. If the abstract discusses the same topic but does not address
   the proposition, choose INSUFFICIENT.
6. If the abstract explicitly conflicts with the proposition,
   choose CONTRADICTS.
7. CONTRADICTS does not independently prove that the source is correct.
8. INSUFFICIENT does not mean the claim is false.
9. Distinguish full-text material from abstract-only material.
10. A retrieved PDF or extracted text is not automatically proof of a claim.
11. Explain the basis of the classification briefly.
12. Include title and DOI exactly as supplied.
13. Return the exact source_id from approved_claim_source_pairs.
    Never invent, modify, or omit a source_id.
14. Assess only explicitly approved claim-source pairs.
15. Include evidence_scope as DIRECT, CONTEXTUAL, or NOT_CLEAR.

Return one JSON object:
{
  "evidence_assessments": [
    {
      "claim": "exact claim from input",
      "source_id": "exact approved source_id",
      "source_title": "source title",
      "source_doi": "DOI or empty string",
      "classification": "SUPPORTS | CONTRADICTS | INSUFFICIENT",
      "evidence_scope": "DIRECT | CONTEXTUAL | NOT_CLEAR",
      "reason": "brief explanation"
    }
  ]
}
Return JSON only."""

    ALLOWED_CLAIM_ASSESSMENTS = {
        "ACCURATE", "INACCURATE",
        "NEEDS_QUALIFICATION", "UNCERTAIN"
    }

    ALLOWED_EVIDENCE_CLASSIFICATIONS = {
        "SUPPORTS", "CONTRADICTS", "INSUFFICIENT"
    }

    ALLOWED_VERDICTS = {
        "PASS_WITH_SOURCES",
        "NEEDS_REVISION",
        "NEEDS_HUMAN_SOURCE_REVIEW"
    }

    def _call_evaluator(self, prompt, payload):
        if self.llm is None:
            raise RuntimeError("Fact Checker LLM is not configured.")

        if hasattr(self.llm, "set_agent_context"):
            self.llm.set_agent_context(self.role)

        raw = self.llm.chat_json(prompt, payload)
        return parse_json_response(raw)

    @staticmethod
    def _extract_claims(research):
        raw = research.get("key_claims", research.get("claims", []))
        claims = []
        seen_keys = set()
        if not isinstance(raw, list):
            return claims

        for idx, item in enumerate(raw, start=1):
            record = normalize_claim_record(item, index=idx)
            if record is None:
                continue
            key = " ".join(record["claim"].lower().split())
            if key in seen_keys:
                continue
            seen_keys.add(key)

            # Unresolved items remain research questions, not factual claims.
            if record["research_classification"] != "UNRESOLVED":
                claims.append(record)
        return claims

    @staticmethod
    def _account_claims(research):
        """Count every research claim by classification, discarding nothing.

        UNRESOLVED items remain research questions rather than factual
        claims, but they are reported explicitly (with their text) instead
        of being silently dropped, so a downstream reader can tell "no
        claims existed" apart from "claims existed but none were eligible".
        """
        raw = research.get("key_claims", research.get("claims", []))
        if not isinstance(raw, list):
            raw = []

        counts = {
            "research_claim_count": 0,
            "evidence_backed_count": 0,
            "contextual_count": 0,
            "unresolved_count": 0,
            "unclassified_count": 0,
            "eligible_factual_claim_count": 0,
            "unresolved_claims_not_assessed": [],
        }

        for item in raw:
            if isinstance(item, str):
                text = item.strip()
                if not text:
                    continue
                counts["research_claim_count"] += 1
                counts["unclassified_count"] += 1
                counts["eligible_factual_claim_count"] += 1
                continue
            if not isinstance(item, dict):
                continue

            text = str(item.get("claim", "")).strip()
            if not text:
                continue

            counts["research_claim_count"] += 1
            classification = str(
                item.get("research_classification", "UNCLASSIFIED")
            ).upper().strip()

            if classification == "EVIDENCE_BACKED":
                counts["evidence_backed_count"] += 1
            elif classification == "CONTEXTUAL":
                counts["contextual_count"] += 1
            elif classification == "UNRESOLVED":
                counts["unresolved_count"] += 1
                counts["unresolved_claims_not_assessed"].append(text[:200])
            else:
                counts["unclassified_count"] += 1

            if classification != "UNRESOLVED":
                counts["eligible_factual_claim_count"] += 1

        return counts

    @staticmethod
    def _clean_sources(research):
        raw = research.get("scholarly_sources", [])
        sources = []
        if not isinstance(raw, list):
            return sources

        for item in raw:
            if not isinstance(item, dict):
                continue
            sources.append({
                "source_id": str(item.get("source_id", "")),
                "provider": str(item.get("provider", "")),
                "title": str(item.get("title", "")),
                "doi": str(item.get("doi", "")),
                "publication_year": item.get("publication_year"),
                "journal": str(item.get("journal", "")),
                "source_url": str(
                    item.get("source_url") or item.get("landing_page") or ""
                ),
                "abstract": str(item.get("abstract") or ""),
                "abstract_status": str(item.get("abstract_status", "")),
                "full_text": str(item.get("full_text") or ""),
                "full_text_retrieval_status": str(
                    item.get("full_text_retrieval_status", "")
                ),
                "full_text_download_status": str(
                    item.get("full_text_download_status", "")
                ),
                "text_extraction_status": str(
                    item.get("text_extraction_status", "")
                ),
                "full_text_length": item.get("full_text_length", 0),
                "retrieved_pdf_url": str(
                    item.get("retrieved_pdf_url") or ""
                ),
                "retrieval_status": str(item.get("retrieval_status", "")),
                "evidence_status": str(item.get("evidence_status", "")),
                "identity_verification_status": str(
                    item.get(
                        "identity_verification_status",
                        "IDENTITY_UNVERIFIED"
                    )
                )
            })
        return sources

    def _normalize_claims(self, raw, claims):
        if not isinstance(raw, list):
            raw = []

        by_claim = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            claim = str(item.get("claim", "")).strip()
            status = str(item.get("assessment", "")).upper().strip()
            if not claim:
                continue
            if status not in self.ALLOWED_CLAIM_ASSESSMENTS:
                status = "UNCERTAIN"
            source_claim = next(
                (candidate for candidate in claims if candidate["claim"] == claim),
                {},
            )
            by_claim[claim] = {
                "claim": claim,
                "assessment": status,
                "reason": str(item.get("reason", "")),
                "safe_wording": str(item.get("safe_wording", "")),
                "research_classification": source_claim.get(
                    "research_classification", "UNCLASSIFIED"
                ),
                "evidence_source_ids": source_claim.get(
                    "evidence_source_ids", []
                ),
                "direct_evidence_source_ids": source_claim.get(
                    "direct_evidence_source_ids", []
                ),
                "contextual_evidence_source_ids": source_claim.get(
                    "contextual_evidence_source_ids", []
                ),
            }

        return [
            by_claim.get(c["claim"], {
                "claim": c["claim"],
                "assessment": "UNCERTAIN",
                "reason": "No valid claim assessment returned.",
                "safe_wording": ""
            })
            for c in claims
        ]

    def _normalize_evidence(self, raw, allowed_pairs=None):
        """Keep only evidence assessments for explicitly approved pairs."""
        if not isinstance(raw, list):
            return []

        allowed_pairs = set(allowed_pairs or [])
        result = []

        for item in raw:
            if not isinstance(item, dict):
                continue

            claim = str(item.get("claim") or "").strip()
            source_id = str(item.get("source_id") or "").strip()

            # Without an explicit allowlist, reject all model-generated pairs.
            if not claim or not source_id:
                continue
            if (claim, source_id) not in allowed_pairs:
                continue

            classification = str(
                item.get("classification", "")
            ).upper().strip()

            if classification not in self.ALLOWED_EVIDENCE_CLASSIFICATIONS:
                classification = "INSUFFICIENT"

            result.append({
                "claim": claim,
                "source_id": source_id,
                "source_title": str(item.get("source_title", "")),
                "source_doi": str(item.get("source_doi", "")),
                "classification": classification,
                "evidence_scope": str(item.get("evidence_scope", "")).upper(),
                "reason": str(item.get("reason", ""))
            })

        return result

    def _control_verdict(self, claim_results, evidence_results,
                         sources, source_status, candidate_coverage=None,
                         source_verification_reports=None):
        """Apply deterministic claim, coverage, and source-linking gates."""
        issues = []

        if not claim_results:
            # Vacuous-PASS guard: zero assessed claims is an explicit
            # insufficient-evidence state. It can never yield PASS or
            # PASS_WITH_SOURCES, and it is never silently ignored.
            return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                "No usable scientific claims were evaluated: zero factual "
                "claims were assessed, which is insufficient evidence for "
                "any PASS verdict. Human source review is required."
            ]

        statuses = {
            x.get("assessment") for x in claim_results
            if isinstance(x, dict)
        }

        if "INACCURATE" in statuses:
            return "NEEDS_REVISION", True, [
                "At least one scientific claim is inaccurate."
            ]

        unqualified_claims = [
            item for item in claim_results
            if isinstance(item, dict)
            and item.get("assessment") == "NEEDS_QUALIFICATION"
            and not str(item.get("safe_wording") or "").strip()
        ]

        if unqualified_claims:
            return "NEEDS_REVISION", True, [
                "A claim requiring qualification has no corrected safe wording: "
                + str(item.get("claim") or "unknown claim")
                for item in unqualified_claims
            ]

        if "UNCERTAIN" in statuses:
            return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                "At least one claim could not be assessed confidently."
            ]

        if source_status != "verified":
            return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                "Sources have not been independently verified."
            ]

        if not sources or not evidence_results:
            return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                "Sources or usable evidence assessments are missing."
            ]

        coverage_by_claim = {}
        for item in candidate_coverage or []:
            if isinstance(item, dict):
                claim = str(item.get("claim") or "").strip()
                if claim:
                    coverage_by_claim[claim] = item

        source_ids = {
            str(item.get("source_id") or "").strip()
            for item in sources
            if isinstance(item, dict) and item.get("source_id")
        }

        identity_status_by_id = {}
        for src in sources:
            if not isinstance(src, dict):
                continue
            sid = str(src.get("source_id") or "").strip()
            direct_status = str(src.get("identity_verification_status") or "").strip()
            if sid and direct_status:
                identity_status_by_id[sid] = direct_status
        if source_verification_reports is not None:
            for report in source_verification_reports:
                if not isinstance(report, dict):
                    continue
                source_id = str(report.get("source_id") or "").strip()
                identity = report.get("identity_verification", {})
                if source_id and isinstance(identity, dict):
                    rep_status = str(
                        identity.get("status") or "IDENTITY_UNVERIFIED"
                    )
                    if identity_status_by_id.get(source_id) != "IDENTITY_MISMATCH":
                        identity_status_by_id[source_id] = rep_status

        evidence_by_claim = {}
        for item in evidence_results:
            if not isinstance(item, dict):
                continue
            evidence_by_claim.setdefault(
                str(item.get("claim") or "").strip(), []
            ).append(item)

        for claim_item in claim_results:
            claim = str(claim_item.get("claim") or "").strip()
            coverage = coverage_by_claim.get(claim)

            if not coverage:
                return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                    f"Candidate coverage is missing for claim: {claim}"
                ]

            if coverage.get("candidate_coverage_status") != "COVERED":
                return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                    f"Claim does not have full semantic candidate coverage: {claim}"
                ]

            relevant_ids = {
                str(value) for value in coverage.get(
                    "relevant_source_ids", []
                )
            }

            linked = [
                item for item in evidence_by_claim.get(claim, [])
                if item.get("source_id") in source_ids
                and item.get("source_id") in relevant_ids
            ]

            if not linked:
                return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                    f"No valid source-linked evidence for claim: {claim}"
                ]

            linked_ids = {
                str(item.get("source_id") or "").strip()
                for item in linked
            }
            mismatched_ids = {
                source_id for source_id in linked_ids
                if identity_status_by_id.get(source_id) == "IDENTITY_MISMATCH"
            }
            if mismatched_ids:
                return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                    "Claim has linked sources with mismatched publication identity: "
                    + claim
                ]
            if source_verification_reports is not None:
                unverified_ids = {
                    source_id for source_id in linked_ids
                    if identity_status_by_id.get(source_id)
                    != "IDENTITY_VERIFIED"
                }
                if unverified_ids:
                    return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                        "Claim has linked sources whose publication identity "
                        "is not confirmed: " + claim
                    ]

            if not any(
                item.get("classification") == "SUPPORTS"
                for item in linked
            ):
                return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                    f"No supporting evidence for claim: {claim}"
                ]

            if any(
                item.get("classification") in {
                    "CONTRADICTS", "INSUFFICIENT"
                }
                for item in linked
            ):
                return "NEEDS_HUMAN_SOURCE_REVIEW", True, [
                    f"Evidence requires further human investigation: {claim}"
                ]

        return "PASS_WITH_SOURCES", False, issues

    def execute(self, payload):
        if self.demo:
            return self.demo_response(payload)

        research = payload.get("research", {})
        if not isinstance(research, dict):
            research = {}

        claims = self._extract_claims(research)
        claim_account = self._account_claims(research)
        unresolved_questions = research.get(
            "unresolved_research_questions", []
        )
        if not isinstance(unresolved_questions, list):
            unresolved_questions = []
        sources = self._clean_sources(research)
        source_status = str(research.get("source_status", ""))

        candidate_coverage = research.get("candidate_coverage", [])
        if not isinstance(candidate_coverage, list):
            candidate_coverage = []

        source_verification_reports = research.get(
            "source_verification_reports", []
        )
        if not isinstance(source_verification_reports, list):
            source_verification_reports = []

        issues = []
        for report in source_verification_reports or []:
            if not isinstance(report, dict):
                continue
            identity = report.get("identity_verification", {})
            status = (
                identity.get("status")
                if isinstance(identity, dict)
                else "IDENTITY_UNVERIFIED"
            )
            if status != "IDENTITY_VERIFIED":
                issues.append(
                    "Source identity requires human review: "
                    + str(report.get("source_id") or "unknown source")
                    + " (" + str(status) + ")."
                )
        claim_result = {}
        evidence_result = {}

        try:
            claim_result = self._call_evaluator(
                self.CLAIM_PROMPT,
                {
                    "claims": [
                        {"claim": item["claim"]}
                        for item in claims
                    ]
                }
            )
        except Exception as exc:
            issues.append(f"Claim Evaluator failed: {exc}")

        claim_assessments = self._normalize_claims(
            claim_result.get("claim_assessments", []), claims
        )

        # Only HIGH-relevance pairs from fully covered claims are eligible.
        allowed_pairs = set()
        eligible_source_ids = set()

        for coverage in candidate_coverage:
            if not isinstance(coverage, dict):
                continue
            if coverage.get("candidate_coverage_status") != "COVERED":
                continue

            claim = str(coverage.get("claim") or "").strip()
            relevant_ids = coverage.get(
                "direct_evidence_source_ids",
                coverage.get("relevant_source_ids", []),
            )

            if not claim or not isinstance(relevant_ids, list):
                continue

            for source_id in relevant_ids:
                source_id = str(source_id).strip()
                if source_id:
                    allowed_pairs.add((claim, source_id))
                    eligible_source_ids.add(source_id)

        source_by_id = {
            str(item.get("source_id")): item
            for item in sources
            if isinstance(item, dict) and item.get("source_id")
        }

        identity_status_by_id = {
            str(src.get("source_id") or ""): str(
                src.get("identity_verification_status") or "IDENTITY_UNVERIFIED"
            ).upper().strip()
            for src in sources
            if isinstance(src, dict) and src.get("source_id")
        }
        for report in (source_verification_reports or []):
            if not isinstance(report, dict) or not report.get("source_id"):
                continue
            sid = str(report.get("source_id") or "")
            rep_st = (
                str(report.get("identity_verification", {}).get("status") or "IDENTITY_UNVERIFIED").upper().strip()
                if isinstance(report.get("identity_verification"), dict)
                else "IDENTITY_UNVERIFIED"
            )
            if identity_status_by_id.get(sid) != "IDENTITY_MISMATCH":
                identity_status_by_id[sid] = rep_st

        eligible_sources = [
            source_by_id[source_id]
            for source_id in sorted(eligible_source_ids)
            if source_id in source_by_id
            and source_by_id[source_id].get("abstract")
            and identity_status_by_id.get(
                source_id, "IDENTITY_UNVERIFIED"
            ) != "IDENTITY_MISMATCH"
        ]

        # Only allow claim-source pairs backed by eligible sources.
        eligible_ids = {
            str(source.get("source_id") or "")
            for source in eligible_sources
        }
        allowed_pairs = {
            (claim, source_id)
            for claim, source_id in allowed_pairs
            if source_id in eligible_ids
        }

        if allowed_pairs and eligible_sources:
            try:
                evidence_result = self._call_evaluator(
                    self.EVIDENCE_PROMPT,
                    {
                        "claims": claims,
                        "scholarly_sources": eligible_sources,
                        "source_material_guidance": (
                            "Use full_text when present. Otherwise use "
                            "abstract only. Never treat retrieval as proof."
                        ),
                        "approved_claim_source_pairs": [
                            {
                                "claim": claim,
                                "source_id": source_id
                            }
                            for claim, source_id in sorted(allowed_pairs)
                        ]
                    }
                )
            except Exception as exc:
                issues.append(f"Evidence Evaluator failed: {exc}")
        else:
            issues.append(
                "Evidence evaluation skipped: no approved HIGH-relevance "
                "claim-source pairs with abstracts."
            )

        evidence_assessments = self._normalize_evidence(
            evidence_result.get("evidence_assessments", []),
            allowed_pairs=allowed_pairs
        )

        verdict, review, controller_issues = self._control_verdict(
            claim_assessments,
            evidence_assessments,
            sources,
            source_status,
            candidate_coverage=candidate_coverage,
            source_verification_reports=source_verification_reports
        )
        issues.extend(controller_issues)

        safe_wording = []
        model_wording = claim_result.get("safe_wording", [])
        if isinstance(model_wording, list):
            safe_wording.extend(str(x) for x in model_wording if x)

        for item in claim_assessments:
            wording = item["safe_wording"].strip()
            if wording and wording not in safe_wording:
                safe_wording.append(wording)

        avoid = claim_result.get("claims_that_must_not_be_used", [])
        if not isinstance(avoid, list):
            avoid = []
        avoid = [str(x) for x in avoid if x]

        for item in claim_assessments:
            if item["assessment"] == "INACCURATE":
                if item["claim"] not in avoid:
                    avoid.append(item["claim"])

        # Explicit claim accounting: a reader must be able to tell how many
        # claims existed, how many were assessed, verified, rejected, and
        # how many stayed unresolved. Zero assessed claims is an explicit
        # insufficient-evidence state and can never satisfy the gate.
        assessment_counts = {}
        for item in claim_assessments:
            key = str(item.get("assessment") or "UNASSESSED")
            assessment_counts[key] = assessment_counts.get(key, 0) + 1

        assessed_count = len(claim_assessments)
        verified_count = assessment_counts.get("ACCURATE", 0)
        rejected_count = assessment_counts.get("INACCURATE", 0)
        qualification_count = assessment_counts.get("NEEDS_QUALIFICATION", 0)
        uncertain_count = assessment_counts.get("UNCERTAIN", 0)
        insufficient_evidence = assessed_count == 0

        claim_accounting = {
            **claim_account,
            "claims_assessed_count": assessed_count,
            "claims_verified_count": verified_count,
            "claims_rejected_count": rejected_count,
            "claims_needing_qualification_count": qualification_count,
            "claims_uncertain_count": uncertain_count,
            "insufficient_evidence": insufficient_evidence,
        }

        if insufficient_evidence:
            issues.append(
                "Zero factual claims were assessed "
                f"({claim_account['research_claim_count']} research claim(s) "
                f"received, {claim_account['eligible_factual_claim_count']} "
                f"eligible, {claim_account['unresolved_count']} unresolved and "
                "excluded from assessment). An empty or fully filtered claim "
                "list can never satisfy the quality gate: this is an explicit "
                "insufficient-evidence result, not a PASS."
            )
        if claim_account["unresolved_claims_not_assessed"]:
            issues.append(
                "Unresolved research claims were reported but not assessed as "
                "factual claims: "
                + "; ".join(claim_account["unresolved_claims_not_assessed"][:5])
            )

        output = {
            "verdict": verdict,
            "claim_accounting": claim_accounting,
            "claim_count": claim_account["research_claim_count"],
            "claims_assessed_count": assessed_count,
            "claims_verified_count": verified_count,
            "claims_rejected_count": rejected_count,
            "claims_unresolved_count": claim_account["unresolved_count"],
            "insufficient_evidence": insufficient_evidence,
            "claim_assessments": claim_assessments,
            "evidence_assessments": evidence_assessments,
            "unresolved_research_questions": unresolved_questions,
            "candidate_coverage": candidate_coverage,
            "source_verification_reports": (
                source_verification_reports or []
            ),
            "issues": issues,
            "safe_wording": safe_wording,
            "claims_that_must_not_be_used": avoid,
            "source_review_required": review,
            "retrieved_source_count": len(sources),
            "eligible_source_count": len(eligible_sources),
            "abstract_count": sum(
                1 for x in sources if x.get("abstract")
            ),
            "approved_pair_count": len(allowed_pairs),
            "decision_controller": "python",
            "source_status_at_decision": source_status,
        }
        gate = evaluate_evidence_gate(research, output)
        output["canonical_claims"] = gate["canonical_claims"]
        output["evidence_gate_status"] = gate["evidence_gate_status"]
        output["evidence_gate_passed"] = gate["evidence_gate_passed"]
        output["publication_approval_status"] = gate["publication_approval_status"]
        output["evidence_gate_diagnosis"] = {
            "failure_category": gate["failure_category"],
            "usable_claim_count": gate["usable_claim_count"],
            "verified_count": gate["verified_count"],
            "partially_verified_count": gate["partially_verified_count"],
            "unresolved_count": gate["unresolved_count"],
            "contradicted_count": gate["contradicted_count"],
            "affected_claims": gate["affected_claims"],
            "missing_evidence": gate["missing_evidence"],
            "recommended_recovery_action": gate["recommended_recovery_action"],
        }
        # Live integration of deterministic Fact-Check Integrity & Canonical Evidence Contract
        pillar_val = str(payload.get("pillar") or research.get("pillar") or "science")
        integrity = audit_fact_check_integrity(research, output, pillar=pillar_val)
        output["fact_check_integrity"] = integrity
        output["evidence_contract_records"] = integrity["evidence_contract_records"]
        if integrity["claim_count"] == 0:
            output["evidence_gate_passed"] = False
            output["insufficient_evidence"] = True
            output["evidence_gate_status"] = GATE_INSUFFICIENT_EVIDENCE
        return output

    def demo_response(self, payload):
        return {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "evidence_gate_status": GATE_INSUFFICIENT_EVIDENCE,
            "evidence_gate_passed": False,
            "publication_approval_status": PUB_HUMAN_SOURCE_REVIEW_REQUIRED,
            "canonical_claims": [],
            "claim_accounting": {
                "research_claim_count": 0,
                "evidence_backed_count": 0,
                "contextual_count": 0,
                "unresolved_count": 0,
                "unclassified_count": 0,
                "eligible_factual_claim_count": 0,
                "unresolved_claims_not_assessed": [],
                "claims_assessed_count": 0,
                "claims_verified_count": 0,
                "claims_rejected_count": 0,
                "claims_needing_qualification_count": 0,
                "claims_uncertain_count": 0,
                "insufficient_evidence": True,
            },
            "claim_count": 0,
            "claims_assessed_count": 0,
            "claims_verified_count": 0,
            "claims_rejected_count": 0,
            "claims_unresolved_count": 0,
            "insufficient_evidence": True,
            "claim_assessments": [],
            "evidence_assessments": [],
            "issues": [
                "Demo mode does not perform independent verification.",
                "Human review is required before publication."
            ],
            "safe_wording": [],
            "claims_that_must_not_be_used": [],
            "source_review_required": True,
            "retrieved_source_count": 0,
            "abstract_count": 0,
            "decision_controller": "python",
            "source_status_at_decision": "unverified"
        }
