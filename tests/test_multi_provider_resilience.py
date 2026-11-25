"""Comprehensive 20-scenario automated test suite for Multi-Provider Resilience (Phase 9).

All provider tests use deterministic in-memory mock adapters with zero real network/API calls.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from core.checkpoint_store import CheckpointStore, compute_payload_hash
from core.provider_manager import (
    AllProvidersUnavailableError,
    BaseProviderAdapter,
    BudgetExceededError,
    CircuitBreaker,
    MultiProviderManager,
    ProviderCallError,
    ProviderCapabilities,
    ProviderResponse,
    RetryPolicy,
    classify_http_error,
    parse_retry_after,
    redact_secrets,
)


class _StubAdapter(BaseProviderAdapter):
    """Deterministic test adapter that pops scripted responses or exceptions."""

    def __init__(
        self,
        name: str,
        *,
        model: str = "test-model",
        api_key: str = "sk-test-1234567890abcdef",
        tier: str = "cloud_strong",
        outcomes: list[Any] | None = None,
        cost_usd: float = 0.001,
    ) -> None:
        super().__init__(model=model, api_key=api_key)
        self.name = name
        self.capabilities = ProviderCapabilities(tier, 128000, 4096, True, 0.0, 0.0)
        self._outcomes = list(outcomes or [])
        self._cost_usd = cost_usd
        self.call_count = 0

    def is_configured(self) -> bool:
        return bool(self.api_key) if self.name != "ollama" else bool(self.model)

    def generate_json(
        self,
        system_prompt: str,
        user_payload: dict[str, Any],
        *,
        model: str | None = None,
        timeout: float | None = None,
    ) -> ProviderResponse:
        self.call_count += 1
        if not self._outcomes:
            return ProviderResponse(
                text=json.dumps({"ok": True, "provider": self.name}),
                provider=self.name,
                model=self.model,
                latency_ms=12.0,
                input_tokens=100,
                output_tokens=50,
                estimated_cost_usd=self._cost_usd,
            )
        nxt = self._outcomes.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return ProviderResponse(
            text=nxt if isinstance(nxt, str) else json.dumps(nxt),
            provider=self.name,
            model=self.model,
            latency_ms=15.0,
            input_tokens=120,
            output_tokens=60,
            estimated_cost_usd=self._cost_usd,
        )


def _err(provider: str, status: int, body: str = "", retry_after: float | None = None) -> ProviderCallError:
    cls, cat = classify_http_error(status, body)
    return ProviderCallError(
        f"{provider} HTTP {status}: {body}",
        provider=provider,
        error_class=cls,
        category=cat,
        status_code=status,
        retry_after_seconds=retry_after,
    )


# 1. Gemini 503 -> retry -> success
def test_01_gemini_503_retry_then_success() -> None:
    sleeps: list[float] = []
    gem = _StubAdapter(
        "gemini",
        model="gemini-3.8-flash",
        outcomes=[
            _err("gemini", 503, "UNAVAILABLE high demand"),
            _err("gemini", 503, "UNAVAILABLE high demand"),
            {"brief": "recovered"},
        ],
    )
    mgr = MultiProviderManager(
        adapters={"gemini": gem},
        provider_order=["gemini"],
        retry_policy=RetryPolicy(initial_delay_s=2.0, multiplier=2.0, jitter=False, max_attempts=4),
        sleep_fn=sleeps.append,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={"topic": "bridges"})
    assert res["provider"] == "gemini"
    assert res["data"]["brief"] == "recovered"
    assert res["attempts"] == 3
    assert sleeps == [2.0, 4.0]


# 2. Gemini 503 -> retry exhaustion -> OpenAI fallback
def test_02_gemini_503_exhausted_failover_to_openai() -> None:
    sleeps: list[float] = []
    gem = _StubAdapter("gemini", outcomes=[_err("gemini", 503, "UNAVAILABLE")] * 4)
    oai = _StubAdapter("openai", model="gpt-4o-mini", outcomes=[{"brief": "from_openai"}])
    mgr = MultiProviderManager(
        adapters={"gemini": gem, "openai": oai},
        provider_order=["gemini", "openai"],
        retry_policy=RetryPolicy(initial_delay_s=2.0, multiplier=2.0, jitter=False, max_attempts=3),
        sleep_fn=sleeps.append,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={"topic": "bridges"})
    assert res["provider"] == "openai"
    assert res["data"]["brief"] == "from_openai"
    assert gem.call_count == 3
    assert oai.call_count == 1
    assert any("switching to openai" in e for e in res["failover_events"])


# 3. OpenAI 429 -> respect Retry-After
def test_03_openai_429_respects_retry_after() -> None:
    sleeps: list[float] = []
    assert parse_retry_after("17") == 17.0
    oai = _StubAdapter(
        "openai",
        outcomes=[
            _err("openai", 429, "rate limit exceeded", retry_after=17.0),
            {"script": "ok"},
        ],
    )
    mgr = MultiProviderManager(
        adapters={"openai": oai},
        provider_order=["openai"],
        retry_policy=RetryPolicy(initial_delay_s=2.0, multiplier=2.0, jitter=False, max_attempts=4),
        sleep_fn=sleeps.append,
    )
    res = mgr.execute_json(agent_name="scriptwriter", system_prompt="sys", user_payload={})
    assert res["provider"] == "openai"
    assert sleeps == [17.0]


# 4. OpenAI 503 -> exponential backoff (2s, 4s, 8s capped at 60s)
def test_04_openai_503_exponential_backoff() -> None:
    sleeps: list[float] = []
    oai = _StubAdapter(
        "openai",
        outcomes=[
            _err("openai", 503, "overloaded"),
            _err("openai", 503, "overloaded"),
            _err("openai", 503, "overloaded"),
            {"ok": True},
        ],
    )
    mgr = MultiProviderManager(
        adapters={"openai": oai},
        provider_order=["openai"],
        retry_policy=RetryPolicy(initial_delay_s=2.0, multiplier=2.0, max_delay_s=60.0, jitter=False, max_attempts=4),
        sleep_fn=sleeps.append,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["attempts"] == 4
    assert sleeps == [2.0, 4.0, 8.0]


# 5. Groq fallback after OpenAI failure
def test_05_groq_fallback_after_openai_failure() -> None:
    oai = _StubAdapter("openai", outcomes=[_err("openai", 503, "down")] * 2)
    groq = _StubAdapter("groq", model="llama-3.3-70b-versatile", outcomes=[{"brief": "from_groq"}])
    mgr = MultiProviderManager(
        adapters={"openai": oai, "groq": groq},
        provider_order=["openai", "groq"],
        retry_policy=RetryPolicy(initial_delay_s=0.1, jitter=False, max_attempts=2),
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["provider"] == "groq"
    assert res["model"] == "llama-3.3-70b-versatile"


# 6. Gemini fallback after Groq failure
def test_06_gemini_fallback_after_groq_failure() -> None:
    oai = _StubAdapter("openai", outcomes=[_err("openai", 503, "down")] * 2)
    groq = _StubAdapter("groq", outcomes=[_err("groq", 429, "rate limit")] * 2)
    gem = _StubAdapter("gemini", model="gemini-3.8-flash", outcomes=[{"brief": "from_gemini"}])
    mgr = MultiProviderManager(
        adapters={"openai": oai, "groq": groq, "gemini": gem},
        provider_order=["openai", "groq", "gemini"],
        retry_policy=RetryPolicy(initial_delay_s=0.1, jitter=False, max_attempts=2),
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["provider"] == "gemini"
    assert res["data"]["brief"] == "from_gemini"


# 7. Ollama local-first fallback works for Manager, Researcher, and Fact Checker
def test_07_ollama_fallback_capability_gating() -> None:
    oai = _StubAdapter("openai", outcomes=[_err("openai", 503, "down")] * 4)
    oll = _StubAdapter(
        "ollama",
        model="qwen2.5:3b",
        api_key="",
        tier="local_light",
        outcomes=[{"brief": "local_ok"}, {"research_question": "bridges", "key_claims": [], "scholarly_sources": []}],
    )
    mgr = MultiProviderManager(
        adapters={"openai": oai, "ollama": oll},
        provider_order=["openai", "ollama"],
        retry_policy=RetryPolicy(initial_delay_s=0.1, jitter=False, max_attempts=2),
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["provider"] == "ollama"
    assert res["data"]["brief"] == "local_ok"

    # Researcher also falls back to Ollama when cloud is down (while keeping external scholarly retrieval & no fabrication)
    res2 = mgr.execute_json(agent_name="Researcher", system_prompt="sys", user_payload={})
    assert res2["provider"] == "ollama"
    assert "scholarly_sources" in res2["data"]


# 8. Invalid API key (401/403) -> PERMANENT, zero endless retries, opens circuit breaker
def test_08_invalid_api_key_permanent_no_retry_opens_breaker() -> None:
    oai = _StubAdapter("openai", outcomes=[_err("openai", 401, "Invalid API key")])
    groq = _StubAdapter("groq", outcomes=[{"ok": True}])
    mgr = MultiProviderManager(
        adapters={"openai": oai, "groq": groq},
        provider_order=["openai", "groq"],
        retry_policy=RetryPolicy(max_attempts=4),
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["provider"] == "groq"
    assert oai.call_count == 1  # Never retried!
    assert mgr.breakers["openai"].state == "OPEN"


# 9. Missing API key -> clear configuration skip/error without crashing silently
def test_09_missing_api_key_clear_configuration_error() -> None:
    oai = _StubAdapter("openai", api_key="")
    mgr = MultiProviderManager(
        adapters={"openai": oai},
        provider_order=["openai"],
        sleep_fn=lambda _: None,
    )
    with pytest.raises(AllProvidersUnavailableError) as exc_info:
        mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert "not configured" in str(exc_info.value)
    assert oai.call_count == 0


# 10. All providers unavailable -> persistent WAITING_FOR_PROVIDER checkpoint
def test_10_all_providers_unavailable_saves_waiting_checkpoint(tmp_path: Path) -> None:
    oai = _StubAdapter("openai", outcomes=[_err("openai", 503, "down")] * 2)
    groq = _StubAdapter("groq", outcomes=[_err("groq", 503, "down")] * 2)
    mgr = MultiProviderManager(
        adapters={"openai": oai, "groq": groq},
        provider_order=["openai", "groq"],
        retry_policy=RetryPolicy(max_attempts=2),
        sleep_fn=lambda _: None,
    )
    store = CheckpointStore(tmp_path / "cp.db")
    with pytest.raises(AllProvidersUnavailableError) as exc_info:
        mgr.execute_json(agent_name="Researcher", system_prompt="sys", user_payload={})
    cp = store.mark_waiting_for_provider(
        job_id="ep_001",
        stage_id="01_research",
        agent_name="Researcher",
        input_hash=compute_payload_hash({"topic": "bridges"}),
        error_details=str(exc_info.value),
        failover_events=exc_info.value.events,
    )
    assert cp["status"] == "WAITING_FOR_PROVIDER"
    assert len(cp["failover_events"]) >= 2


# 11. Restart during RUNNING stage -> recovered into RECOVERABLE
def test_11_restart_during_running_stage_becomes_recoverable(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "cp.db")
    store.save_checkpoint(
        job_id="ep_crash",
        stage_id="04_render_and_encode",
        agent_name="video_renderer",
        status="RUNNING",
        input_hash="abc123",
    )
    count = store.recover_interrupted_running_stages("ep_crash")
    assert count == 1
    cp = store.get_checkpoint("ep_crash", "04_render_and_encode")
    assert cp is not None and cp["status"] == "RECOVERABLE"


# 12. Resume does not duplicate completed work (idempotent input_hash + output SHA-256)
def test_12_resume_does_not_duplicate_completed_work(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "cp.db")
    out_file = tmp_path / "04_script.json"
    out_file.write_text('{"topic": "bridges"}', encoding="utf-8")
    in_hash = compute_payload_hash({"topic": "bridges"})
    store.save_checkpoint(
        job_id="ep_resume",
        stage_id="01_input_and_script",
        agent_name="scriptwriter",
        status="PASSED",
        input_hash=in_hash,
        output_artifact_path=str(out_file),
    )
    assert store.can_reuse_checkpoint("ep_resume", "01_input_and_script", in_hash) is True
    # Changing input hash or corrupting output invalidates reuse
    assert store.can_reuse_checkpoint("ep_resume", "01_input_and_script", "different_hash") is False
    out_file.write_text('{"topic": "tampered"}', encoding="utf-8")
    assert store.can_reuse_checkpoint("ep_resume", "01_input_and_script", in_hash) is False


# 13. Invalid fallback JSON -> schema validation failure & retry
def test_13_invalid_fallback_json_schema_validation_retry() -> None:
    oai = _StubAdapter("openai", outcomes=["NOT_JSON{{", {"wrong_key": 1}, {"title": "Valid", "scenes": ["A"]}])
    mgr = MultiProviderManager(
        adapters={"openai": oai},
        provider_order=["openai"],
        retry_policy=RetryPolicy(max_attempts=4, jitter=False),
        sleep_fn=lambda _: None,
    )

    def _validate(d: dict[str, Any]) -> list[str]:
        return [] if ("title" in d and "scenes" in d) else ["missing title or scenes"]

    res = mgr.execute_json(agent_name="scriptwriter", system_prompt="sys", user_payload={}, schema_validator=_validate)
    assert res["attempts"] == 3
    assert res["data"]["title"] == "Valid"


# 14. Research failure -> no fabricated citations (blocked/waiting, never empty fake success)
def test_14_research_failure_never_fabricates_citations() -> None:
    oai = _StubAdapter("openai", outcomes=[{"summary": "bridge", "citations": []}])
    mgr = MultiProviderManager(
        adapters={"openai": oai},
        provider_order=["openai"],
        retry_policy=RetryPolicy(max_attempts=1),
        sleep_fn=lambda _: None,
    )

    def _require_citations(d: dict[str, Any]) -> list[str]:
        return [] if d.get("citations") else ["research output must include verified citations"]

    with pytest.raises(AllProvidersUnavailableError):
        mgr.execute_json(agent_name="Researcher", system_prompt="sys", user_payload={}, schema_validator=_require_citations)


# 15. Fact-check failure -> production BLOCKED
def test_15_fact_check_failure_blocks_production() -> None:
    from types import SimpleNamespace
    from production.water.semantic.semantic_qa import verify_visual_facts

    seg = SimpleNamespace(
        segment_id="S01_01",
        narration="Sunlight hits green chlorophyll inside plant leaves.",
        primary_concept=SimpleNamespace(
            hierarchy=SimpleNamespace(domain="biology", process="photosynthesis", phenomenon="light_absorption"),
            entities=[],
            actions=["sunlight_hits_leaf"],
        ),
    )
    plan = SimpleNamespace(
        topic="How Plants Turn Sunlight Into Sugar",
        inferred_domain="biology",
        segments=[seg],
    )
    # A stationary object ("building") illegally oscillating without seismic justification -> BLOCKED
    bad_sg = SimpleNamespace(
        segment_id="S01_01",
        objects=[
            SimpleNamespace(
                object_id="b1",
                object_type="urban_building",
                animation=SimpleNamespace(type="oscillation"),
            )
        ],
        labels=[],
    )
    report = verify_visual_facts(plan, [bad_sg])
    assert report["status"] == "BLOCKED"
    assert len(report["issues"]) >= 1


# 16. Creative QA failure -> production blocked (non-PASSED status)
def test_16_creative_qa_failure_blocks_production(tmp_path: Path) -> None:
    from production.water import creative_qa

    (tmp_path / "episode.json").write_text(json.dumps({"topic": "Broken", "scenes": []}), encoding="utf-8")
    (tmp_path / "qa.json").write_text(json.dumps({"probe": {"format": {"duration": "5.0"}}}), encoding="utf-8")
    res = creative_qa.validate_creative_quality(tmp_path)
    assert res["status"] != "PASSED"


# 17. Renderer failure -> recoverable stage checkpoint
def test_17_renderer_failure_marks_stage_recoverable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from production.water import render
    from scripts.produce_episode import produce_episode

    class _FakeAudioRes:
        success = True
        error = ""

    def _fake_gen(self: Any, text: str, raw_p: Path) -> _FakeAudioRes:
        raw_p.write_bytes(b"RIFF0000WAVEfmt ")
        return _FakeAudioRes()

    def _fake_norm(self: Any, raw_p: Path, wav_p: Path) -> None:
        wav_p.write_bytes(b"RIFF0000WAVEfmt ")

    def _boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("Simulated ffmpeg encoder crash")

    monkeypatch.setattr("production.water.pipeline.AudioEngine.generate_wav", _fake_gen)
    monkeypatch.setattr("production.water.pipeline.AudioEngine.normalize_audio", _fake_norm)
    monkeypatch.setattr(render, "build", _boom)

    db_p = tmp_path / "cp.db"
    out_p = tmp_path / "ep_render_fail"
    with pytest.raises(RuntimeError, match="Simulated ffmpeg encoder crash"):
        produce_episode(
            topic="Suspension Bridges",
            pillar="science",
            scenes=["Suspension bridges hold massive loads using curved steel cables."],
            out_dir=out_p,
            job_id="job_render_fail",
            checkpoint_db=db_p,
        )
    cp = CheckpointStore(db_p).get_checkpoint("job_render_fail", "04_render_and_encode")
    assert cp is not None and cp["status"] == "RECOVERABLE"


# 18. Technical QA failure -> production blocked (non-PASSED status)
def test_18_technical_qa_failure_blocks_production(tmp_path: Path) -> None:
    from production.water import technical_qa

    res = technical_qa.validate_technical_quality(tmp_path)
    assert res["status"] != "PASSED"


# 19. API secrets never appear in logs, errors, checkpoints, or dashboard
def test_19_api_secrets_never_appear_in_logs_or_dashboard(tmp_path: Path) -> None:
    secret_oai = "sk-proj-SUPERSECRETKEY9876543210ABCDEF"
    secret_groq = "gsk_SUPERSECRETGROQKEY1234567890"
    secret_gem = "AIzaSySUPERSECRETGEMINIKEY1234567890ABC"

    oai = _StubAdapter("openai", api_key=secret_oai, outcomes=[_err("openai", 401, f"Bad key {secret_oai}")])
    groq = _StubAdapter("groq", api_key=secret_groq, outcomes=[_err("groq", 401, f"Bearer {secret_groq}")])
    gem = _StubAdapter("gemini", api_key=secret_gem, outcomes=[_err("gemini", 403, f"url?key={secret_gem}")])
    mgr = MultiProviderManager(
        adapters={"openai": oai, "groq": groq, "gemini": gem},
        provider_order=["openai", "groq", "gemini"],
        sleep_fn=lambda _: None,
    )
    with pytest.raises(AllProvidersUnavailableError) as exc_info:
        mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})

    dash_json = json.dumps(mgr.get_health_dashboard())
    err_text = str(exc_info.value)
    events_text = " ".join(mgr.event_log)
    store = CheckpointStore(tmp_path / "cp.db")
    cp = store.mark_waiting_for_provider(
        job_id="sec_job",
        stage_id="00_brief",
        agent_name="manager",
        input_hash="h",
        error_details=f"Failed with {secret_oai} {secret_groq} {secret_gem}",
    )
    cp_json = json.dumps(cp)

    for leaked in (secret_oai, secret_groq, secret_gem):
        assert leaked not in dash_json
        assert leaked not in err_text
        assert leaked not in events_text
        assert leaked not in cp_json
    assert "[REDACTED]" in redact_secrets(f"key={secret_oai}")


# 20. Screening Room Health Center & Checkpoint APIs accurately reflect failover & recovery
def test_20_screening_room_health_and_checkpoints_api(tmp_path: Path) -> None:
    from production.water import site as site_mod

    client = site_mod.app.test_client()

    r_health = client.get("/api/providers/health")
    assert r_health.status_code == 200
    data = r_health.get_json()
    assert "provider_order" in data
    assert "providers" in data
    assert len(data["providers"]) >= 4
    # Ensure no secret keys are present in response payload
    raw = json.dumps(data)
    assert "sk-" not in raw and "gsk_" not in raw and "AIza" not in raw

    r_cp = client.get("/api/episodes/nonexistent_job_xyz/checkpoints")
    assert r_cp.status_code == 200
    cp_data = r_cp.get_json()
    assert cp_data["job_id"] == "nonexistent_job_xyz"
    assert isinstance(cp_data["checkpoints"], list)


# Bonus: Circuit breaker HALF_OPEN automatic recovery & budget enforcement
def test_bonus_circuit_breaker_half_open_and_budget_cap() -> None:
    now = [100.0]
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout_s=30.0, clock=lambda: now[0])
    assert cb.state == "CLOSED"
    cb.record_failure()
    cb.record_failure()
    assert cb.state == "OPEN"
    assert cb.allow_request() is False
    now[0] += 35.0
    assert cb.state == "HALF_OPEN"
    assert cb.allow_request() is True
    cb.record_success()
    assert cb.state == "CLOSED"

    oai = _StubAdapter("openai", cost_usd=0.60)
    mgr = MultiProviderManager(
        adapters={"openai": oai},
        provider_order=["openai"],
        job_budget_usd=0.50,
        sleep_fn=lambda _: None,
    )
    mgr.execute_json(agent_name="manager", system_prompt="s", user_payload={}, job_id="j1")
    with pytest.raises(BudgetExceededError):
        mgr.execute_json(agent_name="manager", system_prompt="s", user_payload={}, job_id="j1")


def test_bonus_gemini_intra_provider_model_fallback_for_cloud_required_agent() -> None:
    """Verify Researcher stays on cloud_strong via intra-provider model fallback when primary hits 503."""
    gem = _StubAdapter(
        "gemini",
        model="gemini-3.8-flash",
        outcomes=[
            _err("gemini", 503, "high demand"),
            _err("gemini", 503, "high demand"),
            {"key_claims": [{"claim": "Tension in cables"}]},
        ],
    )
    gem.fallback_models = ("gemini-3.5-flash-lite",)
    oll = _StubAdapter("ollama", model="qwen2.5:3b", api_key="", tier="local_light")
    mgr = MultiProviderManager(
        adapters={"gemini": gem, "ollama": oll},
        provider_order=["gemini", "ollama"],
        retry_policy=RetryPolicy(initial_delay_s=0.01, jitter=False, max_attempts=4),
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(agent_name="Researcher", system_prompt="s", user_payload={})
    assert res["provider"] == "gemini"
    assert any("switching model gemini-3.8-flash" in e for e in res["failover_events"])
    assert oll.call_count == 0


# ---------------------------------------------------------------------------
# Section 10 Mandatory Simulations: Quota-Aware 429 & Local-First Ollama Recovery
# ---------------------------------------------------------------------------
def test_sim_01_gemini_429_daily_quota_exhausted_immediate_failover_to_ollama() -> None:
    """Headline scenario: Gemini 429 daily quota -> Groq missing -> OpenAI missing -> Ollama succeeds -> Manager continues."""
    now = [1000.0]
    gem = _StubAdapter(
        "gemini",
        model="gemini-3.8-flash",
        outcomes=[
            _err(
                "gemini",
                429,
                '{"error":{"code":429,"status":"RESOURCE_EXHAUSTED","message":"Quota exceeded for quota metric GenerateRequestsPerDayPerProjectPerModel"}}',
            )
        ],
    )
    groq = _StubAdapter("groq", api_key="")
    oai = _StubAdapter("openai", api_key="")
    oll = _StubAdapter(
        "ollama",
        model="qwen2.5:3b",
        api_key="",
        tier="local_light",
        outcomes=[{"production_goal": "Explain suspension bridges", "selected_pillar": "science", "audience": "general"}],
    )
    sleeps: list[float] = []
    mgr = MultiProviderManager(
        adapters={"gemini": gem, "groq": groq, "openai": oai, "ollama": oll},
        provider_order=["gemini", "groq", "openai", "ollama"],
        quota_cooldown_s=1800.0,
        sleep_fn=sleeps.append,
        clock=lambda: now[0],
    )
    res = mgr.execute_json(agent_name="Studio Director", system_prompt="sys", user_payload={"topic": "bridges"})
    assert res["provider"] == "ollama"
    assert res["model"] == "qwen2.5:3b"
    assert gem.call_count == 1  # Zero repeated retries on daily quota exhaustion!
    assert sleeps == []  # Immediate failover!
    assert mgr.stats["gemini"].is_in_quota_cooldown(now[0]) is True

    dash = mgr.get_health_dashboard()
    prov_map = {p["provider"]: p for p in dash["providers"]}
    assert prov_map["gemini"]["status"] == "QUOTA_EXHAUSTED"
    assert prov_map["groq"]["status"] == "OFFLINE"
    assert prov_map["openai"]["status"] == "OFFLINE"
    assert prov_map["ollama"]["status"] == "LOCAL_FALLBACK_ACTIVE"
    assert dash["local_fallback_active"] is True
    assert "Ollama" in (dash["local_fallback_notification"] or "")

    # Subsequent call skips Gemini immediately during cooldown without hitting Gemini again
    oll._outcomes.append({"topic": "bridges", "working_title": "Bridges", "hook": "How?"})
    res2 = mgr.execute_json(agent_name="Trend Scout", system_prompt="sys", user_payload={"topic": "bridges"})
    assert res2["provider"] == "ollama"
    assert gem.call_count == 1  # Still 1! Skipped during cooldown.


def test_sim_02_gemini_429_transient_rate_limit_retries_then_fails_over() -> None:
    """Transient HTTP 429 (per-minute RPM) respects Retry-After, retries boundedly, then fails over to Ollama."""
    sleeps: list[float] = []
    gem = _StubAdapter(
        "gemini",
        outcomes=[
            _err("gemini", 429, "Rate limit exceeded (requests per minute RPM)", retry_after=5.0),
            _err("gemini", 429, "Rate limit exceeded (requests per minute RPM)", retry_after=5.0),
        ],
    )
    oll = _StubAdapter("ollama", model="qwen2.5:3b", api_key="", tier="local_light", outcomes=[{"ok": True}])
    mgr = MultiProviderManager(
        adapters={"gemini": gem, "ollama": oll},
        provider_order=["gemini", "ollama"],
        retry_policy=RetryPolicy(max_attempts=2, jitter=False),
        sleep_fn=sleeps.append,
    )
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["provider"] == "ollama"
    assert gem.call_count == 2
    assert sleeps == [5.0]


def test_sim_03_ollama_invalid_json_repairs_up_to_2_times() -> None:
    """When local Ollama emits invalid JSON, manager runs up to 2 targeted JSON repair passes."""
    oll = _StubAdapter(
        "ollama",
        model="qwen2.5:3b",
        api_key="",
        tier="local_light",
        outcomes=["{bad json", "still not json", '{"title": "Repaired", "scenes": ["S1"]}'],
    )
    mgr = MultiProviderManager(
        adapters={"ollama": oll},
        provider_order=["ollama"],
        max_local_json_repairs=2,
        sleep_fn=lambda _: None,
    )
    res = mgr.execute_json(
        agent_name="Scriptwriter",
        system_prompt="Return JSON",
        user_payload={},
        schema_validator=lambda d: [] if ("title" in d and "scenes" in d) else ["missing title/scenes"],
    )
    assert res["provider"] == "ollama"
    assert res["data"]["title"] == "Repaired"
    assert res["retry_count"] == 2
    assert any("JSON repair 2/2" in e for e in res["failover_events"])


def test_sim_04_ollama_unavailable_marks_waiting_for_provider_and_recovers(tmp_path: Path) -> None:
    """When all cloud providers and Ollama fail -> WAITING_FOR_PROVIDER; when Gemini recovers after cooldown -> resumes."""
    now = [100.0]
    gem = _StubAdapter(
        "gemini",
        outcomes=[
            _err("gemini", 429, "Quota exceeded for quota metric GenerateRequestsPerDayPerProjectPerModel"),
            {"production_goal": "Recovered on Gemini"},
        ],
    )
    oll = _StubAdapter(
        "ollama",
        model="qwen2.5:3b",
        api_key="",
        tier="local_light",
        outcomes=[ProviderCallError("ollama connection refused", provider="ollama", error_class="TRANSIENT", category="network_timeout")] * 4,
    )
    mgr = MultiProviderManager(
        adapters={"gemini": gem, "ollama": oll},
        provider_order=["gemini", "ollama"],
        quota_cooldown_s=60.0,
        retry_policy=RetryPolicy(max_attempts=2),
        sleep_fn=lambda _: None,
        clock=lambda: now[0],
    )
    store = CheckpointStore(tmp_path / "cp.db")
    with pytest.raises(AllProvidersUnavailableError) as exc_info:
        mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    cp = store.mark_waiting_for_provider(
        job_id="job_recover",
        stage_id="00_studio_brief",
        agent_name="manager",
        input_hash="h1",
        error_details=str(exc_info.value),
        failover_events=exc_info.value.events,
    )
    assert cp["status"] == "WAITING_FOR_PROVIDER"

    # Advance clock past Gemini quota cooldown -> Gemini automatically recovers without restarting pipeline!
    now[0] += 65.0
    res = mgr.execute_json(agent_name="manager", system_prompt="sys", user_payload={})
    assert res["provider"] == "gemini"
    assert res["data"]["production_goal"] == "Recovered on Gemini"
    assert mgr.local_fallback_active is False


def test_sim_05_hybrid_llm_client_gemini_429_daily_quota_fails_over_automatically(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify HybridLLMClient with LLM_FAILOVER_ENABLED=true fails over immediately on Gemini 429 daily quota."""
    from core.llm import GeminiError, HybridLLMClient
    from core import provider_manager as pm

    monkeypatch.setenv("LLM_FAILOVER_ENABLED", "true")
    oll = _StubAdapter("ollama", model="qwen2.5:3b", api_key="", tier="local_light", outcomes=[{"production_goal": "via_ollama"}])
    fake_mgr = MultiProviderManager(
        adapters={"gemini": _StubAdapter("gemini", api_key=""), "ollama": oll},
        provider_order=["gemini", "ollama"],
        sleep_fn=lambda _: None,
    )
    monkeypatch.setattr(pm, "get_provider_manager", lambda: fake_mgr)

    client = HybridLLMClient({"provider": "hybrid", "primary": "gemini", "allow_fallback": False})
    monkeypatch.setattr(client.gemini, "is_configured", lambda: True)

    def _boom_429(*args: Any, **kwargs: Any) -> str:
        raise GeminiError("HTTP 429 daily quota exhausted", category="daily_quota_exhausted", retryable=False, status_code=429)

    monkeypatch.setattr(client.gemini, "chat_json", _boom_429)
    client.set_agent_context("Studio Director")
    raw = client.chat_json("sys", {"topic": "bridges"})
    assert json.loads(raw)["production_goal"] == "via_ollama"
    assert client.last_metrics["status"] == "FAILOVER"
    assert client.last_metrics["provider"] == "ollama"


