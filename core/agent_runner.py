"""Instrumented Multi-Agent Production Runner & Human Review Packager.

Executes every mandatory TerraMind Studio agent through the centralized
MultiProviderManager (with bounded retries, automatic failover, capability
gating, and persistent SQLite checkpoints) and records an auditable
Agent Execution Matrix + Provider Failover Log + Provenance Manifest.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agents.creative_director import CreativeDirector
from agents.director import StudioManager
from agents.fact_checker import FactChecker
from agents.researcher import Researcher
from agents.scriptwriter import Scriptwriter
from agents.trend_scout import TrendScout
from agents.voice_director import VoiceDirector
from core.checkpoint_store import CheckpointStore, compute_file_hash, compute_payload_hash
from core.provider_manager import (
    AllProvidersUnavailableError,
    MultiProviderManager,
    get_provider_manager,
    redact_secrets,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_dotenv_safe(env_path: Path) -> None:
    """Load key=value pairs from .env into os.environ without printing any secrets."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class ManagedAgentLLM:
    """Adapter bridging BaseAgent.llm (`set_agent_context` + `chat_json`) to MultiProviderManager.

    Captures exact per-call provider, model, retry count, and failover events so
    the Agent Execution Matrix reflects verified execution rather than guesses.
    """

    def __init__(self, manager: MultiProviderManager, *, job_id: str) -> None:
        self.manager = manager
        self.job_id = job_id
        self.agent_role: str = "manager"
        self.last_metrics: dict[str, Any] = {}
        self.call_history: list[dict[str, Any]] = []

    def set_agent_context(self, role: str) -> None:
        self.agent_role = str(role or "manager")

    def chat_json(
        self,
        system_prompt: str,
        user_payload: dict[str, Any],
        model: str | None = None,
        schema_validator: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> str:
        res = self.manager.execute_json(
            agent_name=self.agent_role,
            system_prompt=system_prompt,
            user_payload=user_payload,
            schema_validator=schema_validator,
            job_id=self.job_id,
        )
        metrics = {
            "agent_role": self.agent_role,
            "provider": res["provider"],
            "model": res["model"],
            "attempts": res.get("attempts", 1),
            "retry_count": res.get("retry_count", 0),
            "latency_ms": res.get("latency_ms", 0.0),
            "tokens": res.get("tokens", 0),
            "failover_events": list(res.get("failover_events") or []),
        }
        self.last_metrics = metrics
        self.call_history.append(metrics)
        return res["raw_text"]


def _validate_non_empty_dict(data: Any, required_any: tuple[str, ...] = ()) -> tuple[bool, str]:
    if not isinstance(data, dict) or not data:
        return False, "output must be a non-empty JSON object"
    if required_any and not any(data.get(k) for k in required_any):
        return False, f"missing expected keys (any of {required_any})"
    return True, "PASSED"


def run_upstream_agents(
    *,
    topic: str,
    pillar: str,
    out_dir: Path,
    job_id: str,
    policy: dict[str, Any],
    speech_rate: float,
    cp_store: CheckpointStore,
    resume: bool = False,
    manager: MultiProviderManager | None = None,
    script_override: list[str] | None = None,
) -> dict[str, Any]:
    """Execute all 7 upstream TerraMind agents with full instrumentation & SQLite checkpoints."""
    out_dir.mkdir(parents=True, exist_ok=True)
    mgr = manager or get_provider_manager()
    llm = ManagedAgentLLM(mgr, job_id=job_id)

    base_payload: dict[str, Any] = {
        "studio_name": "TerraMind AI Content Factory",
        "topic": topic,
        "pillar": pillar,
        "target_duration_seconds": policy["target_seconds"],
        "target_duration_min_seconds": policy["min_seconds"],
        "target_duration_max_seconds": policy["max_seconds"],
        "hard_duration_limit_seconds": policy["hard_limit_seconds"],
        "speech_rate": speech_rate,
        "target_words": {"min": policy["words_min"], "max": policy["words_max"]},
        "visual_style": "illustrated_atlas_motion_explainer",
        "continuity_requirement": (
            "Maintain explicit topic continuity across every scene: each scene must advance "
            "the physical explanation of the topic and naturally reference the core subject "
            "(e.g. suspension bridge / bridge loads) in at least 4 of 5 scenes."
        ),
    }

    matrix: list[dict[str, Any]] = []
    failover_log: list[dict[str, Any]] = []

    def _run_stage(
        stage_id: str,
        agent_name: str,
        artifact_name: str,
        payload: dict[str, Any],
        fn: Callable[[], dict[str, Any]],
        required_any: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        artifact_path = out_dir / artifact_name
        in_hash = compute_payload_hash(payload)

        # Idempotent resume: never re-run validated PASSED stage
        if resume and cp_store.can_reuse_checkpoint(job_id, stage_id, in_hash) and artifact_path.is_file():
            cp = cp_store.get_checkpoint(job_id, stage_id) or {}
            cached = json.loads(artifact_path.read_text(encoding="utf-8"))
            matrix.append({
                "agent_name": agent_name,
                "stage_id": stage_id,
                "start_time": cp.get("start_time", ""),
                "completion_time": cp.get("completion_time", ""),
                "provider": cp.get("provider", ""),
                "model": cp.get("model", ""),
                "retry_count": max(0, int(cp.get("attempt_count", 1)) - 1),
                "failover_events": cp.get("failover_events", []),
                "input_hash": in_hash,
                "output_hash": cp.get("output_hash", compute_file_hash(artifact_path)),
                "schema_validation": cp.get("validation_result", "PASSED"),
                "final_status": "PASSED",
                "reused_checkpoint": True,
            })
            return cached

        start_ts = _utc_now()
        before_calls = len(llm.call_history)
        cp_store.save_checkpoint(
            job_id=job_id,
            stage_id=stage_id,
            agent_name=agent_name,
            status="RUNNING",
            input_hash=in_hash,
            start_time=start_ts,
        )
        try:
            result = fn()
        except AllProvidersUnavailableError as exc:
            cp_store.mark_waiting_for_provider(
                job_id=job_id,
                stage_id=stage_id,
                agent_name=agent_name,
                input_hash=in_hash,
                error_details=str(exc),
                failover_events=exc.events,
            )
            failover_log.append({
                "stage_id": stage_id,
                "agent_name": agent_name,
                "status": "WAITING_FOR_PROVIDER",
                "events": [redact_secrets(e) for e in exc.events],
            })
            raise
        except Exception as exc:
            cp_store.save_checkpoint(
                job_id=job_id,
                stage_id=stage_id,
                agent_name=agent_name,
                status="FAILED",
                input_hash=in_hash,
                start_time=start_ts,
                completion_time=_utc_now(),
                error_details=redact_secrets(str(exc)),
            )
            raise

        end_ts = _utc_now()
        stage_calls = llm.call_history[before_calls:]
        provider = stage_calls[-1]["provider"] if stage_calls else "deterministic_engine"
        model = stage_calls[-1]["model"] if stage_calls else "local_rules"
        retry_count = sum(int(c.get("retry_count", 0)) for c in stage_calls)
        events = [e for c in stage_calls for e in (c.get("failover_events") or [])]

        ok, val_msg = _validate_non_empty_dict(result, required_any=required_any)
        artifact_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        out_hash = compute_file_hash(artifact_path)
        final_status = "PASSED" if ok else "FAILED"

        cp_store.save_checkpoint(
            job_id=job_id,
            stage_id=stage_id,
            agent_name=agent_name,
            status=final_status,
            input_hash=in_hash,
            output_artifact_path=str(artifact_path),
            output_hash=out_hash,
            provider=provider,
            model=model,
            attempt_count=retry_count + 1,
            start_time=start_ts,
            completion_time=end_ts,
            validation_result=val_msg,
            failover_events=events,
        )
        entry = {
            "agent_name": agent_name,
            "stage_id": stage_id,
            "start_time": start_ts,
            "completion_time": end_ts,
            "provider": provider,
            "model": model,
            "retry_count": retry_count,
            "failover_events": [redact_secrets(e) for e in events],
            "input_hash": in_hash,
            "output_hash": out_hash,
            "schema_validation": val_msg,
            "final_status": final_status,
            "reused_checkpoint": False,
        }
        matrix.append(entry)
        if events:
            failover_log.append({
                "stage_id": stage_id,
                "agent_name": agent_name,
                "provider": provider,
                "model": model,
                "retry_count": retry_count,
                "events": entry["failover_events"],
            })
        if not ok:
            raise RuntimeError(f"Agent '{agent_name}' failed schema validation: {val_msg}")
        return result

    # 00 Studio Director
    brief = _run_stage(
        "00_studio_brief",
        "Studio Director",
        "00_studio_brief.json",
        base_payload,
        lambda: StudioManager(llm, demo=False).execute(base_payload),
        required_any=("production_goal", "creative_principle", "audience"),
    )

    # 01 Trend Scout
    scout_payload = {**base_payload, "studio_brief": brief}
    idea = _run_stage(
        "01_idea",
        "Trend Scout",
        "01_idea.json",
        scout_payload,
        lambda: {**TrendScout(llm, demo=False).execute(scout_payload), "topic": topic},
        required_any=("topic", "working_title", "hook"),
    )

    # 02 Researcher (real scholarly retrieval + cloud_strong LLM; never weak local 3B)
    res_payload = {**base_payload, "studio_brief": brief, "idea": idea}
    research = _run_stage(
        "02_research",
        "Researcher",
        "02_research.json",
        res_payload,
        lambda: Researcher(llm, demo=False).execute(res_payload),
        required_any=("key_claims", "scholarly_sources", "research_question", "key_facts", "sources", "summary"),
    )

    # 03 Fact Checker (real cloud_strong verification; never weak local 3B)
    fc_payload = {**base_payload, "research": research}
    fact_check = _run_stage(
        "03_fact_check",
        "Fact Checker",
        "03_fact_check.json",
        fc_payload,
        lambda: FactChecker(llm, demo=False).execute(fc_payload),
        required_any=("status", "claim_assessments", "verified_claims", "claims", "overall_status", "verdict", "issues"),
    )

    # 04 Scriptwriter
    sw_payload = {
        **base_payload,
        "studio_brief": brief,
        "idea": idea,
        "research": research,
        "fact_check": fact_check,
        "editorial_script_override": bool(script_override),
    }

    def _run_scriptwriter() -> dict[str, Any]:
        if not script_override:
            return Scriptwriter(llm, demo=False).execute(sw_payload)
        # Editorial script mode: Scriptwriter still executes a real LLM review/structuring pass
        # through MultiProviderManager without fabricating scholarly citations.
        llm.set_agent_context("Scriptwriter")
        raw = llm.chat_json(
            (
                "You are the TerraMind Scriptwriter. Structure and review the provided editorial "
                "5-scene script for pacing, hook strength, and explicit topic continuity. "
                "Do not fabricate citations. Return valid JSON with keys: title, hook, "
                "continuity_notes, and scenes (list of {scene_number, narration})."
            ),
            {
                "topic": topic,
                "pillar": pillar,
                "fact_check_verdict": fact_check.get("verdict"),
                "editorial_scenes": [
                    {"scene_number": i + 1, "narration": t}
                    for i, t in enumerate(script_override)
                ],
            },
        )
        parsed = json.loads(raw)
        parsed["editorial_script_preserved"] = True
        parsed["scenes"] = [
            {"scene_number": i + 1, "narration": t}
            for i, t in enumerate(script_override)
        ]
        parsed["narration"] = " ".join(script_override)
        return parsed

    script_data = _run_stage(
        "04_script_agent",
        "Scriptwriter",
        "04_script_agent.json",
        sw_payload,
        _run_scriptwriter,
        required_any=("scenes", "narration", "script", "title", "hook"),
    )

    # Extract scene narrations (or honor explicit editorial script_override if supplied)
    if script_override:
        resolved_scenes = list(script_override)
    else:
        raw_scenes = script_data.get("scenes") or []
        resolved_scenes = [
            str(s.get("narration") or s.get("voiceover") or s.get("text") or "").strip()
            if isinstance(s, dict)
            else str(s).strip()
            for s in raw_scenes
        ]
        resolved_scenes = [s for s in resolved_scenes if s]

    # 05 Creative Director
    cd_payload = {
        **base_payload,
        "research": research,
        "script": {**script_data, "scenes": [{"scene_number": i + 1, "narration": t} for i, t in enumerate(resolved_scenes)]},
    }
    storyboard_agent = _run_stage(
        "05_storyboard_agent",
        "Creative Director",
        "05_storyboard.json",
        cd_payload,
        lambda: CreativeDirector(llm, demo=False).execute(cd_payload),
        required_any=("scenes", "visual_style", "storyboard", "shots"),
    )

    # 06 Voice Director (compact storyboard summary to avoid unnecessary token bloat)
    vd_payload = {
        **base_payload,
        "script": {
            "topic": topic,
            "scenes": [{"scene_number": i + 1, "narration": t} for i, t in enumerate(resolved_scenes)],
        },
        "storyboard_summary": {
            "visual_style": storyboard_agent.get("visual_style", "illustrated_atlas_motion_explainer"),
            "scene_count": len(resolved_scenes),
        },
    }
    voice_plan = _run_stage(
        "06_voice_plan",
        "Voice Director",
        "06_voice_plan.json",
        vd_payload,
        lambda: VoiceDirector(llm, demo=False).execute(vd_payload),
        required_any=("voice_profile", "delivery_map", "pacing_notes", "voice_direction", "scenes", "pacing", "tone"),
    )

    # Persist real retrieved citations into sources.json (zero fabrication!)
    sources_out = {
        "topic": topic,
        "source_policy": "real_scholarly_retrieval_via_researcher_agent",
        "source_status": research.get("source_status", "retrieved"),
        "citations": research.get("scholarly_sources") or research.get("sources") or research.get("verified_sources") or [],
        "retrieval": research.get("retrieval") or {},
    }
    (out_dir / "sources.json").write_text(json.dumps(sources_out, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "brief": brief,
        "idea": idea,
        "research": research,
        "fact_check": fact_check,
        "script_agent": script_data,
        "storyboard_agent": storyboard_agent,
        "voice_plan": voice_plan,
        "resolved_scenes": resolved_scenes,
        "agent_matrix": matrix,
        "failover_log": failover_log,
    }
