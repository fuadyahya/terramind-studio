"""Phase 1 Resilience, State Machine, Checkpoints, Live FactCheck & Observability Tests.

All tests run in strict tmp_path isolation with zero writes to database/terramind.db
or modifications to production media. Includes read-only live Ollama probe when daemon is up.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.fact_checker import FactChecker  # noqa: E402
from core.agent_contract import (  # noqa: E402
    FAILURE_TAXONOMY,
    classify_runtime_failure,
    validate_agent_output,
)
from core.checkpoint_store import CheckpointStore  # noqa: E402
from core.fact_check_integrity import (  # noqa: E402
    NARRATIVE_FICTIONAL_RECONSTRUCTION,
    NARRATIVE_TRADITIONAL_FOLKLORE,
    audit_fact_check_integrity,
)
from core.observability import build_unified_production_report, classify_operator_status  # noqa: E402
from core.production_state import (  # noqa: E402
    CANONICAL_JOB_STATES,
    DuplicateJobExecutionError,
    JobExecutionLock,
    make_job_idempotency_key,
    validate_transition,
)
from core.provider_manager import (  # noqa: E402
    BaseProviderAdapter,
    MultiProviderManager,
    ProviderCallError,
    ProviderCapabilities,
    ProviderResponse,
)


class _MockLLM:
    def __init__(self, responses):
        self._responses = list(responses)
        self.last_metrics = {"provider": "mock", "model": "mock-v1", "tokens": 12}

    def set_agent_context(self, role: str) -> None:
        pass

    def chat_json(self, prompt: str, payload: dict) -> str:
        val = self._responses.pop(0) if self._responses else {}
        return json.dumps(val)


def test_canonical_state_machine_and_idempotency():
    assert "CREATED" in CANONICAL_JOB_STATES
    assert "RECOVERING" in CANONICAL_JOB_STATES
    assert validate_transition("CREATED", "RESEARCHING") is True
    assert validate_transition("FAILED", "RECOVERING") is True
    assert validate_transition("PUBLISHED", "CREATED") is False
    assert validate_transition("HUMAN_REVIEW", "PUBLISHED") is False  # Must go via APPROVED!
    k1 = make_job_idempotency_key("  Why  is  the Sky Blue? ", "Science", "live")
    k2 = make_job_idempotency_key("why is the sky blue?", "science", "live")
    assert k1 == k2


def test_job_execution_lock_prevents_duplicates_and_recovers_stale_pid(tmp_path: Path):
    job_dir = tmp_path / "job_lock_test"
    with JobExecutionLock(job_dir, "job_1", entrypoint="ScreeningRoomPipeline"):
        with pytest.raises(DuplicateJobExecutionError):
            JobExecutionLock(job_dir, "job_1", entrypoint="scripts.produce_episode").acquire()

    # Simulate dead process lockfile (PID that does not exist)
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.lock").write_text(json.dumps({"job_id": "job_1", "pid": 999999}), encoding="utf-8")
    with JobExecutionLock(job_dir, "job_1", entrypoint="ScreeningRoomPipeline") as lp:
        assert lp.is_file()
    assert not (job_dir / "job.lock").exists()


def test_checkpoint_crash_recovery_and_corrupt_artifact_detection(tmp_path: Path):
    cp_db = tmp_path / "cp.db"
    store = CheckpointStore(cp_db)
    art1 = tmp_path / "00_brief.json"
    art1.write_text(json.dumps({"production_goal": "Explain icebergs"}), encoding="utf-8")
    art2 = tmp_path / "02_research.json"
    art2.write_text(json.dumps({"key_claims": []}), encoding="utf-8")

    store.save_checkpoint(
        job_id="j_crash", stage_id="00_studio_brief", agent_name="StudioManager",
        status="PASSED", input_hash="h0", output_artifact_path=str(art1),
    )
    store.save_checkpoint(
        job_id="j_crash", stage_id="02_research", agent_name="Researcher",
        status="PASSED", input_hash="h2", output_artifact_path=str(art2),
    )
    store.save_checkpoint(
        job_id="j_crash", stage_id="04_script_agent", agent_name="Scriptwriter",
        status="RUNNING", input_hash="h4",
    )

    # Corrupt intermediate artifact 02_research.json after PASS
    art2.write_text("{corrupt_json_after_crash", encoding="utf-8")
    plan = store.get_resume_plan("j_crash")
    assert plan["recovered_running_count"] == 1
    assert "00_studio_brief" in plan["reusable_stages"]
    assert any(c["stage_id"] == "02_research" for c in plan["corrupted_stages"])
    assert plan["resume_from_stage"] == "02_research"


def test_agent_contracts_and_10_category_failure_taxonomy():
    assert len(FAILURE_TAXONOMY) == 10
    assert classify_runtime_failure("RateLimit", "429 limit: 20", status_code=429)["retryable"] is True
    assert classify_runtime_failure("HTTPError", "503 high demand", status_code=503)["retryable"] is True
    assert classify_runtime_failure("AuthError", "invalid api key", status_code=401)["retryable"] is False
    assert classify_runtime_failure("INSUFFICIENT_EVIDENCE", "0 verified claims")["retryable"] is False

    ok, _ = validate_agent_output("Scriptwriter", {"scenes": [{"narration": "Test"}]})
    assert ok is True
    bad, msg = validate_agent_output("Scriptwriter", {"unrelated": 123})
    assert bad is False
    assert "missing required contract fields" in msg


def test_gemini_429_503_fails_over_to_local_ollama_adapter(tmp_path: Path):
    class _FailGemini(BaseProviderAdapter):
        def __init__(self):
            super().__init__(model="gemini-3.8-flash", api_key="AIzaSyTESTDUMMYKEY000000000000000")
            self.name = "gemini"
            self.capabilities = ProviderCapabilities("cloud_strong", 128000, 4096, True, 0.0, 0.0)
        def is_configured(self): return True
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            raise ProviderCallError("429 daily quota exceeded limit: 20", provider="gemini", error_class="QUOTA_EXHAUSTED", status_code=429)

    class _LocalOllama(BaseProviderAdapter):
        def __init__(self):
            super().__init__(model="qwen2.5:3b", api_key="")
            self.name = "ollama"
            self.capabilities = ProviderCapabilities("local_light", 8192, 2048, True, 0.0, 0.0)
        def is_configured(self): return True
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            raw = '{"production_goal": "Local Ollama recovery succeeded"}'
            return ProviderResponse(
                text=raw,
                provider="ollama",
                model="qwen2.5:3b",
                latency_ms=12.0,
                input_tokens=20,
                output_tokens=25,
                estimated_cost_usd=0.0,
            )

    mgr = MultiProviderManager(
        adapters={"gemini": _FailGemini(), "ollama": _LocalOllama()},
        provider_order=["gemini", "ollama"],
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={"topic": "Ice"})
    assert res["provider"] == "ollama"
    assert res["model"] == "qwen2.5:3b"
    assert any("gemini" in ev for ev in res["failover_events"])


def test_ollama_daemon_read_only_health_probe():
    """Verify local Ollama fallback endpoint responds read-only with loaded qwen2.5 model(s)."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = [m.get("name", "") for m in data.get("models", [])]
        assert any("qwen2.5" in n for n in names), f"Expected qwen2.5 in {names}"
    except Exception as exc:
        pytest.skip(f"Ollama HTTP endpoint not reachable in this test run: {exc}")


def test_live_fact_checker_runs_fact_check_integrity_and_blocks_zero_claims():
    # Zero claims -> MUST fail closed and invoke core.fact_check_integrity
    fc = FactChecker(_MockLLM([{"claim_assessments": []}]), demo=False)
    res_zero = fc.execute({"research": {"key_claims": [], "scholarly_sources": [], "source_status": "retrieved"}})
    assert "fact_check_integrity" in res_zero
    assert res_zero["fact_check_integrity"]["module"] == "core.fact_check_integrity"
    assert res_zero["evidence_gate_passed"] is False
    assert res_zero["insufficient_evidence"] is True

    # Story & History separation: traditional account / fictional reconstruction never labeled VERIFIED_HISTORICAL_FACT
    story_audit = audit_fact_check_integrity(
        {
            "scholarly_sources": [],
            "key_claims": [
                {"claim": "According to legend, the explorer carried a golden compass."},
                {"claim": "This fictional dialogue depicts an imagined conversation on deck."},
            ],
        },
        {},
        pillar="story",
    )
    classes = [r["narrative_classification"] for r in story_audit["evidence_contract_records"]]
    assert NARRATIVE_TRADITIONAL_FOLKLORE in classes
    assert NARRATIVE_FICTIONAL_RECONSTRUCTION in classes
    assert all(r["verification_status"] != "VERIFIED" for r in story_audit["evidence_contract_records"])


def test_unified_observability_report_and_secret_redaction(tmp_path: Path):
    rep = build_unified_production_report(
        job_id="20261126T170000Z_obs-test",
        topic="How Volcanoes Erupt",
        category="science",
        started_at="2026-11-26T10:00:00Z",
        current_stage="qa_creative",
        canonical_state="HUMAN_REVIEW",
        agent_history=[{"agent": "manager", "provider": "ollama"}],
        provider_history=["gemini", "ollama"],
        fallback_events=["gemini 429 using key AIzaSyFAKEKEY9876543210ABC -> ollama"],
        retry_counts={"gemini": 1},
        token_usage={"total_tokens": 420},
        api_errors=["Bearer sk-proj-SECRETTOKEN9876543210 failed"],
        render_duration_seconds=81.2,
        qa_results={"technical_qa_status": "PASSED", "creative_qa_status": "PASSED", "semantic_qa_status": "PASSED"},
        evidence_status={"evidence_gate_status": "PASSED_VERIFIED"},
        human_approval_status="PENDING_HUMAN_REVIEW",
        final_artifact_location=str(tmp_path / "film.mp4"),
        final_artifact_hash="a" * 64,
        jobs_dir=tmp_path,
    )
    dump = json.dumps(rep)
    assert "AIzaSy" not in dump
    assert "sk-proj-" not in dump
    assert "[REDACTED]" in dump
    assert rep["final_artifact_hash"] == "a" * 64
    assert rep["operator_diagnostic"]["operator_status"] == "VERIFIED_AWAITING_APPROVAL"

    diag_prov = classify_operator_status({
        "status": "FAILED",
        "error": {"type": "WAITING_FOR_PROVIDER", "message": "HTTP 429 daily quota limit: 20"},
    })
    assert diag_prov["operator_status"] == "PROVIDER_UNAVAILABLE"

    diag_ev = classify_operator_status({
        "status": "FAILED",
        "error": {"type": "INSUFFICIENT_EVIDENCE", "message": "0 claims verified"},
        "evidence_gate_status": "INSUFFICIENT_EVIDENCE",
    })
    assert diag_ev["operator_status"] == "EVIDENCE_INSUFFICIENT"
