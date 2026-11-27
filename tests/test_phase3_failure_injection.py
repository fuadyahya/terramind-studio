"""Phase 3 M2 Failure Injection, Recovery & Fail-Closed Publication Security Tests.

Tests 27 realistic fault-injection & security scenarios plus positive controls:
  - 10 Provider failures (Gemini 429 daily quota, Gemini 503, OpenAI unavailable,
    network TimeoutError, ConnectionResetError, invalid JSON, empty response,
    malformed agent contract, Ollama offline, Ollama 404 model not found, plus
    HybridLLMClient cooldown short-circuiting & strict allow_fallback=False check)
  - 10 Production failures (crash during research, script, takes, render; disk
    write / ENOSPC & low-disk guard; missing asset/take; corrupted intermediate
    file detection & resume; FFmpeg failure preserving prior artifact; DB
    connection failure with disk-authoritative API resilience; restart recovery;
    verified-artifact overwrite refusal)
  - 7 Approval & Publication Security attacks (missing approval, expired/mismatched
    approval, corrupted MP4, tampered film.mp4 bytes after approval, automated
    reviewer identities, incomplete QA reports, missing approvals.json despite DB row)
    + positive control proving valid human-approved artifact remains publishable.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core import llm as llm_mod
from core.agent_contract import validate_agent_output
from core.approval_integrity import ApprovalValidationError, validate_publication_eligibility
from core.checkpoint_store import CheckpointStore, compute_file_hash, compute_payload_hash
from core.production_orchestrator import ProductionOrchestrator
from core.production_state import JobExecutionLock
from core.provider_manager import (
    AllProvidersUnavailableError,
    BaseProviderAdapter,
    GeminiAdapter,
    MultiProviderManager,
    OllamaAdapter,
    ProviderCallError,
    ProviderResponse,
    RetryPolicy,
    get_provider_manager,
    reset_provider_manager,
)
from database import DatabaseManager
from production.water import render as water_render
from production.water import site
from production.water.pipeline import ProductionError, ScreeningRoomPipeline


def _create_valid_mp4(dest: Path) -> str:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x162436:s=720x1280:r=24:d=1.0",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
            str(dest),
        ],
        check=True,
        timeout=30,
    )
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _http_err(code: int, body: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://example.test/api",
        code=code,
        msg="ERR",
        hdrs=None,
        fp=io.BytesIO(body.encode("utf-8")),
    )


# ===========================================================================
# 1. PROVIDER FAILURE INJECTION (10 SCENARIOS)
# ===========================================================================

def test_m2_provider_gemini_429_daily_quota_immediate_failover_and_cooldown():
    calls = {"gem": 0, "groq": 0}

    class _QuotaGemini(BaseProviderAdapter):
        name = "gemini"
        def __init__(self):
            super().__init__(model="gemini-3.8-flash", api_key="k")
            self.fallback_models = ("gemini-3.5-flash-lite",)
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            calls["gem"] += 1
            raise ProviderCallError(
                "gemini HTTP 429: daily limit exceeded GenerateRequestsPerDay",
                provider="gemini", error_class="QUOTA_EXHAUSTED", category="daily_quota_exhausted", status_code=429,
            )

    class _OkGroq(BaseProviderAdapter):
        name = "groq"
        def __init__(self):
            super().__init__(model="llama-3.3-70b", api_key="k2")
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            calls["groq"] += 1
            return ProviderResponse(text='{"ok": true}', provider="groq", model="llama-3.3-70b", latency_ms=10.0)

    sleeps: list[float] = []
    pm = MultiProviderManager(
        adapters={"gemini": _QuotaGemini(), "groq": _OkGroq()},
        provider_order=["gemini", "groq"],
        sleep_fn=sleeps.append,
    )
    res1 = pm.execute_json(agent_name="researcher", system_prompt="s", user_payload={"t": 1})
    assert res1["provider"] == "groq"
    assert calls["gem"] == 1  # zero wasted retries on daily quota exhaustion!
    assert sleeps == []
    assert pm.stats["gemini"].is_in_quota_cooldown(pm._clock()) is True

    # Second call skips Gemini completely due to active cooldown
    res2 = pm.execute_json(agent_name="scriptwriter", system_prompt="s", user_payload={"t": 2})
    assert res2["provider"] == "groq"
    assert calls["gem"] == 1


def test_m2_provider_gemini_503_openai_unavailable_timeout_and_connection_reset():
    gem = GeminiAdapter(model="gemini-3.8-flash", fallback_models=("gemini-3.5-flash-lite",), api_key="gem_k")
    with patch("urllib.request.urlopen", side_effect=_http_err(503, "high demand")):
        with pytest.raises(ProviderCallError) as e503:
            gem.generate_json("s", {"x": 1})
    assert e503.value.error_class == "TRANSIENT" and e503.value.status_code == 503

    with patch("urllib.request.urlopen", side_effect=TimeoutError("read timed out")):
        with pytest.raises(ProviderCallError) as eto:
            gem.generate_json("s", {"x": 1})
    assert eto.value.error_class == "TRANSIENT" and eto.value.category == "network_timeout"

    with patch("urllib.request.urlopen", side_effect=ConnectionResetError("peer reset")):
        with pytest.raises(ProviderCallError) as ecr:
            gem.generate_json("s", {"x": 1})
    assert ecr.value.error_class == "TRANSIENT" and ecr.value.category == "network_timeout"

    # Full manager bounded retry across Gemini 503 -> OpenAI unconfigured/offline -> Groq success
    class _Failing503(BaseProviderAdapter):
        name = "gemini"
        def __init__(self):
            super().__init__(model="gemini-3.8-flash", api_key="k1")
            self.n = 0
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            self.n += 1
            raise ProviderCallError("503", provider="gemini", error_class="TRANSIENT", category="http_503", status_code=503)

    class _DownOpenAI(BaseProviderAdapter):
        name = "openai"
        def __init__(self):
            super().__init__(model="gpt-4o-mini", api_key="k2")
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            raise ProviderCallError("connection reset", provider="openai", error_class="TRANSIENT", category="network_timeout")

    class _OkOllama(BaseProviderAdapter):
        name = "ollama"
        def __init__(self):
            super().__init__(model="qwen2.5:3b")
        def is_configured(self): return True
        def list_installed_models(self): return ["qwen2.5:3b"]
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            return ProviderResponse(text='{"status": "recovered"}', provider="ollama", model="qwen2.5:3b", latency_ms=5.0)

    sleeps: list[float] = []
    pm = MultiProviderManager(
        adapters={"gemini": _Failing503(), "openai": _DownOpenAI(), "ollama": _OkOllama()},
        provider_order=["gemini", "openai", "ollama"],
        retry_policy=RetryPolicy(initial_delay_s=0.05, multiplier=2.0, jitter=False, max_attempts=2),
        sleep_fn=sleeps.append,
    )
    out = pm.execute_json(agent_name="scriptwriter", system_prompt="s", user_payload={"x": 1})
    assert out["provider"] == "ollama"
    assert len(sleeps) == 2  # exactly 1 bounded retry per transient cloud provider, never infinite


def test_m2_provider_invalid_json_empty_response_malformed_contract_ollama_offline_and_404():
    # Invalid JSON then repaired by Ollama on repair attempt
    class _RepairableOllama(BaseProviderAdapter):
        name = "ollama"
        def __init__(self):
            super().__init__(model="qwen2.5:3b")
            self.attempts = 0
        def is_configured(self): return True
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            self.attempts += 1
            if self.attempts == 1:
                return ProviderResponse(text="{NOT VALID JSON", provider="ollama", model="qwen2.5:3b", latency_ms=5.0)
            return ProviderResponse(text='{"verdict": "PASS_WITH_SOURCES"}', provider="ollama", model="qwen2.5:3b", latency_ms=5.0)

    pm_rep = MultiProviderManager(
        adapters={"ollama": _RepairableOllama()},
        provider_order=["ollama"],
        max_local_json_repairs=2,
    )
    rep_out = pm_rep.execute_json(agent_name="fact checker", system_prompt="s", user_payload={"x": 1})
    assert rep_out["data"]["verdict"] == "PASS_WITH_SOURCES"
    assert rep_out["retry_count"] == 1

    # Ollama adapter raises empty_response when message.content == ""
    ol = OllamaAdapter(model="qwen2.5:3b")
    with patch("urllib.request.urlopen") as m_open:
        m_resp = MagicMock()
        m_resp.__enter__.return_value.read.return_value = b'{"message": {"content": ""}}'
        m_open.return_value = m_resp
        with pytest.raises(ProviderCallError) as e_empty:
            ol.generate_json("s", {"x": 1})
    assert e_empty.value.category == "empty_response"

    # Ollama adapter raises PERMANENT HTTP 404 when model missing -> 0 retries!
    with patch.object(ol, "list_installed_models", return_value=[]):
        with patch("urllib.request.urlopen", side_effect=_http_err(404, '{"error": "model \'missing:99b\' not found"}')):
            pm_404 = MultiProviderManager(
                adapters={"ollama": ol},
                provider_order=["ollama"],
                retry_policy=RetryPolicy(max_attempts=3),
            )
            with pytest.raises(AllProvidersUnavailableError) as e_404:
                pm_404.execute_json(agent_name="scriptwriter", system_prompt="s", user_payload={"x": 1})
    assert e_404.value.stage_status == "WAITING_FOR_PROVIDER"
    assert pm_404.stats["ollama"].requests == 1  # zero wasted retries on 404 PERMANENT
    assert pm_404.stats["ollama"].last_error_class == "PERMANENT"

    # All providers offline -> AllProvidersUnavailableError & zero fabricated evidence
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("connection refused")):
        pm_down = MultiProviderManager(
            adapters={"ollama": OllamaAdapter(model="qwen2.5:3b")},
            provider_order=["ollama"],
            retry_policy=RetryPolicy(initial_delay_s=0.0, jitter=False, max_attempts=1),
        )
        with pytest.raises(AllProvidersUnavailableError):
            pm_down.execute_json(agent_name="researcher", system_prompt="s", user_payload={"topic": "Tidal locking"})

    # Malformed agent contract rejected
    ok_contract, _ = validate_agent_output("CreativeDirector", {"scenes": "not_a_list"})
    assert ok_contract is False


def test_m2_hybrid_llm_respects_cooldown_failover_and_allow_fallback_false(monkeypatch):
    reset_provider_manager()
    try:
        mgr = get_provider_manager()
        mgr.stats["gemini"].quota_exhausted_until = mgr._clock() + 600.0
        mgr.adapters["ollama"].generate_json = lambda *a, **kw: ProviderResponse(
            text='{"recovered": true}', provider="ollama", model="qwen2.5:3b", latency_ms=5.0,
        )
        mgr.adapters["groq"].api_key = ""
        mgr.adapters["openai"].api_key = ""

        client = llm_mod.HybridLLMClient(
            {"provider": "hybrid", "primary": "gemini", "allow_fallback": False, "gemini": {"model": "gemini-3.8-flash"}},
            multi_provider_failover=True,
        )
        monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-test")
        client.gemini.api_key = "fake-key-for-test"
        # Because Gemini is in quota cooldown AND multi_provider_failover=True, no HTTP call to Gemini is even attempted
        with patch.object(client.gemini, "chat_json", side_effect=AssertionError("Should skip cooled-down Gemini!")):
            out = client.chat_json("sys", {"topic": "Ice"})
        assert json.loads(out)["recovered"] is True
        assert client.last_metrics["status"] == "FAILOVER"

        # With allow_fallback=False and multi_provider_failover=False, must fail loudly (never silently switch!)
        strict_client = llm_mod.HybridLLMClient(
            {"provider": "hybrid", "primary": "gemini", "allow_fallback": False, "gemini": {"model": "gemini-3.8-flash"}},
            multi_provider_failover=False,
        )
        strict_client.gemini.api_key = "fake-key-for-test"
        with patch.object(strict_client.gemini, "chat_json", side_effect=llm_mod.GeminiError("429 quota", category="daily_quota_exhausted", retryable=False, status_code=429)):
            with pytest.raises(llm_mod.GeminiError):
                strict_client.chat_json("sys", {"topic": "Ice"})
    finally:
        reset_provider_manager()


# ===========================================================================
# 2. PRODUCTION FAILURE INJECTION (10 SCENARIOS)
# ===========================================================================

def _prepare_6_takes(dest_dir: Path, seconds_each: float = 12.5) -> Path:
    """Create 6 real 48kHz mono WAV takes (~75s total) matching 6-scene demo storyboards."""
    import wave, struct
    dest_dir.mkdir(parents=True, exist_ok=True)
    n_samples = int(48000 * seconds_each)
    pcm = struct.pack(f"<{n_samples}h", *([0] * n_samples))
    for i in range(1, 7):
        with wave.open(str(dest_dir / f"take{i}.wav"), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(48000)
            wf.writeframes(pcm)
    return dest_dir


def test_m2_production_crash_and_resume_across_stages_without_duplicate_work(tmp_path: Path):
    settings = json.loads((Path(__file__).resolve().parents[1] / "config" / "settings.json").read_text(encoding="utf-8"))
    takes_src = _prepare_6_takes(tmp_path / "takes_6")
    jobs_root = tmp_path / "jobs"

    for crash_stage in ("research", "script", "takes", "render"):
        job_id = f"job_crash_{crash_stage}"
        pipe1 = ScreeningRoomPipeline(
            root=Path(__file__).resolve().parents[1],
            settings=settings,
            demo=True,
            voice_backend="file",
            takes_dir=takes_src,
            jobs_root=jobs_root,
        )

        orig_stage_state = pipe1._stage_state

        def _crash_at(key, state, detail="", _target=crash_stage, _orig=orig_stage_state):
            _orig(key, state, detail)
            if key == _target and state == "RUNNING":
                raise RuntimeError(f"Simulated SIGKILL crash during {key}")

        with patch.object(pipe1, "_stage_state", side_effect=_crash_at):
            with pytest.raises(ProductionError):
                pipe1.run("Why Does Ice Float on Water?", pillar="science", job_id=job_id)

        st_after_crash = json.loads((jobs_root / job_id / "status.json").read_text(encoding="utf-8"))
        assert st_after_crash["status"] == "FAILED"
        assert not (jobs_root / job_id / "film.mp4").exists()

        # Simulate stale leftover dead-PID job.lock + interrupted stage
        (jobs_root / job_id / "job.lock").write_text(json.dumps({"pid": 999999, "job_id": job_id}), encoding="utf-8")

        # Record hashes of completed upstream artifacts so we prove resume reuses rather than redoes them
        prior_hashes = {}
        for fname in ("00_studio_brief.json", "01_idea.json", "02_research.json"):
            fp = jobs_root / job_id / fname
            if fp.is_file():
                prior_hashes[fname] = (fp.stat().st_mtime_ns, compute_file_hash(fp))

        # Resume only up to episode stage cleanly (or render when crash_stage=='render', patch build for speed)
        pipe2 = ScreeningRoomPipeline(
            root=Path(__file__).resolve().parents[1],
            settings=settings,
            demo=True,
            voice_backend="file",
            takes_dir=takes_src,
            jobs_root=jobs_root,
        )

        # Speed up FFmpeg in this multi-crash loop while proving resume preserves upstream work and runs render/QA contracts
        def _fake_build(dest, ep=None):
            mp4_sha = _create_valid_mp4(dest / "film.mp4")
            (dest / "qa.json").write_text(json.dumps({
                "probe": {
                    "format": {"duration": "80.0"},
                    "streams": [
                        {"codec_type": "video", "codec_name": "h264", "profile": "High", "width": 720, "height": 1280, "avg_frame_rate": "24/1", "nb_frames": "1920"},
                        {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2, "duration": "80.0"},
                    ],
                },
                "renderer": "water-5.4-test", "scenes": ep["scenes"], "motifs": ["water"], "audio": [],
            }), encoding="utf-8")
            return [{"scene_number": i + 1, "frames": 320} for i in range(len(ep["scenes"]))]

        with patch.object(water_render, "build", side_effect=_fake_build), \
             patch("production.water.technical_qa.validate_technical_quality", return_value={"status": "PASSED", "checks_passed": 23, "checks_total": 23, "audio_engineering": {"integrated_lufs": -16.0}}), \
             patch("production.water.creative_qa.validate_creative_quality", return_value={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8, "mandatory_failures": [], "llm_used": False, "frames_sampled": 12, "limitations": [], "standard": "TerraMind V2.1"}), \
             patch("production.water.creative_qa.generate_visual_review_pack", return_value={}), \
             patch("production.water.semantic.pipeline_bridge.run_production_semantic_qa", return_value={"standard": "SemQA", "status": "PASSED", "overall_score_out_of_5": 5.0, "blocking_defect_count": 0, "human_review_required": False}):
            res = pipe2.run("Why Does Ice Float on Water?", pillar="science", job_id=job_id, resume=True)

        assert res["status"] == "VERIFIED"
        for fname, (mtime, sha) in prior_hashes.items():
            fp = jobs_root / job_id / fname
            assert fp.stat().st_mtime_ns == mtime
            assert compute_file_hash(fp) == sha


def test_m2_disk_space_missing_take_ffmpeg_fail_verified_protect_and_db_down(tmp_path: Path, monkeypatch):
    repo_root = Path(__file__).resolve().parents[1]
    settings = json.loads((repo_root / "config" / "settings.json").read_text(encoding="utf-8"))
    takes_src = _prepare_6_takes(tmp_path / "takes_6_b")
    jobs_root = tmp_path / "jobs"

    # 1. Missing take file fails cleanly before FFmpeg encode
    bad_takes = tmp_path / "missing_takes"
    bad_takes.mkdir()
    shutil.copy2(takes_src / "take1.wav", bad_takes / "take1.wav")
    p_missing = ScreeningRoomPipeline(repo_root, settings, demo=True, voice_backend="file", takes_dir=bad_takes, jobs_root=jobs_root)
    with pytest.raises(ProductionError) as e_miss:
        p_missing.run("Why Does Ice Float on Water?", pillar="science", job_id="job_missing_take")
    assert e_miss.value.stage == "takes"

    # 2. Disk-space guard rejects render safely & preserves existing valid film.mp4 + prevents VERIFIED overwrite
    jdir = jobs_root / "job_disk_ffmpeg"
    jdir.mkdir(parents=True)
    # Seed up to takes PASSED cleanly using fake takes matching scene count
    p_fail_ren = ScreeningRoomPipeline(repo_root, settings, demo=True, voice_backend="file", takes_dir=takes_src, jobs_root=jobs_root)
    with patch("production.water.pipeline._check_disk_space", side_effect=ProductionError("render", "Insufficient free disk space (ENOSPC)", error_type="DiskSpaceError")):
        with pytest.raises(ProductionError) as e_disk:
            p_fail_ren.run("Why Does Ice Float on Water?", pillar="science", job_id="job_disk_ffmpeg")
    assert e_disk.value.error_type == "DiskSpaceError"
    assert json.loads((jdir / "status.json").read_text(encoding="utf-8"))["status"] == "FAILED"

    # Seed an existing valid film.mp4; FFmpeg failure on resume MUST NOT leave corrupted/deleted film.mp4 or mark VERIFIED
    valid_sha = _create_valid_mp4(jdir / "film.mp4")
    with patch.object(water_render, "build", side_effect=RuntimeError("ffmpeg encoder exited 1")):
        with pytest.raises(ProductionError):
            ScreeningRoomPipeline(repo_root, settings, demo=True, voice_backend="file", takes_dir=takes_src, jobs_root=jobs_root).run(
                "Why Does Ice Float on Water?", pillar="science", job_id="job_disk_ffmpeg", resume=True,
            )
    assert (jdir / "film.mp4").is_file() and hashlib.sha256((jdir / "film.mp4").read_bytes()).hexdigest() == valid_sha
    assert json.loads((jdir / "status.json").read_text(encoding="utf-8"))["status"] == "FAILED"

    # Verified job refuses resume overwrite
    st_ok = json.loads((jdir / "status.json").read_text(encoding="utf-8"))
    st_ok["status"] = "VERIFIED"
    (jdir / "status.json").write_text(json.dumps(st_ok), encoding="utf-8")
    with pytest.raises(ProductionError) as e_prot:
        ScreeningRoomPipeline(repo_root, settings, demo=True, voice_backend="file", takes_dir=takes_src, jobs_root=jobs_root).run(
            "Why Does Ice Float on Water?", pillar="science", job_id="job_disk_ffmpeg", resume=True,
        )
    assert e_prot.value.error_type == "VerifiedArtifactProtected"

    # 3. Corrupted intermediate checkpoint & restart recovery plan
    cp = CheckpointStore(tmp_path / "cp_m2.db")
    art = tmp_path / "04_script.json"
    art.write_text('{"title": "Ice", "narration": "ok"}', encoding="utf-8")
    cp.save_checkpoint(job_id="j_cp", stage_id="04_script", agent_name="Scriptwriter", status="PASSED", input_hash="h1", output_artifact_path=str(art))
    cp.save_checkpoint(job_id="j_cp", stage_id="05_storyboard", agent_name="CreativeDirector", status="RUNNING", input_hash="h2")
    # Corrupt 04_script.json on disk
    art.write_text("{CORRUPT_JSON", encoding="utf-8")
    rplan = cp.get_resume_plan("j_cp")
    assert rplan["recovered_running_count"] == 1
    assert any(c["stage_id"] == "04_script" for c in rplan["corrupted_stages"])
    assert rplan["resume_from_stage"] == "04_script"

    # 4. DB connection failure -> Screening Room API keeps serving disk-authoritative jobs & ProductionOrchestrator restart recovery
    monkeypatch.setattr(site, "JOBS", jobs_root)
    monkeypatch.setattr(site, "_db", lambda: None)
    monkeypatch.setattr(site, "DB_ENABLED", False)
    r_eps = site.app.test_client().get("/api/episodes")
    assert r_eps.status_code == 200 and any(j["job_id"] == "job_disk_ffmpeg" for j in r_eps.get_json()["jobs"])

    orch_db = DatabaseManager(tmp_path / "orch_m2.db")
    orch = ProductionOrchestrator(orch_db, jobs_dir=jobs_root)
    qitem = orch.enqueue_approved_topic(topic="Active Crash Job", pillar="science", approved_by="Fuad Yahya")
    orch.update_checkpoint(qitem["queue_id"], status="RENDERING", job_id="job_disk_ffmpeg", checkpoint_stage="render")
    rec = orch.recover_after_restart()
    assert rec["recovered_count"] == 1
    assert orch.get_queue_item(qitem["queue_id"])["status"] == "RECOVERABLE"


# ===========================================================================
# 3. APPROVAL & PUBLICATION SECURITY (7 ATTACKS + POSITIVE CONTROL)
# ===========================================================================

def test_m2_publication_security_all_7_attacks_fail_closed_and_valid_human_passes(tmp_path: Path):
    db = DatabaseManager(tmp_path / "sec.db")
    jdir = tmp_path / "jobs" / "job_sec_01"
    jdir.mkdir(parents=True)
    mp4 = jdir / "film.mp4"
    mp4_sha = _create_valid_mp4(mp4)

    def _write_passing_artifacts():
        (jdir / "status.json").write_text(json.dumps({"job_id": "job_sec_01", "status": "VERIFIED"}), encoding="utf-8")
        (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 1.0}), encoding="utf-8")
        (jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}), encoding="utf-8")
        (jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}), encoding="utf-8")
        (jdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_status": "PASSED_VERIFIED", "evidence_gate_passed": True}), encoding="utf-8")
        (jdir / "production_report.json").write_text(json.dumps({
            "job_id": "job_sec_01",
            "technical_qa_status": "PASSED",
            "creative_qa_status": "PASSED",
            "film_sha256": mp4_sha,
        }), encoding="utf-8")

    _write_passing_artifacts()
    db.start_job("job_sec_01", "Security Topic", "science", "live", str(jdir), "job_sec_01")

    # Attack 1: Publishing without approval
    with pytest.raises(ApprovalValidationError):
        validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=[], reviewer="Fuad Yahya")

    # Record valid human approvals on disk & DB
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    future_iso = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(timespec="seconds")
    canon = {
        "schema_version": 2,
        "job_id": "job_sec_01",
        "approvals": [{
            "approval_id": "appr_valid_1",
            "job_id": "job_sec_01",
            "gate": "publication",
            "decision": "APPROVED",
            "reviewer": "Fuad Yahya",
            "film_sha256": mp4_sha,
            "actual_film_sha256": mp4_sha,
            "decided_at": now_iso,
            "expires_at": future_iso,
        }],
    }
    (jdir / "approvals.json").write_text(json.dumps(canon), encoding="utf-8")
    db_appr = [{"id": 1, "gate": "publication", "decision": "APPROVED", "reviewer": "Fuad Yahya", "evidence": {"approval_id": "appr_valid_1", "film_sha256": mp4_sha}}]

    # Positive Control: Valid human approval + valid MP4 + passing QA -> PASSES
    ok = validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer="Fuad Yahya")
    assert ok["gates_verified"] is True

    # Attack 2: Expired approval
    expired = json.loads(json.dumps(canon))
    expired["approvals"][0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    (jdir / "approvals.json").write_text(json.dumps(expired), encoding="utf-8")
    with pytest.raises(ApprovalValidationError, match="expired"):
        validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer="Fuad Yahya")

    # Attack 3: Mismatched job_id in approvals.json
    mismatch_job = json.loads(json.dumps(canon))
    mismatch_job["job_id"] = "other_job"
    (jdir / "approvals.json").write_text(json.dumps(mismatch_job), encoding="utf-8")
    with pytest.raises(ApprovalValidationError, match="identity mismatch"):
        validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer="Fuad Yahya")
    (jdir / "approvals.json").write_text(json.dumps(canon), encoding="utf-8")

    # Attack 4: Tampered/corrupted MP4 after approval
    mp4.write_bytes(b"corrupted_mp4_bytes")
    with pytest.raises(ApprovalValidationError, match="mismatch"):
        validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer="Fuad Yahya")
    _create_valid_mp4(mp4)
    # Restore canonical approval matching fresh MP4
    canon["approvals"][0]["film_sha256"] = hashlib.sha256(mp4.read_bytes()).hexdigest()
    canon["approvals"][0]["actual_film_sha256"] = canon["approvals"][0]["film_sha256"]
    (jdir / "approvals.json").write_text(json.dumps(canon), encoding="utf-8")
    db_appr[0]["evidence"]["film_sha256"] = canon["approvals"][0]["film_sha256"]

    # Attack 5: Automated reviewer identity
    for bot_id in ("ai_agent", "system", "auto-bot", "cron"):
        with pytest.raises(ApprovalValidationError):
            validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer=bot_id)

    # Attack 6: Incomplete QA reports (missing semantic_qa.json)
    (jdir / "semantic_qa.json").unlink()
    with pytest.raises(ApprovalValidationError):
        validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer="Fuad Yahya")
    _write_passing_artifacts()
    canon["approvals"][0]["film_sha256"] = hashlib.sha256(mp4.read_bytes()).hexdigest()
    canon["approvals"][0]["actual_film_sha256"] = canon["approvals"][0]["film_sha256"]
    (jdir / "approvals.json").write_text(json.dumps(canon), encoding="utf-8")
    db_appr[0]["evidence"]["film_sha256"] = canon["approvals"][0]["film_sha256"]

    # Attack 7: Missing approval record on disk even though DB row exists
    (jdir / "approvals.json").unlink()
    with pytest.raises(ApprovalValidationError, match="missing"):
        validate_publication_eligibility(job_id="job_sec_01", job_dir=jdir, master_mp4=mp4, db_approvals=db_appr, reviewer="Fuad Yahya")
