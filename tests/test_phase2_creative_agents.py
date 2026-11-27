"""Phase 2 Milestone 3 tests: 21-role Creative DAG, CapabilityModelRouter & Post-Script Fact-Check QA."""
from __future__ import annotations

import json
from pathlib import Path

from core.agent_contract import validate_agent_output
from core.creative_orchestrator import (
    LOGICAL_AGENT_GRAPH,
    CapabilityModelRouter,
    build_agent_execution_report,
    verify_script_against_dossier,
)


def test_logical_agent_graph_has_21_roles_and_is_acyclic():
    from core.creative_orchestrator import validate_logical_agent_dag
    assert len(LOGICAL_AGENT_GRAPH) == 21
    check = validate_logical_agent_dag()
    assert check["valid"] is True
    assert check["acyclic"] is True
    assert len(check["topological_order"]) == 21


def test_capability_model_router_separates_light_local_and_complex_failover():
    class FakeOllamaAdapter:
        default_model = "qwen2.5:1.5b"
        def is_available(self): return True
        def list_installed_models(self): return ["qwen2.5:3b", "qwen2.5:1.5b"]

    class FakePM:
        provider_order = ["gemini", "groq", "openai", "ollama"]
        _adapters = {"ollama": FakeOllamaAdapter()}

    router = CapabilityModelRouter(provider_manager=FakePM(), prefer_local_light=True)
    light = router.select_route("topic_scoring")
    heavy = router.select_route("scriptwriting")
    assert light["tier"] == "light"
    assert light["primary_provider"] == "ollama"
    assert light["preferred_local_model"] == "qwen2.5:1.5b"
    assert heavy["tier"] == "complex"
    assert heavy["provider_order"] == ["gemini", "groq", "openai", "ollama"]


def test_post_script_fact_check_qa_blocks_leaked_contradicted_claim():
    research = {
        "topic": "Why does ice float on liquid water?",
        "key_claims": [{"claim": "Hydrogen bonds form an open hexagonal crystalline lattice in ice that is less dense than liquid water."}],
        "scholarly_sources": [{"title": "Hydrogen bonding in ice", "abstract": "Ice has lower density (~0.917 g/cm3) than liquid water at 0 C."}],
    }
    fact_check = {
        "safe_wording": ["Hydrogen bonds lock water molecules into an open crystal lattice."],
        "claims_that_must_not_be_used": ["Ice floats because trapped air bubbles make frozen water buoyant."],
    }
    bad_script = {
        "title": "Why Ice Floats",
        "narration": "Ice floats because trapped air bubbles make frozen water buoyant inside the block.",
    }
    bad_res = verify_script_against_dossier(bad_script, research, fact_check, pillar="science")
    assert bad_res["passed"] is False
    assert any(v["code"] == "CONTRADICTED_CLAIM_LEAK" for v in bad_res["violations"])

    good_script = {
        "title": "Why Ice Floats",
        "narration": "Liquid water stays dense, but as temperature drops, hydrogen bonds lock molecules into an open hexagonal lattice so ice floats.",
    }
    good_res = verify_script_against_dossier(good_script, research, fact_check, pillar="science")
    assert good_res["passed"] is True
    ok, msg = validate_agent_output("PostScriptFactCheckQA", good_res)
    assert ok, msg


def test_agent_execution_report_validates_contract(tmp_path: Path):
    (tmp_path / "04b_post_script_fact_check.json").write_text(
        json.dumps({"passed": True, "status": "PASS", "grounded_claim_ratio": 1.0}),
        encoding="utf-8",
    )
    rep = build_agent_execution_report(tmp_path, {"stages": [{"key": "script", "state": "PASSED", "detail": "ok"}]})
    ok, msg = validate_agent_output("CreativeOrchestrator", rep)
    assert ok, msg
    assert rep["dag"]["logical_agent_count"] == 21
    assert rep["contracts"]["PostScriptFactCheckQA"]["contract_valid"] is True
