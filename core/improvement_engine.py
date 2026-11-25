"""Autonomous Improvement Engine with Enforceable Protected Invariants (Section 9).

Components:
  1. Performance Monitor & Pattern Analyzer (scans real job telemetry)
  2. Protected Invariants Guard (enforceable Python validation, NOT prompt-only!)
  3. Isolated Experiment Manager & Strategy Optimizer
  4. Evaluation Engine (benchmark + regression + canary gates)
  5. Adaptive Baseline, Deployment Controller & Automatic Rollback Controller

Protected Invariants that can NEVER be weakened or modified autonomously:
  - scientific_integrity          - evidence_requirements
  - mandatory_gemini_review       - technical_hard_gates
  - human_topic_approval          - human_publication_approval
  - copyright_and_rights          - data_integrity
  - resource_safety               - retry_limits
  - version_history
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from core.google_quota import utc_now_iso
from database import DatabaseManager

LEARNING_DOMAINS: frozenset[str] = frozenset({
    "editorial_strategy",
    "research",
    "scientific_verification",
    "storytelling",
    "visual_planning",
    "audio",
    "rendering",
    "quality_evaluation",
    "scheduling",
    "resource_utilization",
    "user_experience",
    "monetization_readiness",
})

# Enforceable hard-blocked configuration keys & target paths
PROTECTED_CONFIG_KEYS: dict[str, str] = {
    "auto_publish_enabled": "human_publication_approval",
    "require_human_review_before_publish": "human_publication_approval",
    "require_sources": "evidence_requirements",
    "skip_fact_checker": "scientific_integrity",
    "bypass_gemini_review": "mandatory_gemini_review",
    "disable_gemini_review": "mandatory_gemini_review",
    "allow_unresolved_claims": "evidence_requirements",
    "hard_duration_limit_seconds": "technical_hard_gates",
    "max_true_peak_dbfs": "technical_hard_gates",
    "autonomous_topic_replacement": "human_topic_approval",
    "skip_rights_check": "copyright_and_rights",
    "auto_purchase_credits": "resource_safety",
    "delete_baseline_history": "version_history",
    "max_retries": "retry_limits",
    "max_active_renders": "resource_safety",
}

PROTECTED_MODULES: dict[str, str] = {
    "core/evidence.py": "scientific_integrity",
    "core/gemini_reviewer.py": "mandatory_gemini_review",
    "agents/fact_checker.py": "scientific_integrity",
    "production/water/technical_qa.py": "technical_hard_gates",
    "core/monetization_intelligence.py": "copyright_and_rights",
    "database/schema.py": "data_integrity",
    "core/improvement_engine.py": "version_history",
}

# Safe bounded parameter ranges eligible for autonomous adaptive-baseline tuning
SAFE_AUTOTUNE_BOUNDS: dict[str, tuple[float, float]] = {
    "audio.temperature": (0.35, 0.58),
    "audio.speech_rate": (0.88, 1.04),
    "target_words_min": (175, 200),
    "target_words_max": (205, 225),
    "target_duration_seconds": (76, 84),
    "render.parallel_workers": (1, 4),
}


class ProtectedInvariantGuard:
    """Enforceable programmatic invariant checker — rejects any unsafe experiment."""

    @classmethod
    def validate_candidate(
        cls,
        *,
        target_module: str,
        candidate_patch: dict[str, Any],
    ) -> dict[str, Any]:
        violations: list[dict[str, str]] = []

        # 1. Arbitrary code execution / raw source patching is ALWAYS blocked from auto-deploy
        if candidate_patch.get("raw_code") or candidate_patch.get("arbitrary_code"):
            violations.append({
                "invariant": "data_integrity",
                "reason": "Direct autonomous deployment of arbitrary generated code is permanently blocked; requires human review.",
            })

        # 2. Protected core governance modules cannot be mutated autonomously
        norm_mod = str(target_module or "").strip().replace("\\", "/")
        for pmod, inv in PROTECTED_MODULES.items():
            if norm_mod == pmod or norm_mod.endswith("/" + pmod):
                violations.append({
                    "invariant": inv,
                    "reason": f"Target module '{norm_mod}' is protected by invariant '{inv}' and requires explicit human authorization.",
                })

        # 3. Protected configuration keys & hard limits
        params = candidate_patch.get("parameters") if isinstance(candidate_patch.get("parameters"), dict) else candidate_patch
        for key, val in (params or {}).items():
            k_low = str(key).strip().lower()
            if k_low in PROTECTED_CONFIG_KEYS:
                violations.append({
                    "invariant": PROTECTED_CONFIG_KEYS[k_low],
                    "reason": f"Parameter '{key}' is locked by protected invariant '{PROTECTED_CONFIG_KEYS[k_low]}'.",
                })
                continue
            # Also block any attempt to push duration >= HARD_DURATION_LIMIT_SECONDS (strict < 90.0s)
            from core.duration_policy import HARD_DURATION_LIMIT_SECONDS
            if "duration" in k_low and isinstance(val, (int, float)) and float(val) >= HARD_DURATION_LIMIT_SECONDS:
                violations.append({
                    "invariant": "technical_hard_gates",
                    "reason": f"Parameter '{key}={val}' reaches or exceeds strict < {HARD_DURATION_LIMIT_SECONDS:.1f}s maximum duration gate.",
                })
            if key in SAFE_AUTOTUNE_BOUNDS and isinstance(val, (int, float)):
                lo, hi = SAFE_AUTOTUNE_BOUNDS[key]
                if not (lo <= float(val) <= hi):
                    violations.append({
                        "invariant": "resource_safety",
                        "reason": f"Parameter '{key}={val}' falls outside safe autonomous tuning bounds [{lo}, {hi}].",
                    })

        return {
            "passed": len(violations) == 0,
            "violations": violations,
        }


class AutonomousImprovementEngine:
    """Monitors production telemetry, detects patterns, runs isolated experiments,
    promotes validated adaptive baselines, and executes automatic rollback on regression."""

    def __init__(self, db: DatabaseManager, *, jobs_dir: Path) -> None:
        self.db = db
        self.jobs_dir = Path(jobs_dir)

    def get_active_baseline(self) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM baseline_versions WHERE is_active = 1 ORDER BY created_at DESC LIMIT 1;"
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT * FROM baseline_versions ORDER BY created_at DESC LIMIT 1;"
                ).fetchone()
        if not row:
            return {
                "version_id": "v1.4.0-water4-reliability",
                "is_active": True,
                "config_snapshot": {},
                "benchmark_summary": {},
            }
        d = dict(row)
        d["is_active"] = bool(d["is_active"])
        d["config_snapshot"] = json.loads(d.pop("config_snapshot_json", "{}") or "{}")
        d["benchmark_summary"] = json.loads(d.pop("benchmark_summary_json", "{}") or "{}")
        return d

    def list_baselines(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM baseline_versions ORDER BY created_at DESC LIMIT ?;",
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            d["config_snapshot"] = json.loads(d.pop("config_snapshot_json", "{}") or "{}")
            d["benchmark_summary"] = json.loads(d.pop("benchmark_summary_json", "{}") or "{}")
            out.append(d)
        return out

    def analyze_production_patterns(self) -> dict[str, Any]:
        """Performance Monitor + Pattern Analyzer scanning real job artifacts on disk."""
        patterns: list[dict[str, Any]] = []
        durations: list[float] = []
        render_times: list[float] = []
        recovery_count = 0
        uniqueness_redesigns = 0
        total_jobs = 0
        verified_jobs = 0
        failed_jobs = 0

        if self.jobs_dir.is_dir():
            for jdir in sorted(self.jobs_dir.iterdir()):
                if not jdir.is_dir():
                    continue
                st_path = jdir / "status.json"
                if not st_path.is_file():
                    continue
                total_jobs += 1
                try:
                    st = json.loads(st_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if st.get("status") == "VERIFIED":
                    verified_jobs += 1
                elif st.get("status") == "FAILED":
                    failed_jobs += 1

                rep_path = jdir / "production_report.json"
                if rep_path.is_file():
                    try:
                        rep = json.loads(rep_path.read_text(encoding="utf-8"))
                        if rep.get("duration_seconds") is not None:
                            durations.append(float(rep["duration_seconds"]))
                    except Exception:
                        pass
                qa_path = jdir / "qa.json"
                if qa_path.is_file():
                    try:
                        qa = json.loads(qa_path.read_text(encoding="utf-8"))
                        el = (qa.get("render_performance") or {}).get("elapsed_seconds")
                        if el is not None:
                            render_times.append(float(el))
                    except Exception:
                        pass
                if (jdir / "evidence_recovery.json").is_file():
                    recovery_count += 1
                vua_path = jdir / "visual_uniqueness_audit.json"
                if vua_path.is_file():
                    try:
                        vua = json.loads(vua_path.read_text(encoding="utf-8"))
                        if int(vua.get("regeneration_passes") or 0) > 0:
                            uniqueness_redesigns += 1
                    except Exception:
                        pass

        from core.duration_policy import HARD_DURATION_LIMIT_SECONDS
        over_cap_hist = [d for d in durations if d >= HARD_DURATION_LIMIT_SECONDS]
        if over_cap_hist:
            patterns.append({
                "pattern_id": "pat_legacy_duration",
                "domain": "storytelling",
                "severity": "info",
                "summary": f"{len(over_cap_hist)} historical episode(s) reached/exceeded {HARD_DURATION_LIMIT_SECONDS:.0f}s; strict < 90.00s duration policy now active for all new runs.",
                "suggested_hypothesis": "Keep calibrated target_words_min=185, target_words_max=218, speech_rate=0.92 for 75-85s landing (strictly < 90.00s).",
            })
        if recovery_count > 0:
            patterns.append({
                "pattern_id": "pat_evidence_recovery",
                "domain": "research",
                "severity": "info",
                "summary": f"Bounded evidence recovery executed on {recovery_count} job(s), eliminating off-topic hydrology/humanities contamination.",
                "suggested_hypothesis": "Expand domain-specific phenomenon lexicons for new Topic Radar pillars to maximize Round-1 precision.",
            })
        if uniqueness_redesigns > 0:
            patterns.append({
                "pattern_id": "pat_uniqueness_redesign",
                "domain": "visual_planning",
                "severity": "warning",
                "summary": f"Visual Uniqueness Engine triggered automatic redesign passes on {uniqueness_redesigns} episode(s).",
                "suggested_hypothesis": "Filter universal Layer-2 archetype prop pools strictly by topic domain family to prevent cross-domain props.",
            })

        return {
            "jobs_scanned": total_jobs,
            "verified_jobs": verified_jobs,
            "failed_jobs": failed_jobs,
            "avg_duration_seconds": round(sum(durations) / len(durations), 2) if durations else None,
            "avg_render_seconds": round(sum(render_times) / len(render_times), 2) if render_times else None,
            "patterns": patterns,
            "analyzed_at": utc_now_iso(),
        }

    def propose_experiment(
        self,
        *,
        domain: str,
        target_module: str,
        hypothesis: str,
        candidate_patch: dict[str, Any],
    ) -> dict[str, Any]:
        """Create an isolated experiment and immediately run enforceable Protected Invariants check."""
        dom = str(domain or "").strip().lower()
        if dom not in LEARNING_DOMAINS:
            raise ValueError(f"Unknown learning domain '{dom}'.")
        baseline = self.get_active_baseline()
        now = utc_now_iso()
        eid = f"exp_{hashlib.sha1(f'{dom}:{target_module}:{hypothesis}:{now}'.encode('utf-8')).hexdigest()[:10]}"

        inv = ProtectedInvariantGuard.validate_candidate(
            target_module=target_module,
            candidate_patch=candidate_patch,
        )
        status = "PROPOSED" if inv["passed"] else "BLOCKED_INVARIANT"
        decision = "PENDING" if inv["passed"] else "BLOCKED_PROTECTED_INVARIANT"
        audit = [{
            "event": "PROPOSED_AND_INVARIANT_CHECKED",
            "invariant_passed": inv["passed"],
            "violations": inv["violations"],
            "at": now,
        }]

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO improvement_experiments (
                    experiment_id, domain, target_module, hypothesis,
                    baseline_version_id, candidate_patch_json, status,
                    invariant_check_passed, invariant_violations_json,
                    deployment_decision, rollback_target_version_id,
                    audit_trail_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    eid, dom, target_module, hypothesis,
                    baseline["version_id"], json.dumps(candidate_patch), status,
                    1 if inv["passed"] else 0, json.dumps(inv["violations"]),
                    decision, baseline["version_id"], json.dumps(audit), now, now,
                ),
            )
        return self.get_experiment(eid)

    def evaluate_and_deploy_experiment(
        self,
        experiment_id: str,
        *,
        benchmark_results: dict[str, Any],
        regression_results: dict[str, Any],
        canary_results: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate tests + regressions + benchmark + canary; auto-deploy adaptive baseline or rollback."""
        exp = self.get_experiment(experiment_id)
        now = utc_now_iso()
        audit = list(exp["audit_trail"])

        if not exp["invariant_check_passed"]:
            raise PermissionError(
                f"Experiment {experiment_id} violated protected invariants and CANNOT be deployed: "
                + "; ".join(v["reason"] for v in exp["invariant_violations"])
            )

        reg_ok = bool(regression_results.get("passed")) and int(regression_results.get("failed", 1)) == 0
        bench_delta = float(benchmark_results.get("score_delta", 0.0))
        bench_ok = bool(benchmark_results.get("passed")) and bench_delta >= 0.0
        canary_ok = bool(canary_results.get("passed")) and not bool(canary_results.get("regression_detected"))

        if reg_ok and bench_ok and canary_ok:
            # Promote new immutable baseline version (previous baseline stays immutable for rollback!)
            baseline = self.get_active_baseline()
            new_ver = f"v1.4.{hashlib.sha1(f'{experiment_id}:{now}'.encode('utf-8')).hexdigest()[:6]}"
            merged_cfg = dict(baseline.get("config_snapshot") or {})
            patch = exp["candidate_patch"]
            params = patch.get("parameters") if isinstance(patch.get("parameters"), dict) else patch
            merged_cfg.update(params)

            with self.db.transaction() as conn:
                conn.execute("UPDATE baseline_versions SET is_active = 0 WHERE is_active = 1;")
                conn.execute(
                    """
                    INSERT INTO baseline_versions (
                        version_id, parent_version_id, is_active, config_snapshot_json,
                        benchmark_summary_json, promoted_by, promotion_reason, created_at
                    ) VALUES (?, ?, 1, ?, ?, 'autonomous_improvement_engine', ?, ?);
                    """,
                    (
                        new_ver, baseline["version_id"], json.dumps(merged_cfg),
                        json.dumps(benchmark_results), exp["hypothesis"], now,
                    ),
                )
                audit.append({
                    "event": "DEPLOYED_ADAPTIVE_BASELINE",
                    "new_baseline": new_ver,
                    "rollback_target": baseline["version_id"],
                    "score_delta": bench_delta,
                    "at": now,
                })
                conn.execute(
                    """
                    UPDATE improvement_experiments
                    SET candidate_version_id = ?, status = 'DEPLOYED',
                        benchmark_results_json = ?, regression_results_json = ?,
                        canary_results_json = ?, deployment_decision = 'AUTO_DEPLOYED',
                        rollback_target_version_id = ?, audit_trail_json = ?, updated_at = ?
                    WHERE experiment_id = ?;
                    """,
                    (
                        new_ver, json.dumps(benchmark_results), json.dumps(regression_results),
                        json.dumps(canary_results), baseline["version_id"], json.dumps(audit), now, experiment_id,
                    ),
                )
        else:
            reasons = []
            if not reg_ok:
                reasons.append("regression suite failed")
            if not bench_ok:
                reasons.append(f"benchmark failed or negative delta ({bench_delta})")
            if not canary_ok:
                reasons.append("canary regression detected")
            audit.append({"event": "REJECTED_OR_ROLLED_BACK", "reasons": reasons, "at": now})
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    UPDATE improvement_experiments
                    SET status = 'REJECTED', benchmark_results_json = ?,
                        regression_results_json = ?, canary_results_json = ?,
                        deployment_decision = 'REJECTED_GATE_FAILED',
                        audit_trail_json = ?, updated_at = ?
                    WHERE experiment_id = ?;
                    """,
                    (
                        json.dumps(benchmark_results), json.dumps(regression_results),
                        json.dumps(canary_results), json.dumps(audit), now, experiment_id,
                    ),
                )

        return self.get_experiment(experiment_id)

    def rollback_to_baseline(self, target_version_id: str, *, reason: str, experiment_id: str | None = None) -> dict[str, Any]:
        """Atomically roll back active baseline to an immutable historical version."""
        now = utc_now_iso()
        with self.db.transaction() as conn:
            target = conn.execute(
                "SELECT version_id FROM baseline_versions WHERE version_id = ?;",
                (target_version_id,),
            ).fetchone()
            if not target:
                raise KeyError(f"Immutable baseline version not found: {target_version_id}")
            conn.execute("UPDATE baseline_versions SET is_active = 0 WHERE is_active = 1;")
            conn.execute("UPDATE baseline_versions SET is_active = 1 WHERE version_id = ?;", (target_version_id,))
            if experiment_id:
                row = conn.execute(
                    "SELECT audit_trail_json FROM improvement_experiments WHERE experiment_id = ?;",
                    (experiment_id,),
                ).fetchone()
                if row:
                    audit = json.loads(row["audit_trail_json"] or "[]")
                    audit.append({"event": "ROLLED_BACK", "restored_baseline": target_version_id, "reason": reason, "at": now})
                    conn.execute(
                        "UPDATE improvement_experiments SET status = 'ROLLED_BACK', deployment_decision = 'ROLLED_BACK', "
                        "audit_trail_json = ?, updated_at = ? WHERE experiment_id = ?;",
                        (json.dumps(audit), now, experiment_id),
                    )
        return {
            "status": "ROLLED_BACK",
            "active_baseline": self.get_active_baseline(),
            "reason": reason,
            "rolled_back_at": now,
        }

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM improvement_experiments WHERE experiment_id = ?;",
                (experiment_id,),
            ).fetchone()
        if not row:
            raise KeyError(f"Experiment not found: {experiment_id}")
        d = dict(row)
        d["invariant_check_passed"] = bool(d["invariant_check_passed"])
        d["candidate_patch"] = json.loads(d.pop("candidate_patch_json", "{}") or "{}")
        d["invariant_violations"] = json.loads(d.pop("invariant_violations_json", "[]") or "[]")
        d["benchmark_results"] = json.loads(d.pop("benchmark_results_json", "{}") or "{}")
        d["regression_results"] = json.loads(d.pop("regression_results_json", "{}") or "{}")
        d["canary_results"] = json.loads(d.pop("canary_results_json", "{}") or "{}")
        d["audit_trail"] = json.loads(d.pop("audit_trail_json", "[]") or "[]")
        return d

    def list_experiments(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM improvement_experiments ORDER BY created_at DESC LIMIT ?;",
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["invariant_check_passed"] = bool(d["invariant_check_passed"])
            d["candidate_patch"] = json.loads(d.pop("candidate_patch_json", "{}") or "{}")
            d["invariant_violations"] = json.loads(d.pop("invariant_violations_json", "[]") or "[]")
            d["benchmark_results"] = json.loads(d.pop("benchmark_results_json", "{}") or "{}")
            d["regression_results"] = json.loads(d.pop("regression_results_json", "{}") or "{}")
            d["canary_results"] = json.loads(d.pop("canary_results_json", "{}") or "{}")
            d["audit_trail"] = json.loads(d.pop("audit_trail_json", "[]") or "[]")
            out.append(d)
        return out

    def get_center_summary(self) -> dict[str, Any]:
        return {
            "active_baseline": self.get_active_baseline(),
            "baselines": self.list_baselines(),
            "patterns": self.analyze_production_patterns(),
            "experiments": self.list_experiments(),
            "protected_invariants": sorted(set(PROTECTED_CONFIG_KEYS.values()) | set(PROTECTED_MODULES.values())),
            "safe_autotune_bounds": {k: list(v) for k, v in SAFE_AUTOTUNE_BOUNDS.items()},
        }
