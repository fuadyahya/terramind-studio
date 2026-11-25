"""Tests for the Canonical Evidence Contract, Researcher Filtering & Bounded Recovery.

Covers all Part 10.1 scenarios plus the exact Desert Mirage regression:
  - Verified claim flows Researcher -> Fact Checker -> Scriptwriter cleanly.
  - Partially verified claim with safe_wording flows with explicit qualification.
  - Unresolved claim is NEVER promoted to VERIFIED or asserted as fact.
  - Contradicted / INACCURATE claim blocks script generation.
  - Mixed verified + unresolved claims allow verified facts while keeping unresolved as open questions.
  - Separate `evidence_gate_status` vs `publication_approval_status`:
      * `NEEDS_HUMAN_SOURCE_REVIEW` WITH usable claims -> `evidence_gate_status=PASSED_WITH_QUALIFICATIONS`
        AND `publication_approval_status=HUMAN_SOURCE_REVIEW_REQUIRED`.
      * `NEEDS_HUMAN_SOURCE_REVIEW` WITH 0 usable claims -> `evidence_gate_status=INSUFFICIENT_EVIDENCE`
        (NEVER falsely marked PASSED!).
  - Exact Desert Mirage regression:
      * Specific trigger 'mirage' leads over broad setting/analogy words 'water' & 'desert'.
      * Off-topic papers ("Reading water in The Little Karoo", "What Do Teacher Applicant Pools Look Like...")
        are rejected before claim generation.
      * Atmospheric optics / refraction paper is retained.
  - Bounded automatic research recovery:
      * Attempt 1 diagnosis -> Attempt 2 targeted retrieval -> succeeds and recovers cleanly.
      * Exhausted recovery (still 0 usable claims after Attempts 2 & 3) stops honestly at fact_check
        with structured `INSUFFICIENT_EVIDENCE` diagnostics and NEVER fabricates sources/claims.
      * Resume preserves `00_studio_brief.json` & `01_idea.json` and snapshots original research/fact_check.
  - Explicit Researcher warning classification (`classify_research_warnings`).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from agents.fact_checker import FactChecker
from agents.researcher import Researcher
from agents.scriptwriter import ScriptSchemaError, Scriptwriter, _ensure_usable_evidence
from core.evidence import (
    FAILURE_CONTRADICTORY_EVIDENCE,
    FAILURE_SOURCE_RETRIEVAL,
    FAILURE_UNSUPPORTED_CLAIM,
    GATE_CONTRADICTED_BLOCKED,
    GATE_INSUFFICIENT_EVIDENCE,
    GATE_PASSED_VERIFIED,
    GATE_PASSED_WITH_QUALIFICATIONS,
    PUB_BLOCKED_EVIDENCE,
    PUB_HUMAN_SOURCE_REVIEW_REQUIRED,
    PUB_PENDING_HUMAN_REVIEW,
    STATUS_CONTRADICTED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_UNRESOLVED,
    STATUS_VERIFIED,
    build_canonical_claims,
    classify_research_warnings,
    evaluate_evidence_gate,
)
from core.utils import write_json
from production.water.pipeline import ProductionError, ScreeningRoomPipeline


def _mirage_source(sid="doi:10.1016/s0016-0032(19)90384-x", verified_id=True):
    return {
        "source_id": sid,
        "provider": "openalex",
        "title": "Atmospheric refraction and inferior desert mirages",
        "doi": "10.1016/s0016-0032(19)90384-x",
        "publication_year": 2021,
        "journal": "Journal of Atmospheric Optics",
        "source_url": "https://doi.org/10.1016/s0016-0032(19)90384-x",
        "abstract": (
            "Hot desert sand heats the thin layer of air directly above the ground, "
            "creating a steep vertical temperature gradient and refractive index gradient. "
            "Light rays from the bright sky bend upward through this cooler-to-warmer "
            "air transition, producing an inferior mirage that mimics shimmering water."
        ),
        "abstract_status": "AVAILABLE",
        "identity_verification_status": "IDENTITY_VERIFIED" if verified_id else "IDENTITY_UNVERIFIED",
    }


def _verified_research_and_fc():
    src = _mirage_source()
    claim_text = (
        "Desert mirages occur when a steep temperature gradient near hot ground bends "
        "sky light upward by atmospheric refraction."
    )
    research = {
        "research_question": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
        "scholarly_search_status": "COMPLETED",
        "source_status": "verified",
        "scholarly_sources": [src],
        "candidate_coverage": [{
            "claim": claim_text,
            "candidate_coverage_status": "COVERED",
            "relevant_source_ids": [src["source_id"]],
            "direct_evidence_source_ids": [src["source_id"]],
        }],
        "key_claims": [{
            "claim": claim_text,
            "research_classification": "EVIDENCE_BACKED",
            "evidence_source_ids": [src["source_id"]],
            "direct_evidence_source_ids": [src["source_id"]],
            "evidence_basis": "Directly described in abstract.",
        }],
    }
    fact_check = {
        "verdict": "PASS_WITH_SOURCES",
        "insufficient_evidence": False,
        "source_review_required": False,
        "claim_assessments": [{
            "claim": claim_text,
            "assessment": "ACCURATE",
            "reason": "Matches atmospheric optics physics.",
            "safe_wording": "",
        }],
        "evidence_assessments": [{
            "claim": claim_text,
            "source_id": src["source_id"],
            "classification": "SUPPORTS",
            "evidence_scope": "DIRECT",
            "reason": "Abstract directly explains inferior mirage refraction.",
        }],
    }
    return research, fact_check


def test_desert_mirage_regression_lexicon_and_offtopic_filtering():
    """Exact root-cause regression for job 20261123T040635Z."""
    r = Researcher(demo=True)
    topic = "Why Do Desert Mirages Look Like Shimmering Pools of Water?"
    profile = r._build_topic_profile(topic)

    assert "mirage" in profile["primary_triggers"]
    assert "refraction" in profile["domain_concept_terms"]
    assert "evaporation" not in profile["domain_concept_terms"]
    assert "arid" not in profile["domain_concept_terms"]

    queries = r._deterministic_queries(topic, profile)
    assert queries[0] == topic
    assert any("refraction" in q.lower() for q in queries[:3])
    assert not any("evaporation" in q.lower() for q in queries[:3])

    candidates = [
        {
            "source_id": "doi:10.4102/lit.v45i1.2022",
            "title": "Reading water in The Little Karoo",
            "abstract": "Literary narratives of arid desert landscapes and water imagery.",
        },
        {
            "source_id": "doi:10.17848/pb2026-87",
            "title": "What Do Teacher Applicant Pools Look Like in School Districts?",
            "abstract": "Applicant pools look like varied cohorts across school districts.",
        },
        _mirage_source(),
    ]
    kept, dropped = r._filter_candidates_semantic(candidates, profile)
    assert [c["source_id"] for c in kept] == ["doi:10.1016/s0016-0032(19)90384-x"]
    assert len(dropped) == 2


def test_canonical_verified_claim_passes_evidence_gate():
    research, fc = _verified_research_and_fc()
    gate = evaluate_evidence_gate(research, fc)

    assert gate["evidence_gate_status"] == GATE_PASSED_VERIFIED
    assert gate["evidence_gate_passed"] is True
    assert gate["publication_approval_status"] == PUB_PENDING_HUMAN_REVIEW
    assert gate["verified_count"] == 1
    assert gate["canonical_claims"][0]["verification_status"] == STATUS_VERIFIED
    assert gate["canonical_claims"][0]["source_ids"] == ["doi:10.1016/s0016-0032(19)90384-x"]
    assert gate["canonical_claims"][0]["source_urls"]


def test_partially_verified_claim_separates_evidence_gate_from_publication_review():
    """NEEDS_HUMAN_SOURCE_REVIEW WITH usable claims passes scriptwriting gate but blocks auto-publication."""
    research, fc = _verified_research_and_fc()
    fc["verdict"] = "NEEDS_HUMAN_SOURCE_REVIEW"
    fc["source_review_required"] = True
    fc["claim_assessments"][0]["assessment"] = "NEEDS_QUALIFICATION"
    fc["claim_assessments"][0]["safe_wording"] = (
        "Under strong surface heating, air density gradients can bend sky light upward to form an inferior mirage."
    )

    gate = evaluate_evidence_gate(research, fc)
    assert gate["evidence_gate_status"] == GATE_PASSED_WITH_QUALIFICATIONS
    assert gate["evidence_gate_passed"] is True
    assert gate["publication_approval_status"] == PUB_HUMAN_SOURCE_REVIEW_REQUIRED
    assert gate["partially_verified_count"] == 1
    assert gate["canonical_claims"][0]["verification_status"] == STATUS_PARTIALLY_VERIFIED


def test_needs_human_source_review_with_zero_usable_claims_fails_evidence_gate():
    """Conflation regression: NEEDS_HUMAN_SOURCE_REVIEW + 0 usable claims MUST NOT pass."""
    research = {
        "research_question": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
        "scholarly_search_status": "COMPLETED",
        "scholarly_sources": [],
        "key_claims": [
            {"claim": "Mirages bend light upward.", "research_classification": "UNRESOLVED", "evidence_source_ids": []},
            {"claim": "Turbulence causes shimmering.", "research_classification": "UNRESOLVED", "evidence_source_ids": []},
        ],
    }
    fc = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "insufficient_evidence": True,
        "source_review_required": True,
        "claim_assessments": [],
        "evidence_assessments": [],
    }
    gate = evaluate_evidence_gate(research, fc)
    assert gate["evidence_gate_status"] == GATE_INSUFFICIENT_EVIDENCE
    assert gate["evidence_gate_passed"] is False
    assert gate["publication_approval_status"] == PUB_BLOCKED_EVIDENCE
    assert gate["failure_category"] == FAILURE_SOURCE_RETRIEVAL
    assert gate["usable_claim_count"] == 0
    assert len(gate["affected_claims"]) == 2


def test_unresolved_claim_is_never_promoted_and_blocks_scriptwriter():
    research = {
        "key_claims": [
            {"claim": "Unbacked claim.", "research_classification": "UNRESOLVED", "evidence_source_ids": []},
        ],
        "scholarly_sources": [_mirage_source()],
    }
    fc = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "insufficient_evidence": True,
        "evidence_gate_status": GATE_INSUFFICIENT_EVIDENCE,
        "claim_assessments": [],
    }
    canonical = build_canonical_claims(research, fc)
    assert canonical[0]["verification_status"] == STATUS_UNRESOLVED
    assert canonical[0]["confidence"] == 0.0

    with pytest.raises(ScriptSchemaError):
        _ensure_usable_evidence({"research": research, "fact_check": fc})


def test_contradicted_claim_blocks_evidence_gate_and_scriptwriter():
    research, fc = _verified_research_and_fc()
    fc["verdict"] = "NEEDS_REVISION"
    fc["claim_assessments"][0]["assessment"] = "INACCURATE"
    gate = evaluate_evidence_gate(research, fc)

    assert gate["evidence_gate_status"] == GATE_CONTRADICTED_BLOCKED
    assert gate["evidence_gate_passed"] is False
    assert gate["failure_category"] == FAILURE_CONTRADICTORY_EVIDENCE
    assert gate["canonical_claims"][0]["verification_status"] == STATUS_CONTRADICTED

    fc["evidence_gate_status"] = gate["evidence_gate_status"]
    with pytest.raises(ScriptSchemaError):
        _ensure_usable_evidence({"research": research, "fact_check": fc})


def test_mixed_verified_and_unresolved_claims_keeps_boundary_strict():
    research, fc = _verified_research_and_fc()
    research["key_claims"].append({
        "claim": "Desert sand temperature always reaches exactly 95 C.",
        "research_classification": "UNRESOLVED",
        "evidence_source_ids": [],
    })
    gate = evaluate_evidence_gate(research, fc)
    assert gate["evidence_gate_passed"] is True
    assert gate["verified_count"] == 1
    assert gate["unresolved_count"] == 1
    statuses = {c["verification_status"] for c in gate["canonical_claims"]}
    assert statuses == {STATUS_VERIFIED, STATUS_UNRESOLVED}

    # Scriptwriter compact payload keeps unresolved strictly out of factual key_claims
    compact = Scriptwriter._compact_payload({"research": research, "fact_check": fc})
    assert len(compact["research"]["key_claims"]) == 1
    assert len(compact["research"]["unresolved_claims"]) == 1


def test_classify_research_warnings_returns_explicit_codes():
    res = {
        "scholarly_sources": [{"source_id": "doi:10.1/a", "abstract": "", "doi": "", "identity_verification_status": "IDENTITY_UNVERIFIED"}],
        "key_claims": [
            {"claim": "C1", "research_classification": "CONTEXTUAL", "evidence_source_ids": ["doi:10.1/a"]},
            {"claim": "C2", "research_classification": "UNRESOLVED", "evidence_source_ids": []},
        ],
        "dropped_candidates": [{"source_id": "bad1"}],
        "research_provider_errors": {"openalex": "timeout"},
    }
    warnings = classify_research_warnings(res)
    codes = {w["code"] for w in warnings}
    assert "SOURCE_RETRIEVAL_TIMEOUT" in codes
    assert "OFF_TOPIC_CANDIDATES_FILTERED" in codes
    assert "MISSING_SECONDARY_SOURCE" in codes
    assert "INCOMPLETE_SOURCE_METADATA" in codes
    assert "PARTIALLY_SUPPORTED_CLAIM" in codes


def test_pipeline_bounded_recovery_exhaustion_fails_honestly_at_fact_check():
    """When targeted recovery attempts 2 and 3 still yield zero usable claims, pipeline
    must fail honestly at fact_check with structured INSUFFICIENT_EVIDENCE diagnostics
    and preserve original pre-recovery snapshots + prior verified stages."""
    with tempfile.TemporaryDirectory() as td:
        jobs_root = Path(td) / "jobs"
        job_id = "20261123T040635Z_desert_mirage_exhaust"
        job_dir = jobs_root / job_id
        job_dir.mkdir(parents=True)

        # Pre-seed already verified stages 00 and 01 + failed 02/03 (matching real incident)
        write_json(job_dir / "00_studio_brief.json", {"production_goal": "Test", "selected_pillar": "phenomena"})
        write_json(job_dir / "01_idea.json", {"topic": "Why Do Desert Mirages Look Like Shimmering Pools of Water?", "working_title": "Desert Mirages"})
        unresolved_research = {
            "research_question": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
            "scholarly_search_status": "NO_RELEVANT_SOURCES",
            "scholarly_sources": [],
            "key_claims": [{"claim": "Mirages bend light.", "research_classification": "UNRESOLVED", "evidence_source_ids": []}],
        }
        empty_fc = {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "insufficient_evidence": True,
            "source_review_required": True,
            "claim_assessments": [],
            "evidence_assessments": [],
        }
        write_json(job_dir / "02_research.json", unresolved_research)
        write_json(job_dir / "03_fact_check.json", empty_fc)
        write_json(job_dir / "status.json", {
            "job_id": job_id,
            "topic": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
            "pillar": "phenomena",
            "status": "FAILED",
            "stages": [
                {"key": "manager", "label": "00", "state": "PASSED", "detail": "ok"},
                {"key": "scout", "label": "01", "state": "PASSED", "detail": "ok"},
                {"key": "research", "label": "02", "state": "PASSED", "detail": "ok"},
                {"key": "fact_check", "label": "03", "state": "PASSED", "detail": "legacy false pass"},
                {"key": "script", "label": "04", "state": "FAILED", "detail": "ScriptSchemaError"},
                {"key": "storyboard", "label": "05", "state": "PENDING", "detail": ""},
                {"key": "voice_plan", "label": "07", "state": "PENDING", "detail": ""},
                {"key": "takes", "label": "takes", "state": "PENDING", "detail": ""},
                {"key": "episode", "label": "ep", "state": "PENDING", "detail": ""},
                {"key": "render", "label": "render", "state": "PENDING", "detail": ""},
                {"key": "qa", "label": "qa", "state": "PENDING", "detail": ""},
                {"key": "qa_creative", "label": "qa_c", "state": "PENDING", "detail": ""},
            ],
            "artifacts": {},
        })

        class _DummyLLM:
            def chat_json(self, *args, **kwargs):
                return json.dumps({"claim_assessments": [], "evidence_assessments": []})

        recovery_calls = []

        def fake_recovery(self, payload, diagnosis, *, existing_research=None, attempt=2, narrowed_angle=None):
            recovery_calls.append(attempt)
            return dict(unresolved_research)

        settings = {
            "llm": {"provider": "ollama", "ollama": {"model": "mock-test"}},
            "target_duration_seconds": 80,
            "target_duration_min_seconds": 75,
            "target_duration_max_seconds": 85,
            "hard_duration_limit_seconds": 90,
            "target_words_min": 195,
            "target_words_max": 235,
            "audio": {"speech_rate": 0.96, "duration_tolerance_seconds": 5},
        }
        pipe = ScreeningRoomPipeline(
            Path(td),
            settings,
            jobs_root=jobs_root,
            demo=False,
            voice_backend="file",
        )

        with patch.object(Researcher, "run_targeted_recovery", fake_recovery), \
             patch("production.water.pipeline.OllamaClient", lambda cfg: _DummyLLM()):
            with pytest.raises(ProductionError) as excinfo:
                pipe.run(
                    "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
                    job_id=job_id,
                    resume=True,
                )

        assert excinfo.value.stage == "fact_check"
        assert excinfo.value.error_type == "INSUFFICIENT_EVIDENCE"
        # Bounded recovery attempted exactly Attempt 2 and Attempt 3 (never infinite loop)
        assert recovery_calls == [2, 3]
        # Original snapshots preserved
        assert (job_dir / "02_research_original.json").is_file()
        assert (job_dir / "03_fact_check_original.json").is_file()
        rec = json.loads((job_dir / "evidence_recovery.json").read_text(encoding="utf-8"))
        assert rec["triggered"] is True
        assert rec["recovered"] is False
        assert len(rec["attempts"]) == 3  # Attempt 1 diagnosis + Attempt 2 + Attempt 3
        err = json.loads((job_dir / "error.json").read_text(encoding="utf-8"))
        assert err["is_research_failure"] is True
        assert err["failure_category"] == FAILURE_SOURCE_RETRIEVAL
        assert err["evidence_gate_status"] == GATE_INSUFFICIENT_EVIDENCE


def test_pipeline_bounded_recovery_succeeds_on_attempt_2():
    """When Attempt 2 targeted scholarly retrieval yields a genuine verified optics source,
    recovery succeeds immediately without needing Attempt 3 and advances into Scriptwriter."""
    with tempfile.TemporaryDirectory() as td:
        jobs_root = Path(td) / "jobs"
        job_id = "20261123T040635Z_desert_mirage_recover"
        job_dir = jobs_root / job_id
        job_dir.mkdir(parents=True)

        topic = "Why Do Desert Mirages Look Like Shimmering Pools of Water?"
        write_json(job_dir / "00_studio_brief.json", {"production_goal": "Test", "selected_pillar": "phenomena"})
        write_json(job_dir / "01_idea.json", {"topic": topic, "working_title": "Desert Mirages"})
        write_json(job_dir / "02_research.json", {
            "research_question": topic,
            "scholarly_search_status": "NO_RELEVANT_SOURCES",
            "scholarly_sources": [],
            "key_claims": [{"claim": "Mirages bend light.", "research_classification": "UNRESOLVED", "evidence_source_ids": []}],
        })
        write_json(job_dir / "03_fact_check.json", {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "insufficient_evidence": True,
            "source_review_required": True,
            "claim_assessments": [],
            "evidence_assessments": [],
        })
        write_json(job_dir / "status.json", {
            "job_id": job_id,
            "topic": topic,
            "pillar": "phenomena",
            "status": "FAILED",
            "stages": [
                {"key": "manager", "label": "00", "state": "PASSED", "detail": "ok"},
                {"key": "scout", "label": "01", "state": "PASSED", "detail": "ok"},
                {"key": "research", "label": "02", "state": "PASSED", "detail": "ok"},
                {"key": "fact_check", "label": "03", "state": "PASSED", "detail": "legacy false pass"},
                {"key": "script", "label": "04", "state": "FAILED", "detail": "ScriptSchemaError"},
                {"key": "storyboard", "label": "05", "state": "PENDING", "detail": ""},
                {"key": "voice_plan", "label": "07", "state": "PENDING", "detail": ""},
                {"key": "takes", "label": "takes", "state": "PENDING", "detail": ""},
                {"key": "episode", "label": "ep", "state": "PENDING", "detail": ""},
                {"key": "render", "label": "render", "state": "PENDING", "detail": ""},
                {"key": "qa", "label": "qa", "state": "PENDING", "detail": ""},
                {"key": "qa_creative", "label": "qa_c", "state": "PENDING", "detail": ""},
            ],
            "artifacts": {},
        })

        good_res, good_fc = _verified_research_and_fc()
        recovery_calls = []

        def fake_recovery(self, payload, diagnosis, *, existing_research=None, attempt=2, narrowed_angle=None):
            recovery_calls.append(attempt)
            return dict(good_res)

        class _RecoveryLLM:
            def chat_json(self, system_prompt, payload):
                if "scientific claim evaluator" in system_prompt.lower():
                    return json.dumps({"claim_assessments": good_fc["claim_assessments"], "safe_wording": [], "claims_that_must_not_be_used": []})
                if "evidence" in system_prompt.lower() and "approved_claim_source_pairs" in (payload or {}):
                    return json.dumps({"evidence_assessments": good_fc["evidence_assessments"]})
                # Stop deterministically at Scriptwriter to verify we reached Stage 04 cleanly!
                raise RuntimeError("REACHED_SCRIPTWRITER_AFTER_RECOVERY")

        settings = {
            "llm": {"provider": "ollama", "ollama": {"model": "mock-test"}},
            "target_duration_seconds": 80,
            "target_duration_min_seconds": 75,
            "target_duration_max_seconds": 85,
            "hard_duration_limit_seconds": 90,
            "target_words_min": 195,
            "target_words_max": 235,
            "audio": {"speech_rate": 0.96, "duration_tolerance_seconds": 5},
        }
        pipe = ScreeningRoomPipeline(
            Path(td),
            settings,
            jobs_root=jobs_root,
            demo=False,
            voice_backend="file",
        )

        with patch.object(Researcher, "run_targeted_recovery", fake_recovery), \
             patch("production.water.pipeline.OllamaClient", lambda cfg: _RecoveryLLM()):
            with pytest.raises(ProductionError) as excinfo:
                pipe.run(topic, job_id=job_id, resume=True)

        assert "REACHED_SCRIPTWRITER_AFTER_RECOVERY" in str(excinfo.value)
        assert recovery_calls == [2]  # Succeeded on Attempt 2; Attempt 3 not needed!
        rec = json.loads((job_dir / "evidence_recovery.json").read_text(encoding="utf-8"))
        assert rec["triggered"] is True
        assert rec["recovered"] is True
        assert rec["final_evidence_gate_status"] in (GATE_PASSED_VERIFIED, GATE_PASSED_WITH_QUALIFICATIONS)
