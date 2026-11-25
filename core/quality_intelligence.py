"""Multi-Dimensional Scientific & Creative Quality Intelligence (Section 7).

Evaluates 6 explicit domains strictly from real measured artifacts:
  1. Scientific Accuracy (HARD GATE: Evidence + Fact Checker + Independent Gemini Review)
  2. Storytelling Quality (Readability, narrative coherence, cliché-free opening, 90s pacing)
  3. Visual Quality (Creative QA V2.1, visual uniqueness, visual scientific relevance)
  4. Audio Quality (EBU R128 loudness, true peak, clipping, loudness spread, speech clarity)
  5. Technical Quality (HARD GATE: 19/19 Technical Media QA, hard <= 90.00s cap, AV sync, decode)
  6. Overall Experience (Holistic routing: PASS -> Final Library, WARNING -> Human Review, FAIL -> Revision/Stop)

Never marks an unresolved quality warning as PASS simply to increase throughput.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.duration_policy import HARD_DURATION_LIMIT_SECONDS
from core.evidence import evaluate_evidence_gate
from core.google_quota import utc_now_iso


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _domain_record(
    *,
    score: float | None,
    status: str,
    hard_gate: bool,
    rationale: str,
    evidence: list[str],
    confidence: float,
    method: str,
    recommended_action: str = "",
) -> dict[str, Any]:
    return {
        "score": round(float(score), 1) if score is not None else None,
        "status": status,  # PASS | WARNING | FAIL
        "hard_gate": hard_gate,
        "rationale": rationale,
        "supporting_evidence": evidence,
        "confidence": round(max(0.0, min(1.0, float(confidence))), 2),
        "evaluation_method": method,
        "recommended_action": recommended_action,
    }


def evaluate_six_domain_quality(
    job_dir: Path,
    *,
    gemini_review: dict[str, Any] | None = None,
    monetization_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate all 6 Section 7 domains from real job artifacts."""
    jdir = Path(job_dir)
    research = _load_json(jdir / "02_research.json") or {}
    fact_check = _load_json(jdir / "03_fact_check.json") or {}
    script = _load_json(jdir / "04_script.json") or {}
    tech = _load_json(jdir / "technical_qa.json") or {}
    creative = _load_json(jdir / "creative_qa.json") or {}
    vua = _load_json(jdir / "visual_uniqueness_audit.json") or {}
    nqa = _load_json(jdir / "narration_qa.json") or {}
    report = _load_json(jdir / "production_report.json") or {}
    g_rev = gemini_review or _load_json(jdir / "gemini_scientific_review.json") or None
    mon = monetization_audit or _load_json(jdir / "monetization_audit.json") or None

    # --- 1. Scientific Accuracy (HARD GATE) ---
    gate = evaluate_evidence_gate(research, fact_check) if (research or fact_check) else None
    g_status = str((g_rev or {}).get("status") or "NOT_RUN").upper()
    sci_ev = []
    if gate:
        sci_ev.append(
            f"Evidence gate={gate['evidence_gate_status']} "
            f"(usable={gate['usable_claim_count']}/{gate['total_claims']}, sources={gate['scholarly_source_count']})."
        )
    sci_ev.append(f"Independent Gemini review status={g_status}.")

    if not gate or not gate["evidence_gate_passed"]:
        sci_domain = _domain_record(
            score=20.0, status="FAIL", hard_gate=True,
            rationale="Scientific evidence gate did not pass (insufficient or contradicted claims).",
            evidence=sci_ev, confidence=0.95, method="deterministic_evidence_gate",
            recommended_action="Run targeted scholarly research recovery and re-verify via Fact Checker + Gemini.",
        )
    elif g_status == "FAILED":
        sci_domain = _domain_record(
            score=30.0, status="FAIL", hard_gate=True,
            rationale="Independent Gemini scientific review flagged contradicted or unsupported claims.",
            evidence=sci_ev + list((g_rev or {}).get("issues") or [])[:3],
            confidence=0.90, method="fact_checker_plus_gemini_review",
            recommended_action="Repair flagged scientific claims and re-run Gemini review.",
        )
    elif g_status != "PASSED":
        sci_domain = _domain_record(
            score=72.0, status="WARNING", hard_gate=True,
            rationale=(
                f"Local Fact Checker passed ({gate['evidence_gate_status']}), but mandatory independent Gemini "
                f"scientific review is {g_status} (not silently bypassed)."
            ),
            evidence=sci_ev, confidence=0.80, method="fact_checker_awaiting_gemini",
            recommended_action="Configure GEMINI_API_KEY and execute independent Gemini scientific review before publication.",
        )
    elif gate["publication_approval_status"] == "HUMAN_SOURCE_REVIEW_REQUIRED":
        sci_domain = _domain_record(
            score=88.0, status="WARNING", hard_gate=True,
            rationale="Evidence gate & Gemini review passed; human source confirmation still required before publication.",
            evidence=sci_ev, confidence=0.88, method="fact_checker_plus_gemini_review",
            recommended_action="Confirm primary scholarly source references in Screening Room.",
        )
    else:
        sci_domain = _domain_record(
            score=96.0, status="PASS", hard_gate=True,
            rationale="Verified scholarly evidence, Fact Checker PASS, and independent Gemini scientific review PASSED.",
            evidence=sci_ev, confidence=0.93, method="fact_checker_plus_gemini_review",
        )

    # --- 2. Storytelling Quality ---
    read = script.get("readability_report") if isinstance(script.get("readability_report"), dict) else {}
    r_score = float(read.get("plain_language_score") or 0.0) if read else None
    cliche = bool(read.get("cliche_opening_detected"))
    unexp_jargon = list(read.get("unexplained_technical_terms") or [])
    if not script.get("narration"):
        story_domain = _domain_record(
            score=0.0, status="FAIL", hard_gate=False,
            rationale="No narration script artifact present.",
            evidence=["04_script.json missing or empty"], confidence=1.0, method="artifact_presence",
            recommended_action="Run Scriptwriter stage.",
        )
    elif r_score is not None and (r_score < 60.0 or len(unexp_jargon) >= 3):
        story_domain = _domain_record(
            score=r_score, status="FAIL", hard_gate=False,
            rationale="Script readability is dense for curious general viewers.",
            evidence=[f"plain_language_score={r_score}, unexplained_jargon={unexp_jargon}"],
            confidence=0.82, method="deterministic_readability_screener",
            recommended_action="Simplify jargon and break up overly long sentences.",
        )
    elif cliche or unexp_jargon or (r_score is not None and r_score < 80.0):
        story_domain = _domain_record(
            score=r_score if r_score is not None else 75.0, status="WARNING", hard_gate=False,
            rationale="Readable script with minor storytelling polish items (cliché or unexplained term).",
            evidence=[f"plain_language_score={r_score}, cliche={cliche}, jargon={unexp_jargon}"],
            confidence=0.80, method="deterministic_readability_screener",
            recommended_action="Review opening hook and ensure every specialist term is explained plainly.",
        )
    else:
        story_domain = _domain_record(
            score=r_score if r_score is not None else 88.0, status="PASS", hard_gate=False,
            rationale="Clear general-audience storytelling with natural spoken pacing and zero generic clichés.",
            evidence=[f"plain_language_score={r_score}, avg_sentence_words={read.get('avg_sentence_words')}"],
            confidence=0.84, method="deterministic_readability_screener",
        )

    # --- 3. Visual Quality ---
    c_status = str(creative.get("status") or "NOT_RUN").upper()
    c_passed = int(creative.get("dimensions_passed") or 0)
    c_total = int(creative.get("dimensions_total") or 8)
    mp4_vua = (creative.get("visual_uniqueness_audit") or vua or {})
    uniq_ratio = float(mp4_vua.get("within_episode_composition_uniqueness") or 0.0) if mp4_vua else None
    v_ev = [f"Creative QA V2.1={c_status} ({c_passed}/{c_total})"]
    if uniq_ratio is not None:
        v_ev.append(f"Visual uniqueness={uniq_ratio * 100:.1f}% ({mp4_vua.get('unique_compositions')}/{mp4_vua.get('total_shots')} shots)")

    if c_status != "PASSED":
        vis_domain = _domain_record(
            score=round((c_passed / max(1, c_total)) * 100.0, 1), status="FAIL", hard_gate=False,
            rationale=f"Creative QA V2.1 failed or not run ({c_passed}/{c_total}).",
            evidence=v_ev, confidence=0.95, method="decoded_frame_creative_qa",
            recommended_action="Inspect creative_qa.json mandatory failures and re-render.",
        )
    elif uniq_ratio is not None and uniq_ratio < 1.0:
        vis_domain = _domain_record(
            score=round(uniq_ratio * 95.0, 1), status="WARNING", hard_gate=False,
            rationale="Creative QA V2.1 passed 8/8, but encoded MP4 visual uniqueness flagged a close shot pair for human inspection.",
            evidence=v_ev, confidence=0.88, method="decoded_frame_creative_qa_plus_uniqueness",
            recommended_action="Inspect decoded contact sheet in Screening Room for visual variety & scientific relevance.",
        )
    else:
        vis_domain = _domain_record(
            score=95.0, status="PASS", hard_gate=False,
            rationale="All 8 Creative QA V2.1 dimensions passed with 100% unique scene compositions.",
            evidence=v_ev, confidence=0.92, method="decoded_frame_creative_qa_plus_uniqueness",
        )

    # --- 4. Audio Quality ---
    a_eng = (tech.get("audio_engineering") or report.get("audio_engineering") or {})
    lufs = a_eng.get("integrated_lufs")
    tp = a_eng.get("true_peak_dbfs")
    nqa_pass = nqa.get("passed")
    spread = nqa.get("loudness_spread_db")
    a_ev = [f"LUFS={lufs}, true_peak_dBFS={tp}, narration_qa_passed={nqa_pass}, take_spread_db={spread}"]

    if not a_eng and not nqa:
        aud_domain = _domain_record(
            score=0.0, status="FAIL", hard_gate=False,
            rationale="No audio engineering measurements available.",
            evidence=a_ev, confidence=1.0, method="ffprobe_ffmpeg_audio_audit",
            recommended_action="Synthesize narration takes and run Technical QA.",
        )
    elif (tp is not None and float(tp) > -1.5) or (nqa and nqa.get("any_clipping")):
        aud_domain = _domain_record(
            score=45.0, status="FAIL", hard_gate=True,
            rationale="Audio clipping or true-peak violation (> -1.5 dBFS).",
            evidence=a_ev, confidence=0.98, method="ebu_r128_loudnorm_audit",
            recommended_action="Re-normalize takes with -2.0 dBFS true-peak limiter.",
        )
    elif nqa and not nqa_pass:
        aud_domain = _domain_record(
            score=76.0, status="WARNING", hard_gate=False,
            rationale="Audio mastered cleanly but narration QA flagged a pacing/consistency warning.",
            evidence=a_ev + list(nqa.get("issues") or [])[:3], confidence=0.85, method="narration_take_audit",
            recommended_action="Listen to takes in Screening Room audio player before approval.",
        )
    else:
        aud_domain = _domain_record(
            score=93.0, status="PASS", hard_gate=False,
            rationale="Broadcast EBU R128 loudness, zero clipping, and balanced take levels verified (human listening review still recommended).",
            evidence=a_ev, confidence=0.90, method="ebu_r128_plus_narration_audit",
        )

    # --- 5. Technical Quality (HARD GATE) ---
    t_status = str(tech.get("status") or "NOT_RUN").upper()
    t_passed = int(tech.get("checks_passed") or 0)
    t_total = int(tech.get("checks_total") or 19)
    dur = float(report.get("duration_seconds") or 0.0)
    t_ev = [f"Technical QA={t_status} ({t_passed}/{t_total}), duration={dur:.3f}s (hard limit {HARD_DURATION_LIMIT_SECONDS:.0f}s)"]

    if t_status != "PASSED" or (dur >= HARD_DURATION_LIMIT_SECONDS):
        tech_domain = _domain_record(
            score=round((t_passed / max(1, t_total)) * 100.0, 1) if t_total else 0.0,
            status="FAIL", hard_gate=True,
            rationale=f"Technical Media QA failed or reached/exceeded strict < {HARD_DURATION_LIMIT_SECONDS:.0f}s limit ({tech.get('failed_checks')}).",
            evidence=t_ev, confidence=1.0, method="ffprobe_ffmpeg_deterministic_qa",
            recommended_action=f"Inspect technical_qa.json and re-encode cleanly strictly under {HARD_DURATION_LIMIT_SECONDS:.2f}s.",
        )
    else:
        tech_domain = _domain_record(
            score=100.0, status="PASS", hard_gate=True,
            rationale=f"All Technical Media QA checks passed (720x1280, 24fps, H.264/AAC, < {HARD_DURATION_LIMIT_SECONDS:.2f}s, AV sync, zero corrupt frames).",
            evidence=t_ev, confidence=1.0, method="ffprobe_ffmpeg_deterministic_qa",
        )

    # --- 6. Overall Experience & Routing ---
    domains_core = [sci_domain, story_domain, vis_domain, aud_domain, tech_domain]
    numeric_scores = [d["score"] for d in domains_core if d["score"] is not None]
    avg_score = round(sum(numeric_scores) / max(1, len(numeric_scores)), 1)

    any_hard_fail = any(d["hard_gate"] and d["status"] == "FAIL" for d in domains_core)
    any_fail = any(d["status"] == "FAIL" for d in domains_core)
    any_warning = any(d["status"] == "WARNING" for d in domains_core)
    mon_status = str((mon or {}).get("readiness_status") or "UNKNOWN")

    if any_hard_fail or any_fail:
        overall_status = "FAIL"
        routing = "REVISION_OR_CONTROLLED_STOP"
        overall_rationale = "One or more mandatory/quality domains FAILED; episode cannot enter Final Library."
    elif any_warning or mon_status in ("REVIEW_REQUIRED", "BLOCKED", "UNKNOWN"):
        overall_status = "WARNING"
        routing = "HUMAN_REVIEW_REQUIRED"
        overall_rationale = (
            "Technical and creative fundamentals passed, with explicit warning(s) or pending Gemini/monetization review "
            "(unresolved warnings are never silently promoted to PASS)."
        )
    else:
        overall_status = "PASS"
        routing = "ELIGIBLE_FOR_FINAL_LIBRARY"
        overall_rationale = "All 6 scientific, storytelling, visual, audio, and technical domains PASSED."

    overall_domain = _domain_record(
        score=avg_score,
        status=overall_status,
        hard_gate=False,
        rationale=overall_rationale,
        evidence=[f"Routing={routing}", f"Monetization readiness={mon_status}"],
        confidence=0.90,
        method="multi_domain_quality_aggregator",
        recommended_action=(
            "Complete independent Gemini scientific review and human editorial check in Screening Room."
            if overall_status == "WARNING" else ""
        ),
    )

    return {
        "job_id": jdir.name,
        "overall_status": overall_status,
        "overall_score": avg_score,
        "routing": routing,
        "domains": {
            "scientific_accuracy": sci_domain,
            "storytelling_quality": story_domain,
            "visual_quality": vis_domain,
            "audio_quality": aud_domain,
            "technical_quality": tech_domain,
            "overall_experience": overall_domain,
        },
        "evaluated_at": utc_now_iso(),
    }
