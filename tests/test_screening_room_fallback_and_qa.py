"""Tests for Screening Room Fallback Integration, Creative QA Hook/Continuity Repair & Visual Uniqueness."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agents.scriptwriter import (
    Scriptwriter,
    regenerate_script_for_hook_and_continuity,
    validate_script_hook_and_continuity,
)
from core.checkpoint_store import CheckpointStore, compute_payload_hash
from core.llm import GeminiError, HybridLLMClient
from core.provider_manager import (
    AGENT_ROUTING_POLICIES,
    BaseProviderAdapter,
    MultiProviderManager,
    ProviderCapabilities,
    ProviderResponse,
    get_agent_routing_policy,
)
from production.water import site as site_mod
from production.water.semantic.planner import plan_episode_scene_graphs


class _StubAdapter(BaseProviderAdapter):
    def __init__(self, name: str, *, model: str, api_key: str = "k", tier: str = "cloud_strong", outcomes: list[Any] | None = None) -> None:
        super().__init__(model=model, api_key=api_key)
        self.name = name
        self.capabilities = ProviderCapabilities(tier, 128000, 4096)
        self._outcomes = list(outcomes or [])

    def is_configured(self) -> bool:
        return bool(self.api_key) if self.name != "ollama" else bool(self.model)

    def generate_json(self, system_prompt: str, user_payload: dict[str, Any], *, model: str | None = None, timeout: float | None = None) -> ProviderResponse:
        nxt = self._outcomes.pop(0) if self._outcomes else {"ok": True}
        if isinstance(nxt, Exception):
            raise nxt
        return ProviderResponse(text=json.dumps(nxt), provider=self.name, model=self.model, latency_ms=10.0)


# 1. Gemini 429 on Screening Room -> Ollama fallback (without mutating global os.environ)
def test_01_screening_room_gemini_429_fails_over_to_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    from core import provider_manager as pm

    oll = _StubAdapter("ollama", model="qwen2.5:3b", api_key="", tier="local_light", outcomes=[{"production_goal": "via_ollama_429"}])
    fake_mgr = MultiProviderManager(
        adapters={"gemini": _StubAdapter("gemini", model="gemini-3.8-flash", api_key=""), "ollama": oll},
        provider_order=["gemini", "ollama"],
        sleep_fn=lambda _: None,
    )
    monkeypatch.setattr(pm, "get_provider_manager", lambda: fake_mgr)

    client = HybridLLMClient({"provider": "hybrid", "primary": "gemini", "allow_fallback": False}, multi_provider_failover=True)
    monkeypatch.setattr(client.gemini, "is_configured", lambda: True)
    monkeypatch.setattr(
        client.gemini,
        "chat_json",
        lambda *a, **kw: (_ for _ in ()).throw(
            GeminiError("HTTP 429 daily quota exhausted", category="daily_quota_exhausted", retryable=False, status_code=429)
        ),
    )
    client.set_agent_context("Studio Director")
    res = json.loads(client.chat_json("sys", {"topic": "Why Does Time Seem to Speed Up as You Get Older?"}))
    assert res["production_goal"] == "via_ollama_429"
    assert client.last_metrics["provider"] == "ollama"
    assert client.last_metrics["status"] == "FAILOVER"


# 2. Gemini 503 on Screening Room -> fallback
def test_02_screening_room_gemini_503_fails_over(monkeypatch: pytest.MonkeyPatch) -> None:
    from core import provider_manager as pm

    oll = _StubAdapter("ollama", model="qwen2.5:3b", api_key="", tier="local_light", outcomes=[{"production_goal": "via_ollama_503"}])
    fake_mgr = MultiProviderManager(
        adapters={"gemini": _StubAdapter("gemini", model="gemini-3.8-flash", api_key=""), "ollama": oll},
        provider_order=["gemini", "ollama"],
        sleep_fn=lambda _: None,
    )
    monkeypatch.setattr(pm, "get_provider_manager", lambda: fake_mgr)

    client = HybridLLMClient({"provider": "hybrid", "primary": "gemini", "allow_fallback": False}, multi_provider_failover=True)
    monkeypatch.setattr(client.gemini, "is_configured", lambda: True)
    monkeypatch.setattr(
        client.gemini,
        "chat_json",
        lambda *a, **kw: (_ for _ in ()).throw(
            GeminiError("HTTP 503 UNAVAILABLE", category="service_unavailable", retryable=True, status_code=503)
        ),
    )
    client.set_agent_context("Studio Director")
    res = json.loads(client.chat_json("sys", {"topic": "Time perception"}))
    assert res["production_goal"] == "via_ollama_503"
    assert client.last_metrics["provider"] == "ollama"


# 3. Manager and all agents use correct provider routing policies
def test_03_all_agents_have_explicit_provider_routing() -> None:
    required_agents = [
        "manager",
        "studio director",
        "trend scout",
        "researcher",
        "fact checker",
        "scriptwriter",
        "creative director",
        "voice director",
    ]
    for name in required_agents:
        pol = get_agent_routing_policy(name)
        assert pol.primary_provider == "gemini"
        assert pol.fallback_providers == ("groq", "openai", "ollama")
        assert pol.local_fallback_allowed is True
        assert pol.maximum_retries >= 1
    assert len(AGENT_ROUTING_POLICIES) >= 8


# 4. Hook validator rejects generic cliché & flat declarative openings
def test_04_hook_validator_rejects_generic_and_flat_openings() -> None:
    topic = "Why Does Time Seem to Speed Up as You Get Older?"
    flat_script = {
        "title": topic,
        "hook": "Time is measured in seconds and minutes.",
        "narration": "Time is measured in seconds and minutes. People notice years passing faster as they age.",
    }
    cliche_script = {
        "title": topic,
        "hook": "Have you ever wondered why time speeds up?",
        "narration": "Have you ever wondered why time seems to speed up as you get older?",
    }
    strong_script = {
        "title": topic,
        "hook": "Why did one childhood summer feel endless, while an entire adult year vanishes in a blink?",
        "narration": (
            "Why did one childhood summer feel endless, while an entire adult year seems to speed up and vanish in a blink? "
            "As you get older, your brain compresses familiar routines so time feels faster in memory."
        ),
    }
    assert validate_script_hook_and_continuity(topic, flat_script)["hook_passed"] is False
    assert validate_script_hook_and_continuity(topic, cliche_script)["hook_passed"] is False
    assert validate_script_hook_and_continuity(topic, strong_script)["hook_passed"] is True


# 5. Continuity validator detects scenes drifting away from the episode topic
def test_05_continuity_validator_detects_off_topic_drift() -> None:
    topic = "Why Does Time Seem to Speed Up as You Get Older?"
    drifting = {
        "title": topic,
        "narration": "Why does time seem to speed up as you get older?",
        "scenes": [
            {"narration": "Why does time seem to speed up as you get older?"},
            {"narration": "A bakery opens early in the morning with fresh bread."},
            {"narration": "Cars drive across a busy highway during rush hour."},
            {"narration": "Ocean waves crash against rocky coastal cliffs."},
            {"narration": "Clouds drift slowly over distant mountain peaks."},
        ],
    }
    rep = validate_script_hook_and_continuity(topic, drifting)
    assert rep["continuity_passed"] is False
    assert rep["subject_scene_ratio"] < 0.6


# 6. Bounded regeneration repairs Hook & Continuity without altering Creative QA thresholds
def test_06_bounded_regeneration_repairs_hook_and_continuity() -> None:
    topic = "Why Does Time Seem to Speed Up as You Get Older?"
    bad_draft = {
        "title": topic,
        "hook": "Clocks tick steadily.",
        "narration": "Clocks tick steadily. Bakers bake bread. Cars drive fast. Waves hit rocks. Clouds float.",
        "closing_line": "Done.",
    }
    good_revised = {
        "title": topic,
        "hook": "Why did one childhood summer feel endless while an adult year speeds by?",
        "narration": (
            "Why did one childhood summer feel endless while an adult year seems to speed up and vanish? "
            "When you are younger, every new experience forces your brain to record dense memories of time. "
            "As you get older, daily routines repeat, so your brain encodes fewer fresh details as time passes. "
            "Psychologists also note proportional time: one year is a huge fraction of a child's life, yet a tiny slice when you get older. "
            "Seeking novel experiences slows down how fast time feels in hindsight, no matter how much older you get."
        ),
        "closing_line": "Novelty stretches memory so time stops racing past.",
        "word_count": 90,
        "pronunciation_notes": [],
    }

    class _FakeLLM:
        def set_agent_context(self, role: str) -> None:
            pass

        def chat_json(self, sys_p: str, payload: dict[str, Any]) -> str:
            return json.dumps(good_revised)

    sw = Scriptwriter(_FakeLLM(), demo=False)
    fixed, rep, attempts = regenerate_script_for_hook_and_continuity(
        sw,
        {"topic": topic, "target_words": {"min": 40, "max": 250}},
        bad_draft,
        max_attempts=2,
    )
    assert attempts == 1
    assert rep["passed"] is True
    assert rep["hook_passed"] is True
    assert rep["continuity_passed"] is True
    assert fixed["hook"].endswith("?")


# 7. Checkpoint & resume do not duplicate validated stages
def test_07_checkpoint_resume_no_duplication(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "cp.db")
    art = tmp_path / "04_script.json"
    art.write_text('{"ok": true}', encoding="utf-8")
    in_h = compute_payload_hash({"topic": "Time perception"})
    store.save_checkpoint(
        job_id="time_job",
        stage_id="04_script_agent",
        agent_name="Scriptwriter",
        status="PASSED",
        input_hash=in_h,
        output_artifact_path=str(art),
        provider="ollama",
        model="qwen2.5:3b",
    )
    assert store.can_reuse_checkpoint("time_job", "04_script_agent", in_h) is True


# 8. Dashboard exposes active multi-provider failover & Visual Uniqueness uses diverse compositions
def test_08_dashboard_provider_visibility_and_visual_uniqueness() -> None:
    client = site_mod.app.test_client()
    r = client.get("/api/providers")
    assert r.status_code == 200
    data = r.get_json()
    assert data["multi_provider_failover"] is True
    assert data["provider_order"] == ["gemini", "groq", "openai", "ollama"]
    assert "ollama_installed_models" in data

    # Verify visual uniqueness lifts composition diversity across a 19-shot episode while keeping recurring guide
    ep = {
        "topic": "Why Does Time Seem to Speed Up as You Get Older?",
        "pillar": "psychology",
        "scenes": [
            {"scene_number": i + 1, "narration": f"Scene {i + 1}: Why time seems to speed up as you get older through memory encoding and novelty."}
            for i in range(6)
        ],
    }
    shots = [
        {
            "shot_id": f"S{(i // 3) + 1:02d}_{(i % 3) + 1:02d}",
            "parent_scene_number": (i // 3) + 1,
            "start_seconds": i * 4.0,
            "duration_seconds": 4.0,
            "narration_segment": f"Beat {i + 1}: Why time seems to speed up as you get older in memory.",
        }
        for i in range(19)
    ]
    _, sgs = plan_episode_scene_graphs(ep, shots=shots)
    unique_comps = {sg.composition_type for sg in sgs}
    # Previously 5/19 (26%); now must use >= 9 distinct compositions while preserving recurring presenter
    assert len(unique_comps) >= 9
    assert all((sg.presenter or {}).get("visible") is True for sg in sgs)
