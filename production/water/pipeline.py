"""TerraMind screening-room production pipeline.

Connects the EXISTING production agents and validators to the Water renderer
so a brand-new topic becomes a verified 720x1280 episode without any
prewritten script, storyboard, or approved voice takes:

    Topic
      -> 00 Studio Director  (production brief, existing agent)
      -> 01 Trend Scout      (topic intake, topic locked to the user's request)
      -> 02 Researcher       (claims + candidate sources, existing agent)
      -> 03 Fact Checker     (verdict gate — fails closed, existing agent)
      -> 04 Scriptwriter     (English narration, existing agent)
      -> 05 Creative Director(storyboard scenes, existing agent)
      -> 07 Voice Director   (spoken text, existing agent)
      -> Voice takes         (one measured take per scene; Pocket TTS backend
                              by default, or a file backend for environments
                              without pocket-tts — explicitly labelled)
      -> Episode assembly    (episode.py contract; narration verbatim)
      -> Water renderer      (render.py: audio sync, FFmpeg encode)
      -> Technical QA        (FFprobe delivery contract + audio audit)
      -> Creative QA         (TerraMind V2.1: eight mandatory dimensions,
                              measured from the rendered master and the job's
                              own artifacts — never graded by an LLM)
      -> Website preview     (site.py serves film.mp4 / qa.json / artifacts)
      -> Human approval      (review + approval gates live in the screening
                              room; this pipeline never publishes anything)

Design rules:
  * Agents, HandoffValidator, AudioEngine and the Water renderer are reused
    as-is; this module only orchestrates and persists their contracts.
  * Every handoff is validated exactly like core/director.py: at most one
    revision, then fail closed. Factual gates (fact-check verdict, word
    count, duration window) are preserved.
  * Progress is persisted to status.json after every transition so the
    screening room survives restarts and never shows a stale "Rendering".
  * No publication features. Nothing is uploaded anywhere.
  * Secrets never appear in artifacts: LLM telemetry only records provider,
    model, tokens and latency (DeployClient redacts credentials itself).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agents import (
    CreativeDirector,
    FactChecker,
    Researcher,
    Scriptwriter,
    StudioManager,
    TrendScout,
    VoiceDirector,
)
from agents.story_architect import StoryArchitect
from core.creative_orchestrator import build_agent_execution_report, verify_script_against_dossier
from core.story_engine import build_story_blueprint, classify_story_request, evaluate_story_qa
from core.agent_contract import classify_runtime_failure, validate_agent_output
from core.approval_integrity import atomic_write_json
from core.director import StudioDirector, _lock_manager_brief
from core.observability import build_unified_production_report, classify_operator_status
from core.production_state import (
    DuplicateJobExecutionError,
    JobExecutionLock,
    resolve_state_for_stage,
    write_job_state_snapshot,
)
from core.duration_policy import (
    DEFAULT_SPEECH_RATE,
    HARD_DURATION_LIMIT_SECONDS,
    TARGET_DURATION_SECONDS,
    TARGET_WORDS_MAX,
    TARGET_WORDS_MIN,
    check_hard_duration_limit,
    estimate_narration_duration_seconds,
    resolve_duration_policy,
)
from core.evidence import (
    FAILURE_NONE,
    GATE_CONTRADICTED_BLOCKED,
    GATE_INSUFFICIENT_EVIDENCE,
    evaluate_evidence_gate,
)
from core.handoff_validator import HandoffValidator
from core.llm import HybridLLMClient, OllamaClient, resolve_llm_selection
from core.storytelling import build_script_segments, evaluate_readability, infer_segment_delivery
from core.utils import slugify, utc_job_id, word_count, write_json
from integrations.audio_engine import VOICE_ATTRIBUTIONS, AudioEngine
from production.water import creative_qa as creative_validator
from production.water import episode as episode_contract
from production.water import render as water_render
from production.water import technical_qa as technical_validator

# Website-visible stage plan: (key, label). Keys double as HandoffValidator
# stage names for the agent stages.
STAGE_PLAN: list[tuple[str, str]] = [
    ("manager", "00 Studio Director — production brief"),
    ("scout", "01 Trend Scout — topic intake"),
    ("research", "02 Researcher — claims & sources"),
    ("fact_check", "03 Fact Checker — verdict gate"),
    ("script", "04 Scriptwriter — narration"),
    ("storyboard", "05 Creative Director — storyboard"),
    ("voice_plan", "07 Voice Director — spoken text"),
    ("takes", "Voice generation — one measured take per scene"),
    ("episode", "Episode assembly — renderer contract"),
    ("render", "Water renderer — audio sync + FFmpeg encode"),
    ("qa", "Technical QA — FFprobe delivery contract + audio audit"),
    ("qa_creative", "Creative QA — TerraMind V2.1 eight-dimension validation"),
]

# Creative QA is a hard gate: an episode that fails any of the eight mandatory
# V2.1 dimensions is not delivered, whatever the technical contract says.
CREATIVE_STANDARD = creative_validator.STANDARD
APPROVAL_GATES: tuple[str, ...] = ("creative_review", "publication")

TAKE_SUFFIXES = (".wav", ".mp3", ".m4a", ".ogg", ".flac")
FPS_CONST = 24  # renderer contract: the delivery master is always 24 fps


class ProductionError(RuntimeError):
    """Structured, user-presentable production failure."""

    def __init__(self, stage: str, message: str, *, error_type: str | None = None,
                 report: dict[str, Any] | None = None):
        self.stage = stage
        self.error_type = error_type or "ProductionError"
        self.report = report
        super().__init__(message)


def _check_disk_space(path: Path, min_free_mb: int | None = None) -> None:
    """Fail cleanly before FFmpeg/render writes if free filesystem space is critically low."""
    threshold_mb = (
        int(min_free_mb)
        if min_free_mb is not None
        else int(os.environ.get("TERRAMIND_MIN_FREE_DISK_MB", "512") or 512)
    )
    if threshold_mb <= 0:
        return
    probe_target = path if path.exists() else path.parent
    usage = shutil.disk_usage(str(probe_target))
    free_mb = usage.free / (1024.0 * 1024.0)
    if free_mb < threshold_mb:
        raise ProductionError(
            "render",
            f"Insufficient free disk space to render safely ({free_mb:.1f} MiB free < {threshold_mb} MiB required).",
            error_type="DiskSpaceError",
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# `core.production_record.LIVE` — spelled out here so the log line above does
# not need the import at module scope.
LIVE_PRODUCTION_MODE = "LIVE"


class ScreeningRoomPipeline:
    """Runs one screening-room production job from topic to verified MP4."""

    def __init__(
        self,
        root: Path,
        settings: dict[str, Any],
        *,
        demo: bool = False,
        voice_backend: str = "pocket_tts",
        takes_dir: Path | str | None = None,
        jobs_root: Path | str | None = None,
        on_event: Callable[[str, str, str], None] | None = None,
        logger: logging.Logger | None = None,
        readiness: dict[str, Any] | None = None,
        script_source: str = "ai",
        manual_script: str | None = None,
    ):
        self.root = Path(root)
        self.settings = settings
        self.demo = bool(demo)
        if voice_backend not in {"pocket_tts", "file"}:
            raise ValueError(
                "voice_backend must be 'pocket_tts' (automatic TTS) or "
                "'file' (pre-generated takes directory, explicitly labelled)"
            )
        src_norm = str(script_source or "ai").strip().lower()
        if src_norm not in {"ai", "manual"}:
            raise ValueError("script_source must be 'ai' or 'manual'.")
        self.script_source = src_norm
        self.manual_script = str(manual_script or "").strip() if src_norm == "manual" else None
        if self.script_source == "manual" and not self.manual_script:
            raise ValueError("Manual Script Mode requires a non-empty manual script.")
        self.voice_backend = voice_backend
        self.takes_dir = Path(takes_dir) if takes_dir else None
        self.jobs_root = Path(jobs_root) if jobs_root else self.root / "delivery" / "jobs"
        self.on_event = on_event
        self.log = logger or logging.getLogger("terramind.screening_room")
        self.validator = HandoffValidator()
        self.llm: Any = None
        self._handoff_reports: list[dict[str, Any]] = []
        self.job_dir: Path | None = None
        self.status: dict[str, Any] = {}
        # snapshot of core.production_readiness taken BEFORE the job existed,
        # recorded in provenance.json so a job can always show what the host
        # looked like when it was allowed to start
        self.readiness = readiness

    # ------------------------------------------------------------------
    # Status persistence (single source of truth for the website)
    # ------------------------------------------------------------------

    def _init_status(self, job_id: str, topic: str) -> None:
        llm_cfg = self.settings.get("llm", {})
        selection = resolve_llm_selection(llm_cfg)
        provider = selection["provider"]
        active = selection["active_provider"]
        if self.demo:
            llm_mode = "demo-builtin-agents (no LLM calls)"
        elif active == "ollama":
            llm_mode = f"ollama (local only — {selection['model']})"
        else:
            llm_mode = f"{provider}/{active}" if provider == "hybrid" else active
            if not selection["allow_fallback"]:
                # The mode label is evidence: say plainly that a provider
                # failure fails the job instead of switching models.
                llm_mode += f" (no fallback — {active} only)"
        self.status = {
            "job_id": job_id,
            "topic": topic,
            "status": "RUNNING",
            "canonical_state": "CREATED",
            "current_stage": None,
            "script_source": self.script_source,
            "editorial_review_status": (
                "skipped_manual_input" if self.script_source == "manual" else "pending"
            ),
            "mode": {
                "llm": llm_mode,
                "tts": self.voice_backend,
                "takes_dir": str(self.takes_dir) if self.takes_dir else None,
                "script_source": self.script_source,
            },
            "stages": [
                {"key": key, "label": label, "state": "PENDING", "detail": "",
                 "started_at": None, "ended_at": None, "seconds": None}
                for key, label in STAGE_PLAN
            ],
            "error": None,
            "artifacts": {},
            "created_at": _now(),
            "updated_at": _now(),
        }
        self._write_status()

    def _write_status(self) -> None:
        if not self.job_dir:
            return
        self.status["updated_at"] = _now()
        write_job_state_snapshot(self.job_dir, self.status)

    def _stage(self, key: str) -> dict[str, Any]:
        for stage in self.status["stages"]:
            if stage["key"] == key:
                return stage
        raise KeyError(key)

    def _stage_state(self, key: str, state: str, detail: str = "") -> None:
        stage = self._stage(key)
        stage["state"] = state
        if detail:
            stage["detail"] = detail
        if state == "RUNNING":
            stage["started_at"] = _now()
            self.status["current_stage"] = key
            self.status["canonical_state"] = resolve_state_for_stage(key)
        elif state in {"PASSED", "FAILED", "SKIPPED"}:
            stage["ended_at"] = _now()
            if stage["started_at"]:
                t0 = datetime.fromisoformat(stage["started_at"])
                t1 = datetime.fromisoformat(stage["ended_at"])
                stage["seconds"] = round((t1 - t0).total_seconds(), 2)
        self._write_status()
        if self.on_event:
            try:
                self.on_event(key, state, detail)
            except Exception:  # a broken UI callback must never kill production
                self.log.warning("stage event callback failed", exc_info=True)

    def _combined_llm_metrics(self) -> dict[str, Any] | None:
        """Merge current-run LLM metrics with persisted metrics from prior resumed stages."""
        cur = (
            self.llm.get_summary_metrics()
            if hasattr(self.llm, "get_summary_metrics") else None
        )
        prior = getattr(self, "_prior_llm_metrics", None)
        if not isinstance(prior, dict) or not prior.get("total_calls"):
            return cur
        if not isinstance(cur, dict) or not cur.get("total_calls"):
            return dict(prior)
        p_calls = int(prior.get("total_calls") or 0)
        c_calls = int(cur.get("total_calls") or 0)
        tot_calls = p_calls + c_calls
        p_lat = float(prior.get("avg_latency_ms") or 0.0)
        c_lat = float(cur.get("avg_latency_ms") or 0.0)
        avg_lat = round((p_lat * p_calls + c_lat * c_calls) / max(1, tot_calls), 2)
        return {
            "total_calls": tot_calls,
            "total_tokens": int(prior.get("total_tokens") or 0) + int(cur.get("total_tokens") or 0),
            "avg_latency_ms": avg_lat,
            "providers_used": sorted(set(prior.get("providers_used") or []) | set(cur.get("providers_used") or [])),
            "models_used": sorted(set(prior.get("models_used") or []) | set(cur.get("models_used") or [])),
        }

    def _write_provenance(self) -> Path | None:
        """Write `provenance.json`: what this job ACTUALLY consumed.

        Derived from the job's own artifacts on every call, so it stays true
        whether the run is live or demo, and whether it ends verified or
        failed. `production_mode` comes from the single honesty rule in
        `core.production_record.classify_record` — the same rule
        `scripts/verify_production.py` applies.
        """
        if not self.job_dir:
            return None
        from core.production_record import RECORD_FILENAME, build_record
        metrics = self._combined_llm_metrics()
        record = build_record(
            self.job_dir, self.settings,
            mode_label=str((self.status.get("mode") or {}).get("llm") or ""),
            voice_backend=self.voice_backend,
            takes_dir=str(self.takes_dir) if self.takes_dir else None,
            llm_metrics=metrics,
            demo=self.demo,
            readiness=self.readiness,
        )
        record["recorded_at"] = _now()
        path = self.job_dir / RECORD_FILENAME
        write_json(path, record)
        if record["production_mode"] != LIVE_PRODUCTION_MODE:
            reasons = record["not_real_production_because"]
            self.log.info("Job %s provenance: %s (%d reason(s): %s)",
                          self.job_dir.name, record["production_mode"],
                          len(reasons), reasons[0] if reasons else "")
        self._add_artifact("provenance", path)
        return path

    def _add_artifact(self, name: str, path: Path) -> None:
        try:
            self.status["artifacts"][name] = str(path.relative_to(self.job_dir))
        except (ValueError, AttributeError):
            self.status["artifacts"][name] = str(path)
        self._write_status()

    # ------------------------------------------------------------------
    # Agent execution with the existing validator contract
    # ------------------------------------------------------------------

    def _persist_handoff(self, stage_key: str, report: dict[str, Any]) -> None:
        report = dict(report)
        report.setdefault("stage", stage_key)
        # When a resumed/retried stage succeeds, supersede any prior FAILED/BLOCKED
        # report for that same stage_key so handoff_validation.json reflects the
        # authoritative outcome while preserving prior attempt history.
        if report.get("status") in {"PASS", "WARNING"}:
            superseded = [
                r for r in self._handoff_reports
                if r.get("stage") == stage_key and r.get("status") in {"FAILED", "BLOCKED"}
            ]
            if superseded:
                report["superseded_failures"] = len(superseded)
                self._handoff_reports = [
                    r for r in self._handoff_reports
                    if not (r.get("stage") == stage_key and r.get("status") in {"FAILED", "BLOCKED"})
                ]
        self._handoff_reports.append(report)
        artifact = {
            "topic": self.status.get("topic", ""),
            "mode": self.status.get("mode", {}).get("llm", ""),
            "agent_count": len(self._handoff_reports),
            "reports": self._handoff_reports,
            "warning_count": sum(r.get("status") == "WARNING" for r in self._handoff_reports),
            "blocked_count": sum(r.get("status") == "BLOCKED" for r in self._handoff_reports),
            "failed_count": sum(r.get("status") == "FAILED" for r in self._handoff_reports),
            "revision_attempt_count": sum(r.get("revision_attempts", 0) for r in self._handoff_reports),
            "execution_attempt_count": sum(r.get("execution_attempts", 1) for r in self._handoff_reports),
        }
        write_json(self.job_dir / "handoff_validation.json", artifact)
        self._add_artifact("handoff_validation",
                           self.job_dir / "handoff_validation.json")

    def _agent_provenance(self, stage_key: str, agent_obj: Any, before_count: int) -> dict[str, Any]:
        stage_ids = {
            "manager": ("00", "Studio Director"),
            "scout": ("01", "Trend Scout"),
            "research": ("02", "Researcher"),
            "fact_check": ("03", "Fact Checker"),
            "script": ("04", "Scriptwriter"),
            "storyboard": ("05", "Creative Director"),
            "voice": ("07", "Voice Director"),
        }
        agent_id, agent_name = stage_ids.get(stage_key, ("unknown", stage_key))
        llm_client = getattr(agent_obj, "llm", None)
        history = getattr(llm_client, "metrics_history", None)
        if isinstance(history, list):
            stage_metrics = [m for m in history[before_count:] if isinstance(m, dict)]
        else:
            last_m = getattr(llm_client, "last_metrics", None)
            stage_metrics = [last_m] if isinstance(last_m, dict) and last_m else []
        providers = sorted({str(m.get("provider")) for m in stage_metrics if m.get("provider")})
        models = sorted({str(m.get("model")) for m in stage_metrics if m.get("model")})
        mode = self.status.get("mode", {}).get("llm", "")
        return {
            "agent_id": agent_id,
            "agent_name": agent_name,
            "agent_role": getattr(agent_obj, "role", agent_name),
            "agent_class": type(agent_obj).__name__,
            "mode": mode,
            "provider": "demo" if self.demo else (providers[-1] if providers else mode),
            "providers_used": ["demo"] if self.demo else providers,
            "model": "demo" if self.demo else (models[-1] if models else None),
            "models_used": ["demo"] if self.demo else models,
            "llm_calls": 0 if self.demo else len(stage_metrics),
            "executed_at": _now(),
        }

    def _execute_agent(self, stage_key: str, agent_obj: Any, payload: dict[str, Any],
                       artifact_name: str) -> tuple[dict[str, Any], str]:
        """Execute one agent, validate its handoff, allow at most one revision.

        Mirrors core/director.py::_execute_validated_agent semantics exactly:
        FAILED on execution error, one revision on BLOCKED (never in demo),
        and fail-closed when the revision stays BLOCKED.
        """
        topic = self.status.get("topic", "")
        llm_client = getattr(agent_obj, "llm", None)
        history_before = (
            len(llm_client.metrics_history)
            if isinstance(getattr(llm_client, "metrics_history", None), list)
            else 0
        )

        def failure_report(attempts: int, exc: Exception,
                           initial: dict | None = None) -> dict:
            report = {
                "stage": stage_key,
                "status": "FAILED",
                "issues": [],
                "warnings": [],
                "revision_attempts": attempts - 1,
                "execution_attempts": attempts,
                "error_type": type(exc).__name__,
                "error_message": str(exc),
                "provenance": self._agent_provenance(stage_key, agent_obj, history_before),
            }
            if initial is not None:
                report["initial_validation"] = initial
            return report

        try:
            output = agent_obj.execute(payload)
        except Exception as exc:
            report = failure_report(1, exc)
            self._persist_handoff(stage_key, report)
            raise ProductionError(
                stage_key,
                f"Agent '{stage_key}' failed: {type(exc).__name__}: {exc}",
                error_type=type(exc).__name__, report=report,
            ) from exc

        initial = self.validator.validate(stage=stage_key, topic=topic,
                                          source=payload, output=output)
        report = dict(initial)
        report["revision_attempts"] = 0

        if initial["status"] == "BLOCKED":
            issues = initial.get("issues", [])
            if self.demo:
                report["revision_skipped_demo"] = True
                report["provenance"] = self._agent_provenance(stage_key, agent_obj, history_before)
                self._persist_handoff(stage_key, report)
                raise ProductionError(
                    stage_key,
                    f"Handoff blocked at '{stage_key}' (demo mode does not retry): "
                    + "; ".join(str(i) for i in issues),
                    error_type="HandoffBlocked", report=report,
                )
            retry_payload = dict(payload)
            retry_payload.update({
                "validation_feedback": self.validator.revision_feedback(initial),
                "previous_output": output,
                "revision_attempt": 1,
            })
            try:
                output = agent_obj.execute(retry_payload)
            except Exception as exc:
                report = failure_report(2, exc, initial=initial)
                self._persist_handoff(stage_key, report)
                raise ProductionError(
                    stage_key,
                    f"Agent '{stage_key}' failed during revision: "
                    f"{type(exc).__name__}: {exc}",
                    error_type=type(exc).__name__, report=report,
                ) from exc
            final = self.validator.validate(stage=stage_key, topic=topic,
                                            source=retry_payload, output=output)
            report = dict(final)
            report["revision_attempts"] = 1
            report["initial_validation"] = initial
            if report["status"] == "BLOCKED":
                report["provenance"] = self._agent_provenance(stage_key, agent_obj, history_before)
                self._persist_handoff(stage_key, report)
                raise ProductionError(
                    stage_key,
                    f"Handoff remains blocked at '{stage_key}' after one revision: "
                    + "; ".join(str(i) for i in report.get("issues", [])),
                    error_type="HandoffBlocked", report=report,
                )

        if not self.demo:
            ok_contract, contract_msg = validate_agent_output(stage_key, output)
            if not ok_contract:
                raise ProductionError(
                    stage_key,
                    f"Agent contract validation failed at '{stage_key}': {contract_msg}",
                    error_type="SchemaValidationError",
                    report={"stage": stage_key, "status": "FAILED", "contract_error": contract_msg},
                )

        report["provenance"] = self._agent_provenance(stage_key, agent_obj, history_before)
        self._persist_handoff(stage_key, report)
        # Update live Screening Room mode telemetry with the actual provider/model executed
        last_m = getattr(self.llm, "last_metrics", None)
        if isinstance(last_m, dict) and last_m.get("provider"):
            act_prov = str(last_m.get("provider"))
            act_mod = str(last_m.get("model") or "")
            is_fb = str(last_m.get("status") or "").upper() == "FAILOVER"
            self.status.setdefault("mode", {})["active_provider"] = act_prov
            self.status["mode"]["active_model"] = act_mod
            self.status["mode"]["fallback_active"] = is_fb
            if is_fb:
                self.status["mode"]["llm"] = f"hybrid/gemini -> {act_prov} ({act_mod}) [auto-failover]"
            self._write_status()
        path = self.job_dir / artifact_name
        write_json(path, output)
        self._add_artifact(artifact_name.split(".")[0], path)
        detail = report.get("status", "PASS")
        if isinstance(last_m, dict) and last_m.get("provider"):
            detail += f" [{last_m.get('provider')}/{last_m.get('model') or '?'}]"
        if report.get("revision_attempts"):
            detail += f" (recovered after {report['revision_attempts']} revision)"
        return output, detail

    # ------------------------------------------------------------------
    # Voice takes
    # ------------------------------------------------------------------

    def _audio_engine(self) -> AudioEngine:
        audio_cfg = self.settings.get("audio", {})
        production_cfg = self.settings.get("production", {})
        return AudioEngine(
            voice=audio_cfg.get("voice", "alba"),
            language=str(audio_cfg.get("language", "english")).lower(),
            ffmpeg_path=audio_cfg.get("ffmpeg_path",
                                      production_cfg.get("ffmpeg_binary", "ffmpeg")),
            ffprobe_path=audio_cfg.get("ffprobe_path", "ffprobe"),
            device=audio_cfg.get("device", "cpu"),
            quantize=audio_cfg.get("quantize", False),
            temperature=audio_cfg.get("temperature", 0.46),
            speech_rate=audio_cfg.get("speech_rate", DEFAULT_SPEECH_RATE),
            target_lufs=audio_cfg.get("target_lufs", -16.0),
            true_peak_dbfs=audio_cfg.get("true_peak_dbfs", -2.0),
            eos_threshold=audio_cfg.get("eos_threshold"),
            frames_after_eos=audio_cfg.get("frames_after_eos"),
            sampler_decode_steps=audio_cfg.get("sampler_decode_steps"),
        )

    @staticmethod
    def _probe_duration(path: Path, ffprobe: str = "ffprobe") -> float:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            timeout=60,
        )
        text = str(out, "utf-8").strip()
        if not text or text.upper() == "N/A":
            return 0.0
        return float(text)

    def _duration_policy(self) -> dict[str, Any]:
        return resolve_duration_policy(self.settings)

    def _delivery_window(self) -> tuple[float, float]:
        policy = self._duration_policy()
        return float(policy["window_min_seconds"]), float(policy["window_max_seconds"])

    def _collect_takes_file_backend(self, scenes: list[dict], takes_dir: Path | None) -> list[Path]:
        if takes_dir is None:
            raise ProductionError(
                "takes",
                "voice_backend='file' requires a takes directory "
                "(--takes-dir / takes_dir parameter).",
                error_type="ConfigurationError",
            )
        if not takes_dir.is_dir():
            raise ProductionError(
                "takes",
                f"voice_backend='file' but takes directory not found: {takes_dir}",
                error_type="ConfigurationError",
            )
        takes: list[Path] = []
        missing: list[str] = []
        for index in range(1, len(scenes) + 1):
            found = None
            for suffix in TAKE_SUFFIXES:
                candidate = takes_dir / f"take{index}{suffix}"
                if candidate.is_file() and candidate.stat().st_size > 0:
                    found = candidate
                    break
            if found is None:
                missing.append(f"take{index}.{{{','.join(s.lstrip('.') for s in TAKE_SUFFIXES)}}}")
                continue
            destination = self.job_dir / "takes" / found.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(found, destination)
            takes.append(destination)
        if missing:
            raise ProductionError(
                "takes",
                "voice_backend='file' is missing takes in "
                f"{takes_dir}: {', '.join(missing)}. Provide exactly one "
                f"take per scene ({len(scenes)} scenes).",
                error_type="ConfigurationError",
            )
        return takes

    def _generate_takes_tts(
        self,
        scenes: list[dict],
        *,
        keep_raw: bool = False,
        pronunciation_notes: list[str] | None = None,
        pronunciation_map: dict[str, str] | None = None,
        delivery_intentions: list[dict[str, Any]] | None = None,
    ) -> tuple[list[Path], list[dict[str, Any]]]:
        engine = self._audio_engine()
        if not engine._pocket_tts_cli:
            raise ProductionError(
                "takes",
                "Pocket TTS backend selected but the pocket-tts CLI is not "
                "installed. Run: scripts/install_optional_integrations.sh --tts "
                "(or select the 'file' voice backend with a takes directory).",
                error_type="ConfigurationError",
            )
        takes_dir = self.job_dir / "takes"
        takes_dir.mkdir(parents=True, exist_ok=True)
        attribution = VOICE_ATTRIBUTIONS.get(engine.voice)
        if attribution:
            (takes_dir / "ATTRIBUTION.txt").write_text(attribution, encoding="utf-8")
        takes: list[Path] = []
        delivery_records: list[dict[str, Any]] = []
        total_scenes = len(scenes)
        for index, scene in enumerate(scenes, start=1):
            raw_segment = str(scene.get("narration_segment", ""))
            text = engine.preprocess_text(
                raw_segment,
                pronunciation_notes=pronunciation_notes,
                pronunciation_map=pronunciation_map,
            )
            if not text.strip():
                raise ProductionError(
                    "takes", f"Scene {index} narration_segment is empty.",
                    error_type="ContractError",
                )
            explicit_int = None
            if isinstance(delivery_intentions, list) and index - 1 < len(delivery_intentions):
                item = delivery_intentions[index - 1]
                if isinstance(item, dict):
                    explicit_int = item.get("intention") or item.get("delivery_intention")
                elif isinstance(item, str):
                    explicit_int = item
            delivery = infer_segment_delivery(
                index, total_scenes, raw_segment, explicit_intention=explicit_int
            )
            controls = delivery["tts_controls"]
            delivery_records.append(delivery)

            raw = takes_dir / f"take{index}_raw.wav"
            final = takes_dir / f"take{index}.wav"
            # Bounded retry (max 2 attempts) for transient Pocket TTS failure
            last_metrics = None
            for attempt in range(1, 3):
                last_metrics = engine.generate_wav(
                    text,
                    raw,
                    temperature=controls.get("temperature"),
                    eos_threshold=controls.get("eos_threshold"),
                    frames_after_eos=controls.get("frames_after_eos"),
                )
                if last_metrics.success and raw.is_file() and raw.stat().st_size > 0:
                    break
            if not last_metrics or not last_metrics.success:
                raise ProductionError(
                    "takes",
                    f"Pocket TTS failed on scene {index}: {getattr(last_metrics, 'error', 'unknown')}",
                    error_type="VoiceGenerationError",
                )
            engine.normalize_audio(
                raw,
                final,
                target_lufs=engine.target_lufs,
                true_peak=engine.true_peak_dbfs,
                speech_rate=engine.speech_rate,
                vocal_polish=True,
                tail_fade_ms=25,
            )
            qc = engine.quality_check(
                final,
                narration_text=text,
                min_duration=1.2,
                max_duration=HARD_DURATION_LIMIT_SECONDS,
            )
            if not qc.passed:
                raise ProductionError(
                    "takes",
                    f"Voice take {index} failed audio QC: "
                    + "; ".join(qc.issues),
                    error_type="VoiceQualityError",
                )
            if not keep_raw:
                raw.unlink(missing_ok=True)
            takes.append(final)
        return takes, delivery_records

    def _repair_takes_duration(
        self,
        scenes: list[dict],
        takes: list[Path],
        estimated_video: float,
        window_min: float,
        window_max: float,
    ) -> tuple[list[Path], list[float], float, dict[str, Any] | None]:
        """Bounded single-pass speech-rate adjustment using raw takes (never degrades voice)."""
        if self.voice_backend != "pocket_tts":
            return takes, [], estimated_video, None
        engine = self._audio_engine()
        takes_dir = self.job_dir / "takes"
        raws = [takes_dir / f"take{i}_raw.wav" for i in range(1, len(scenes) + 1)]
        if not all(r.is_file() and r.stat().st_size > 0 for r in raws):
            return takes, [], estimated_video, None
        target_mid = min((window_min + window_max) / 2.0, window_max - 4.0)
        cur_rate = float(engine.speech_rate or DEFAULT_SPEECH_RATE)
        # To shorten video (estimated_video > target_mid), increase speech_rate
        ratio = estimated_video / target_mid if target_mid > 0 else 1.0
        new_rate = round(max(0.86, min(1.14, cur_rate * ratio)), 3)
        if abs(new_rate - cur_rate) < 0.01:
            return takes, [], estimated_video, None
        self.log.info(
            "Bounded duration repair: estimated=%.1fs outside [%.0f, %.0f]s; "
            "re-normalizing takes at speech_rate=%.3f (was %.3f)",
            estimated_video, window_min, window_max, new_rate, cur_rate,
        )
        repaired_takes: list[Path] = []
        for idx, raw in enumerate(raws, start=1):
            final = takes_dir / f"take{idx}.wav"
            engine.normalize_audio(
                raw, final,
                target_lufs=engine.target_lufs,
                true_peak=engine.true_peak_dbfs,
                speech_rate=new_rate,
                vocal_polish=True,
                tail_fade_ms=25,
            )
            repaired_takes.append(final)
        durations = [self._probe_duration(p, engine.ffprobe_path) for p in repaired_takes]
        est_frames = sum(math.ceil(d * FPS_CONST) + 8 for d in durations)
        new_est = est_frames / FPS_CONST
        return repaired_takes, durations, new_est, {
            "attempted": True,
            "previous_estimated_seconds": round(estimated_video, 2),
            "repaired_estimated_seconds": round(new_est, 2),
            "previous_speech_rate": cur_rate,
            "repaired_speech_rate": new_rate,
        }

    # ------------------------------------------------------------------
    # Episode numbering
    # ------------------------------------------------------------------

    def _next_episode_number(self) -> int:
        try:
            existing = [p for p in self.jobs_root.iterdir() if p.is_dir()]
        except FileNotFoundError:
            existing = []
        return len(existing) + 1

    def _stage_passed_with_artifact(self, stage_key: str, artifact_name: str) -> dict[str, Any] | None:
        """If resuming, return persisted JSON artifact when stage already PASSED."""
        try:
            st = self._stage(stage_key)
        except KeyError:
            return None
        if st.get("state") != "PASSED":
            return None
        path = self.job_dir / artifact_name
        if not path.is_file() or path.stat().st_size == 0:
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _acquire_job_lock(self) -> Path:
        """Atomic per-job lockfile preventing accidental duplicate rendering across entrypoints."""
        lock = JobExecutionLock(
            self.job_dir,
            self.job_dir.name,
            entrypoint="ScreeningRoomPipeline",
        )
        try:
            return lock.acquire()
        except DuplicateJobExecutionError as exc:
            raise ProductionError(
                "intake",
                str(exc),
                error_type="DuplicateJobError",
            ) from exc

    # ------------------------------------------------------------------
    # Main run
    # ------------------------------------------------------------------

    def run(self, topic: str, pillar: str | None = None,
            job_id: str | None = None, resume: bool = False,
            script_source: str | None = None,
            manual_script: str | None = None) -> dict[str, Any]:
        topic = str(topic or "").strip()
        if not topic:
            raise ProductionError("intake", "A non-empty topic is required.",
                                  error_type="InputError")
        if len(topic) > 200:
            raise ProductionError("intake",
                                  "Topic must be 200 characters or fewer.",
                                  error_type="InputError")

        if script_source is not None:
            src_norm = str(script_source or "ai").strip().lower()
            if src_norm not in {"ai", "manual"}:
                raise ProductionError("intake", "script_source must be 'ai' or 'manual'.",
                                      error_type="InputError")
            self.script_source = src_norm
        if manual_script is not None:
            self.manual_script = str(manual_script).strip()

        policy = self._duration_policy()
        speech_rate_cfg = float((self.settings.get("audio") or {}).get("speech_rate", 0.92))

        if self.script_source == "manual" and not resume:
            if not (self.manual_script or "").strip():
                raise ProductionError(
                    "intake",
                    "Manual Script Mode requires a non-empty manual script.",
                    error_type="InputError",
                )
            pre_est = estimate_narration_duration_seconds(
                self.manual_script,
                speech_rate=speech_rate_cfg,
                scene_count=6,
                hard_limit_seconds=policy["hard_limit_seconds"],
            )
            if pre_est["exceeds_hard_limit"]:
                raise ProductionError(
                    "intake",
                    f"Manual script is estimated at {pre_est['estimated_video_seconds']:.1f}s "
                    f"({pre_est['word_count']} words), exceeding the mandatory "
                    f"{policy['hard_limit_seconds']:.0f}-second maximum video duration. "
                    "Please shorten or edit your script — TerraMind never modifies manual scripts automatically.",
                    error_type="ManualScriptDurationLimitError",
                    report=pre_est,
                )

        job_id = job_id or f"{utc_job_id()}_{slugify(topic)}"
        self.job_dir = self.jobs_root / job_id
        if resume:
            if not self.job_dir.is_dir():
                raise ProductionError("intake",
                                      f"Cannot resume missing job directory: {self.job_dir}",
                                      error_type="InputError")
            status_file = self.job_dir / "status.json"
            if status_file.is_file():
                self.status = json.loads(status_file.read_text(encoding="utf-8"))
                if self.status.get("status") == "VERIFIED" and (self.job_dir / "film.mp4").is_file():
                    raise ProductionError(
                        "intake",
                        "Job is already VERIFIED; refusing to overwrite a completed production artifact.",
                        error_type="VerifiedArtifactProtected",
                    )
                if self.status.get("script_source") == "manual":
                    self.script_source = "manual"
                    sc_file = self.job_dir / "04_script.json"
                    if sc_file.is_file() and not self.manual_script:
                        try:
                            sc_prev = json.loads(sc_file.read_text(encoding="utf-8"))
                            self.manual_script = str(sc_prev.get("script_text") or sc_prev.get("narration") or "").strip() or None
                        except ValueError:
                            pass
                prev_error = self.status.get("error") or {}
                # If the previous run failed DurationGate at 'takes', re-running
                # 'takes' alone would hit the same short/long script. Reset from
                # 'script' onward while preserving passed manager/scout/research/fact_check.
                if prev_error.get("type") == "DurationGate":
                    reset_keys = {"script", "storyboard", "voice_plan", "takes", "episode", "render", "qa", "qa_creative"}
                    for st in self.status.get("stages") or []:
                        if st.get("key") in reset_keys:
                            st["state"] = "PENDING"
                            st["detail"] = ""
                            st["started_at"] = None
                            st["ended_at"] = None
                            st["seconds"] = None
                elif prev_error.get("stage") in {"qa", "qa_creative"}:
                    reset_keys = {"episode", "render", "qa", "qa_creative"}
                    for st in self.status.get("stages") or []:
                        if st.get("key") in reset_keys:
                            st["state"] = "PENDING"
                            st["detail"] = ""
                            st["started_at"] = None
                            st["ended_at"] = None
                            st["seconds"] = None
                self.status["status"] = "RUNNING"
                self.status["error"] = None
                self._write_status()
            else:
                self._init_status(job_id, topic)
            hv_file = self.job_dir / "handoff_validation.json"
            if hv_file.is_file():
                try:
                    self._handoff_reports = list(
                        json.loads(hv_file.read_text(encoding="utf-8")).get("reports") or []
                    )
                except ValueError:
                    self._handoff_reports = []
            # Preserve prior LLM call provenance across resumed passes so
            # provenance.json and production_report.json stay accurate even if
            # all upstream LLM stages are reused from disk.
            self._prior_llm_metrics = None
            rep_file = self.job_dir / "production_report.json"
            if rep_file.is_file():
                try:
                    prev_rep = json.loads(rep_file.read_text(encoding="utf-8"))
                    if isinstance(prev_rep.get("llm_metrics"), dict):
                        self._prior_llm_metrics = prev_rep["llm_metrics"]
                except ValueError:
                    pass
            if not self._prior_llm_metrics:
                prov_file = self.job_dir / "provenance.json"
                if prov_file.is_file():
                    try:
                        prev_prov = json.loads(prov_file.read_text(encoding="utf-8"))
                        pllm = prev_prov.get("llm") or {}
                        if pllm.get("real_calls_made"):
                            self._prior_llm_metrics = {
                                "total_calls": int(pllm.get("real_calls_made") or 0),
                                "total_tokens": 0,
                                "avg_latency_ms": 0.0,
                                "providers_used": list(pllm.get("providers_used") or []),
                                "models_used": [pllm.get("model")] if pllm.get("model") else [],
                            }
                    except ValueError:
                        pass
        else:
            if self.job_dir.exists() and any(self.job_dir.iterdir()):
                raise ProductionError("intake",
                                      f"Job directory already exists: {self.job_dir}",
                                      error_type="InputError")
            self.job_dir.mkdir(parents=True, exist_ok=True)
            self._init_status(job_id, topic)

        lock_path = self._acquire_job_lock()

        seed_pillar = pillar or StudioDirector._infer_pillar(topic)

        log_path = self.root / "logs" / f"screening_{job_id}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
        job_logger = logging.getLogger(f"terramind.job.{job_id}")
        job_logger.setLevel(logging.INFO)
        job_logger.addHandler(handler)
        self.log = job_logger

        # LLM plumbing — identical selection logic to core/director.py.
        # Enable automatic multi-provider failover (Gemini -> Groq -> OpenAI -> Ollama) for live runs.
        if self.demo:
            self.llm = None
        else:
            llm_cfg = self.settings.get("llm", {})
            selection = resolve_llm_selection(llm_cfg)
            self.llm = OllamaClient(llm_cfg.get("ollama", llm_cfg)) if selection["provider"] == "ollama" \
                else HybridLLMClient(llm_cfg)
            if selection["provider"] != "ollama":
                setattr(self.llm, "multi_provider_failover", True)
                from core.provider_manager import get_provider_manager
                _order = list(get_provider_manager().provider_order)
                self.status.setdefault("mode", {})["multi_provider_failover"] = True
                self.status["mode"]["provider_order"] = _order
                self.status["mode"]["llm"] = f"hybrid/{selection['active_provider']} (auto-failover: {' -> '.join(_order)})"
                self._write_status()

        team = {
            "manager": StudioManager(self.llm, self.demo),
            "scout": TrendScout(self.llm, self.demo),
            "researcher": Researcher(self.llm, self.demo),
            "fact_checker": FactChecker(self.llm, self.demo),
            "story_architect": StoryArchitect(self.llm, self.demo),
            "scriptwriter": Scriptwriter(self.llm, self.demo),
            "creative_director": CreativeDirector(self.llm, self.demo),
            "voice_director": VoiceDirector(self.llm, self.demo),
        }
        story_profile = classify_story_request(topic) if seed_pillar == "story" else None

        is_manual_mode = self.script_source == "manual"
        base_payload = {
            "studio_name": self.settings.get("studio_name", "TerraMind AI Content Factory"),
            "topic": topic,
            "pillar": seed_pillar,
            "script_source": self.script_source,
            "manual_script_mode": is_manual_mode,
            "target_duration_seconds": policy["target_seconds"],
            "target_duration_min_seconds": policy["min_seconds"],
            "target_duration_max_seconds": policy["max_seconds"],
            "hard_duration_limit_seconds": policy["hard_limit_seconds"],
            "speech_rate": float((self.settings.get("audio") or {}).get("speech_rate", DEFAULT_SPEECH_RATE)),
            "target_words": {
                "min": policy["words_min"],
                "max": policy["words_max"],
            },
            "content_pillars": self.settings.get("content_pillars", []),
            "visual_style": self.settings.get("visual_style", "cinematic_scientific_motion"),
        }

        evidence_recovery_record: dict[str, Any] | None = None
        started = time.perf_counter()
        try:
            # --- 00 Studio Director -----------------------------------
            manager = self._stage_passed_with_artifact("manager", "00_studio_brief.json") if resume else None
            if manager is None:
                self._stage_state("manager", "RUNNING")
                manager, detail = self._execute_agent(
                    "manager", team["manager"], base_payload, "00_studio_brief.json")
                manager = _lock_manager_brief(manager, topic)
                write_json(self.job_dir / "00_studio_brief.json", manager)
                self._stage_state("manager", "PASSED", detail)

            # --- 01 Trend Scout (topic intake; topic stays locked) ------
            scout = self._stage_passed_with_artifact("scout", "01_idea.json") if resume else None
            if scout is None:
                self._stage_state("scout", "RUNNING")
                scout, detail = self._execute_agent(
                    "scout", team["scout"],
                    {**base_payload, "studio_brief": manager}, "01_idea.json")
                scout["topic"] = topic  # the user's topic is never replaced
                write_json(self.job_dir / "01_idea.json", scout)
                self._stage_state("scout", "PASSED", detail)

            # --- 02 Researcher ------------------------------------------
            research = self._stage_passed_with_artifact("research", "02_research.json") if resume else None
            if is_manual_mode:
                if research is None:
                    self._stage_state("research", "RUNNING")
                    research = {
                        "topic": topic,
                        "pillar": seed_pillar,
                        "research_question": topic,
                        "script_source": "manual",
                        "visual_context_only": True,
                        "editorial_review_status": "skipped_manual_input",
                        "source_status": "manual_script_visual_context_only",
                        "scholarly_search_status": "SKIPPED_MANUAL_INPUT",
                        "scholarly_sources": [],
                        "key_claims": [],
                        "note": (
                            "Editorial research and claim verification were skipped because the user "
                            "supplied a manual script. Visual context is preserved for Creative Director "
                            "without modifying any manual script text."
                        ),
                        "created_at": _now(),
                    }
                    res_path = self.job_dir / "02_research.json"
                    write_json(res_path, research)
                    self._add_artifact("02_research", res_path)
                    self._stage_state(
                        "research", "SKIPPED",
                        "skipped_manual_input — visual context only (manual script untouched)",
                    )
            elif research is None:
                self._stage_state("research", "RUNNING")
                research, detail = self._execute_agent(
                    "research", team["researcher"],
                    {**base_payload, "idea": scout}, "02_research.json")
                warn_codes = [w.get("code") for w in (research.get("warning_details") or []) if isinstance(w, dict)]
                if warn_codes:
                    detail += f" — warnings: {', '.join(warn_codes[:3])}"
                self._stage_state("research", "PASSED", detail)

            # --- 03 Fact Checker + Separated Evidence Gate + Bounded Recovery ---
            if is_manual_mode:
                verdict = "SKIPPED_MANUAL_INPUT"
                gate = {
                    "evidence_gate_status": "SKIPPED_MANUAL_INPUT",
                    "evidence_gate_passed": True,
                    "publication_approval_status": "PENDING_HUMAN_REVIEW",
                    "failure_category": FAILURE_NONE,
                    "affected_claims": [],
                    "missing_evidence": [],
                    "recommended_recovery_action": "",
                    "total_claims": 0,
                    "usable_claim_count": 0,
                    "verified_count": 0,
                    "partially_verified_count": 0,
                    "unresolved_count": 0,
                    "contradicted_count": 0,
                    "scholarly_source_count": 0,
                }
                fact_check = {
                    "verdict": verdict,
                    "script_source": "manual",
                    "editorial_review_status": "skipped_manual_input",
                    "fact_check_skipped": True,
                    "source_review_required": False,
                    "safe_wording": [],
                    "claims_that_must_not_be_used": [],
                    "claim_assessments": [],
                    "evidence_assessments": [],
                    "issues": [],
                    "note": (
                        "Editorial fact-checking was bypassed because the user provided a manual script. "
                        "Technical QA, <=90s duration enforcement, asset provenance, and human approval remain mandatory."
                    ),
                    "created_at": _now(),
                }
                fc_path = self.job_dir / "03_fact_check.json"
                write_json(fc_path, fact_check)
                self._add_artifact("03_fact_check", fc_path)
                self._stage_state(
                    "fact_check", "SKIPPED",
                    "skipped_manual_input — editorial fact-checking bypassed for manual script",
                )
            else:
                fact_check = self._stage_passed_with_artifact("fact_check", "03_fact_check.json") if resume else None
                fact_check_detail = ""
                if fact_check is None:
                    self._stage_state("fact_check", "RUNNING")
                    fact_check, fact_check_detail = self._execute_agent(
                        "fact_check", team["fact_checker"], {
                            "idea": scout,
                            "research": research,
                            "source_policy": "Never claim sources have been opened unless verified.",
                        }, "03_fact_check.json")

                verdict = fact_check.get("verdict")
                gate = evaluate_evidence_gate(research, fact_check)

            # Bounded automatic research recovery when evidence is insufficient
            # (non-demo AI-script runs only — never weakens factual verification or fabricates evidence!).
            if not is_manual_mode and not self.demo and gate["evidence_gate_status"] == GATE_INSUFFICIENT_EVIDENCE:
                # Preserve original pre-recovery artifacts for full audit provenance
                orig_res_path = self.job_dir / "02_research_original.json"
                orig_fc_path = self.job_dir / "03_fact_check_original.json"
                if not orig_res_path.is_file():
                    write_json(orig_res_path, research)
                if not orig_fc_path.is_file():
                    write_json(orig_fc_path, fact_check)

                attempts_log: list[dict[str, Any]] = [
                    {
                        "attempt": 1,
                        "action": "EVIDENCE_DIAGNOSIS",
                        "evidence_gate_status": gate["evidence_gate_status"],
                        "failure_category": gate["failure_category"],
                        "usable_claim_count": gate["usable_claim_count"],
                        "unresolved_count": gate["unresolved_count"],
                        "missing_evidence": list(gate["missing_evidence"]),
                        "affected_claims": list(gate["affected_claims"]),
                    }
                ]
                self.log.warning(
                    "Evidence gate INSUFFICIENT_EVIDENCE (%s); starting bounded targeted recovery.",
                    gate["failure_category"],
                )

                # Attempt 2: Targeted domain-mechanism scholarly retrieval + Fact Checker
                cumulative_sources_retrieved = len(research.get("scholarly_sources") or [])
                for rec_attempt in (2, 3):
                    if gate["evidence_gate_passed"]:
                        break
                    narrowed = None
                    if rec_attempt == 3:
                        d_terms = list((research.get("topic_profile") or {}).get("domain_concept_terms") or [])
                        if d_terms:
                            narrowed = f"{topic} ({', '.join(d_terms[:3])})"
                        else:
                            narrowed = topic
                    self._stage_state(
                        "research", "RUNNING",
                        f"bounded evidence recovery attempt {rec_attempt} "
                        f"({'targeted mechanism retrieval' if rec_attempt == 2 else 'scope refinement'})",
                    )
                    try:
                        recovered_research = team["researcher"].run_targeted_recovery(
                            {**base_payload, "idea": scout},
                            gate,
                            existing_research=research,
                            attempt=rec_attempt,
                            narrowed_angle=narrowed,
                        )
                        if isinstance(recovered_research, dict) and recovered_research:
                            research = recovered_research
                            dedup_cnt = len(research.get("scholarly_sources") or [])
                            cumulative_sources_retrieved += dedup_cnt
                            write_json(self.job_dir / "02_research.json", research)
                            self._stage_state(
                                "research", "PASSED",
                                f"targeted recovery attempt {rec_attempt}: "
                                f"{dedup_cnt} deduplicated source(s) "
                                f"({cumulative_sources_retrieved} cumulative across recovery)",
                            )
                    except Exception as exc:
                        attempts_log.append({
                            "attempt": rec_attempt,
                            "action": "TARGETED_RESEARCH_RECOVERY" if rec_attempt == 2 else "CLAIM_SCOPE_REFINEMENT",
                            "error": str(exc),
                        })
                        self.log.warning("Evidence recovery attempt %d researcher error: %s", rec_attempt, exc)
                        continue

                    self._stage_state(
                        "fact_check", "RUNNING",
                        f"re-verifying recovered evidence (attempt {rec_attempt})",
                    )
                    fact_check, fact_check_detail = self._execute_agent(
                        "fact_check", team["fact_checker"], {
                            "idea": scout,
                            "research": research,
                            "source_policy": "Never claim sources have been opened unless verified.",
                        }, "03_fact_check.json")
                    verdict = fact_check.get("verdict")
                    gate = evaluate_evidence_gate(research, fact_check)
                    attempts_log.append({
                        "attempt": rec_attempt,
                        "action": "TARGETED_RESEARCH_RECOVERY" if rec_attempt == 2 else "CLAIM_SCOPE_REFINEMENT",
                        "narrowed_angle": narrowed,
                        "scholarly_source_count": gate["scholarly_source_count"],
                        "usable_claim_count": gate["usable_claim_count"],
                        "verified_count": gate["verified_count"],
                        "partially_verified_count": gate["partially_verified_count"],
                        "unresolved_count": gate["unresolved_count"],
                        "evidence_gate_status": gate["evidence_gate_status"],
                        "publication_approval_status": gate["publication_approval_status"],
                        "fact_checker_verdict": verdict,
                    })

                evidence_recovery_record = {
                    "triggered": True,
                    "initial_failure_category": attempts_log[0]["failure_category"],
                    "final_evidence_gate_status": gate["evidence_gate_status"],
                    "final_publication_approval_status": gate["publication_approval_status"],
                    "recovered": bool(gate["evidence_gate_passed"]),
                    "deduplicated_source_count": len(research.get("scholarly_sources") or []),
                    "cumulative_source_count": cumulative_sources_retrieved,
                    "attempts": attempts_log,
                    "original_research_snapshot": orig_res_path.name,
                    "original_fact_check_snapshot": orig_fc_path.name,
                }
                rec_path = self.job_dir / "evidence_recovery.json"
                write_json(rec_path, evidence_recovery_record)
                self._add_artifact("evidence_recovery", rec_path)

            # Enforce separated Fact Checker evidence gate honestly (AI Script Mode only)
            if not is_manual_mode:
                if verdict == "NEEDS_REVISION" or (not self.demo and gate["evidence_gate_status"] == GATE_CONTRADICTED_BLOCKED):
                    raise ProductionError(
                        "fact_check",
                        "Quality Gate blocked production: Fact Checker rejected or "
                        "contradicted claim(s) (requires revision). Review 03_fact_check.json.",
                        error_type="QualityGate",
                        report={
                            **fact_check,
                            "failure_category": gate["failure_category"],
                            "affected_claims": gate["affected_claims"],
                            "missing_evidence": gate["missing_evidence"],
                            "recommended_recovery_action": gate["recommended_recovery_action"],
                            "evidence_gate_status": gate["evidence_gate_status"],
                            "publication_approval_status": gate["publication_approval_status"],
                        },
                    )
                if verdict not in {"PASS_WITH_SOURCES", "NEEDS_HUMAN_SOURCE_REVIEW"}:
                    raise ProductionError(
                        "fact_check",
                        f"Quality Gate blocked production: unrecognized fact-check "
                        f"verdict: {verdict!r}",
                        error_type="QualityGate", report=fact_check,
                    )
                if not self.demo and not gate["evidence_gate_passed"]:
                    # Non-historical story modes (original_drama, folk_tale, myth_legend, parable, fable)
                    # are governed by Story QA epistemic honesty instead of requiring modern empirical DOIs.
                    allow_creative_story_gate = (
                        seed_pillar == "story"
                        and story_profile is not None
                        and not story_profile.get("requires_historical_citations", True)
                    )
                    if not allow_creative_story_gate:
                        raise ProductionError(
                            "fact_check",
                            f"Insufficient verified evidence ({gate['failure_category']}): "
                            f"0 of {gate['total_claims']} claim(s) verified after bounded recovery. "
                            + " ".join(gate["missing_evidence"]),
                            error_type="INSUFFICIENT_EVIDENCE",
                            report={
                                **fact_check,
                                "failure_category": gate["failure_category"],
                                "affected_claims": gate["affected_claims"],
                                "missing_evidence": gate["missing_evidence"],
                                "recommended_recovery_action": gate["recommended_recovery_action"],
                                "evidence_gate_status": gate["evidence_gate_status"],
                                "publication_approval_status": gate["publication_approval_status"],
                                "evidence_recovery": evidence_recovery_record,
                            },
                        )
                if self._stage("fact_check").get("state") != "PASSED" or evidence_recovery_record is not None:
                    fc_summary = fact_check_detail or str(verdict)
                    if verdict == "NEEDS_HUMAN_SOURCE_REVIEW":
                        fc_summary += (
                            f" — evidence_gate={gate['evidence_gate_status']}, "
                            f"publication={gate['publication_approval_status']} "
                            "(human source review required before publication)"
                        )
                    self._stage_state("fact_check", "PASSED", fc_summary)

            # --- 04a Story Engine Blueprint (when pillar == 'story') ---
            story_blueprint: dict[str, Any] | None = None
            if seed_pillar == "story":
                bp_path = self.job_dir / "04a_story_blueprint.json"
                if resume and bp_path.is_file():
                    story_blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
                else:
                    story_blueprint = team["story_architect"].execute({
                        **base_payload,
                        "idea": scout,
                        "research": research,
                        "fact_check": fact_check,
                    })
                    write_json(bp_path, story_blueprint)
                self._add_artifact("04a_story_blueprint", bp_path)

            # --- 04 Scriptwriter (AI mode) OR Verbatim Manual Script Lock ---
            script = self._stage_passed_with_artifact("script", "04_script.json") if resume else None
            if is_manual_mode:
                if script is None:
                    self._stage_state("script", "RUNNING")
                    manual_text = str(self.manual_script or "").strip()
                    measured_words = word_count(manual_text)
                    w_min = int(policy["words_min"])
                    w_max = int(policy["words_max"])
                    speech_rate = float((self.settings.get("audio") or {}).get("speech_rate", 0.92))
                    dur_est = estimate_narration_duration_seconds(
                        manual_text,
                        speech_rate=speech_rate,
                        scene_count=6,
                        hard_limit_seconds=policy["hard_limit_seconds"],
                    )
                    est_video_s = float(dur_est["estimated_video_seconds"])
                    segments = build_script_segments(
                        manual_text,
                        target_duration_seconds=policy["target_seconds"],
                        scene_count=6,
                    )
                    first_sentence = segments[0]["text"] if segments else manual_text[:140]
                    last_sentence = segments[-1]["text"] if segments else manual_text[-140:]
                    script_created_at = _now()
                    script = {
                        "title": topic,
                        "central_question": topic,
                        "target_audience": "curious_general_audience",
                        "narrative_angle": "user-authored manual script (verbatim source of truth)",
                        "hook": first_sentence,
                        "narration": manual_text,
                        "closing_line": last_sentence,
                        "script_source": "manual",
                        "script_text": manual_text,
                        "script_version": 1,
                        "created_at": script_created_at,
                        "word_count": measured_words,
                        "measured_word_count": measured_words,
                        "target_word_range": [w_min, w_max],
                        "word_count_in_range": (w_min <= measured_words <= w_max),
                        "estimated_duration": est_video_s,
                        "estimated_duration_seconds": est_video_s,
                        "duration_target_seconds": policy["target_seconds"],
                        "hard_duration_limit_seconds": policy["hard_limit_seconds"],
                        "duration_estimate": dur_est,
                        "editorial_review_status": "skipped_manual_input",
                        "scriptwriter_bypassed": True,
                        "segments": segments,
                        "delivery_intentions": [
                            {
                                "segment_number": seg["segment_number"],
                                "role": seg["role"],
                                "intention": seg["delivery_intention"],
                                "tts_controls": seg["tts_controls"],
                            }
                            for seg in segments
                        ],
                        "readability_report": evaluate_readability(manual_text, title=topic, hook=first_sentence),
                        "pronunciation_notes": [],
                        "evidence_references": [],
                        "source_review_required": False,
                        "publication_ready": False,
                    }
                    sc_path = self.job_dir / "04_script.json"
                    write_json(sc_path, script)
                    self._add_artifact("04_script", sc_path)
                    narration_path = self.job_dir / "narration.txt"
                    narration_path.write_text(manual_text + "\n", encoding="utf-8")
                    self._add_artifact("narration", narration_path)
                    self.status["editorial_review_status"] = "skipped_manual_input"
                    self._stage_state(
                        "script", "PASSED",
                        f"manual script locked verbatim (Scriptwriter bypassed) — "
                        f"{measured_words} words (~{est_video_s:.1f}s est.)",
                    )
            elif script is None:
                self._stage_state("script", "RUNNING")
                script_payload = {
                    **base_payload,
                    "idea": scout,
                    "research": research,
                    "fact_check": fact_check,
                    "safe_wording": fact_check.get("safe_wording", []),
                    "must_avoid": fact_check.get("claims_that_must_not_be_used", []),
                    **({"story_blueprint": story_blueprint} if story_blueprint else {}),
                }
                script, detail = self._execute_agent(
                    "script", team["scriptwriter"], script_payload, "04_script.json")
                script_text = str(script.get("narration", "")).strip()
                measured_words = word_count(script_text)
                w_min = int(policy["words_min"])
                w_max = int(policy["words_max"])
                speech_rate = float((self.settings.get("audio") or {}).get("speech_rate", 0.92))
                dur_est = estimate_narration_duration_seconds(
                    script_text,
                    speech_rate=speech_rate,
                    scene_count=6,
                    hard_limit_seconds=policy["hard_limit_seconds"],
                )
                est_video_s = float(dur_est["estimated_video_seconds"])
                # Bounded intelligent narrative pacing & cliché revision (up to 2 attempts,
                # never blind truncation!): ensures estimated spoken video lands inside
                # [min_s, max_s] under the hard 90.00s cap with zero generic clichés.
                for rev_idx in range(1, 3):
                    read_rep = script.get("readability_report") if isinstance(script.get("readability_report"), dict) else {}
                    has_cliche = bool(read_rep.get("cliche_opening_detected"))
                    too_short = measured_words < max(185, w_min - 15) or est_video_s < policy["window_min_seconds"] + 2.0
                    too_long = measured_words > (w_max + 20) or est_video_s > policy["max_seconds"]
                    if self.demo or not (too_short or too_long or has_cliche):
                        break
                    self.log.warning(
                        "Script estimate %.1fs (%d words, cliche=%s) outside target [%.0f, %.0f]s / [%d, %d] words; "
                        "attempting bounded revision #%d.",
                        est_video_s, measured_words, has_cliche, policy["min_seconds"], policy["max_seconds"], w_min, w_max, rev_idx,
                    )
                    cliche_note = (
                        " Remove every generic cliché phrase ('Have you ever...', 'Did you know...', 'In this video...'). "
                        "Drop straight into a vivid sensory scene or observation."
                        if has_cliche else ""
                    )
                    if too_short:
                        direction = (
                            f"Your previous draft had only {measured_words} words (~{est_video_s:.0f}s), which is too short "
                            f"for the {policy['min_seconds']:.0f}-{policy['max_seconds']:.0f}s target (hard max {policy['hard_limit_seconds']:.0f}s). "
                            f"Write a richer, crystal-clear general-audience narration of {w_min + 10}-{w_max - 5} words: "
                            f"6 flowing conversational beats (~36-40 words each: vivid sensory opening, the puzzle, "
                            f"how the physical mechanism works step by step with a relatable everyday analogy, "
                            f"the 'aha' reveal, real-world everyday connection, and a memorable closing line).{cliche_note} "
                            f"Keep every factual claim strictly grounded in the research and fact-check."
                        )
                    elif too_long:
                        direction = (
                            f"Your previous draft had {measured_words} words (~{est_video_s:.0f}s), which risks exceeding "
                            f"the strict {policy['hard_limit_seconds']:.0f}-second maximum. Compress it intelligently to "
                            f"{w_min + 5}-{w_max - 10} words (~{policy['target_seconds']:.0f}s spoken) by tightening phrasing "
                            f"and cutting filler — preserve the vivid opening, core mechanism, exact required safe_wording, "
                            f"and complete satisfying closing line (never cut off mid-thought).{cliche_note}"
                        )
                    else:
                        direction = (
                            f"Keep the strong {measured_words}-word pacing (~{est_video_s:.0f}s), but rewrite the opening "
                            f"to remove cliché phrasing ('Have you ever...', 'In this video...', 'Did you know...') and "
                            f"start directly with a vivid, concrete real-world observation.{cliche_note}"
                        )
                    rev_payload = {
                        **script_payload,
                        "validation_feedback": direction,
                        "previous_output": script,
                    }
                    try:
                        cand_script, cand_detail = self._execute_agent(
                            "script", team["scriptwriter"], rev_payload, "04_script.json"
                        )
                        cand_text = str(cand_script.get("narration", "")).strip()
                        cand_words = word_count(cand_text)
                        cand_est = estimate_narration_duration_seconds(
                            cand_text,
                            speech_rate=speech_rate,
                            scene_count=6,
                            hard_limit_seconds=policy["hard_limit_seconds"],
                        )
                        cand_cliche = bool((cand_script.get("readability_report") or {}).get("cliche_opening_detected"))
                        target_sec = float(policy["target_seconds"])
                        cand_better = (
                            abs(cand_est["estimated_video_seconds"] - target_sec) < abs(est_video_s - target_sec)
                            or (has_cliche and not cand_cliche and abs(cand_est["estimated_video_seconds"] - target_sec) <= abs(est_video_s - target_sec) + 6.0)
                        )
                        if cand_better:
                            script, script_text, measured_words, dur_est = cand_script, cand_text, cand_words, cand_est
                            est_video_s = float(dur_est["estimated_video_seconds"])
                            detail = f"{cand_detail} (paced to ~{est_video_s:.1f}s)"
                    except Exception as exc:
                        self.log.warning("Bounded script duration revision #%d failed: %s", rev_idx, exc)
                        break
                script["script_source"] = "ai"
                script["script_text"] = script_text
                script.setdefault("script_version", 1)
                script.setdefault("created_at", _now())
                script["word_count"] = measured_words
                script["measured_word_count"] = measured_words
                script["target_word_range"] = [w_min, w_max]
                script["word_count_in_range"] = (w_min <= measured_words <= w_max)
                script["estimated_duration"] = est_video_s
                script["estimated_duration_seconds"] = est_video_s
                script["duration_estimate"] = dur_est
                script["editorial_review_status"] = "completed"
                self.status["editorial_review_status"] = "completed"
                write_json(self.job_dir / "04_script.json", script)
                narration_path = self.job_dir / "narration.txt"
                narration_path.write_text(script_text + "\n", encoding="utf-8")
                self._add_artifact("narration", narration_path)
                detail += f" — {measured_words} words (~{est_video_s:.1f}s est.)"
                if not script["word_count_in_range"]:
                    detail += " (OUTSIDE target word range — review before render)"
                self._stage_state("script", "PASSED", detail)

            if seed_pillar == "story" and story_blueprint is not None and not is_manual_mode:
                story_qa = evaluate_story_qa(story_blueprint, script=script, research=research)
                sqa_path = self.job_dir / "story_qa.json"
                write_json(sqa_path, story_qa)
                self._add_artifact("story_qa", sqa_path)
                if not self.demo and not story_qa.get("passed"):
                    raise ProductionError(
                        "script",
                        "Story QA blocked production due to epistemic or narrative structure failure.",
                        error_type="QualityGate",
                        report=story_qa,
                    )

            if not is_manual_mode:
                post_fc = verify_script_against_dossier(
                    script,
                    research,
                    fact_check,
                    pillar=seed_pillar,
                    story_blueprint=story_blueprint,
                )
                pfc_path = self.job_dir / "04b_post_script_fact_check.json"
                write_json(pfc_path, post_fc)
                self._add_artifact("04b_post_script_fact_check", pfc_path)
                if not self.demo and not post_fc.get("passed"):
                    raise ProductionError(
                        "script",
                        "Post-Script Fact-Check QA blocked production due to contradicted or ungrounded script claims.",
                        error_type="QualityGate",
                        report=post_fc,
                    )

            # --- 05 Creative Director (storyboard) ------------------------
            storyboard_payload = {
                "idea": scout,
                "script": script,
                **({"story_blueprint": story_blueprint} if story_blueprint else {}),
                "target_duration_seconds": policy["target_seconds"],
                "target_duration_min_seconds": policy["min_seconds"],
                "target_duration_max_seconds": policy["max_seconds"],
                "hard_duration_limit_seconds": policy["hard_limit_seconds"],
                "visual_style": self.settings.get("visual_style", "cinematic_scientific_motion"),
            }
            storyboard = self._stage_passed_with_artifact("storyboard", "05_storyboard.json") if resume else None
            if storyboard is None:
                self._stage_state("storyboard", "RUNNING")
                storyboard, detail = self._execute_agent(
                    "storyboard", team["creative_director"], storyboard_payload, "05_storyboard.json")
                scenes = storyboard.get("scenes") or []
                if not scenes:
                    raise ProductionError(
                        "storyboard", "Storyboard contains no scenes.",
                        error_type="ContractError",
                    )
                detail += f" — {len(scenes)} scenes"
                self._stage_state("storyboard", "PASSED", detail)
            else:
                scenes = storyboard.get("scenes") or []

            # --- 07 Voice Director (spoken text) ---------------------------
            voice = self._stage_passed_with_artifact("voice_plan", "07_voice_plan.json") if resume else None
            if voice is None:
                self._stage_state("voice_plan", "RUNNING")
                voice, detail = self._execute_agent(
                    "voice", team["voice_director"], {
                        "script": script,
                        "target_duration_seconds": policy["target_seconds"],
                        "target_duration_min_seconds": policy["min_seconds"],
                        "target_duration_max_seconds": policy["max_seconds"],
                    }, "07_voice_plan.json")
                self._stage_state("voice_plan", "PASSED", detail)

            # --- Voice takes (one measured take per scene) -----------------
            engine = self._audio_engine()
            window_min, window_max = self._delivery_window()
            reused_takes = False
            narration_qa: dict[str, Any] | None = None
            delivery_records: list[dict[str, Any]] = []
            if resume and self._stage("takes").get("state") == "PASSED":
                existing = [self.job_dir / "takes" / f"take{i}.wav" for i in range(1, len(scenes) + 1)]
                if all(p.is_file() and p.stat().st_size > 0 for p in existing):
                    takes = existing
                    durations = [self._probe_duration(p, engine.ffprobe_path) for p in takes]
                    est_check = sum(math.ceil(d * FPS_CONST) + 8 for d in durations) / FPS_CONST
                    if window_min <= est_check < window_max:
                        reused_takes = True

            if not reused_takes:
                self._stage_state("takes", "RUNNING")
                # Never feed raw LLM hyphenated syllable guesses (e.g. 'shimmering: shiz-mur-ing')
                # into Pocket TTS — neural English TTS articulates standard English words cleanly,
                # while TextPreprocessor deterministically expands scientific units/formulas/symbols.
                delivery_plan = voice.get("segment_delivery_plan") or script.get("delivery_intentions")

                if self.voice_backend == "file":
                    takes = self._collect_takes_file_backend(scenes, self.takes_dir)
                else:
                    takes, delivery_records = self._generate_takes_tts(
                        scenes,
                        keep_raw=True,
                        pronunciation_notes=None,
                        pronunciation_map=None,
                        delivery_intentions=delivery_plan,
                    )

                durations = [self._probe_duration(p, engine.ffprobe_path) for p in takes]
                if any(d <= 0 for d in durations):
                    raise ProductionError(
                        "takes", "A voice take has zero measured duration.",
                        error_type="VoiceQualityError",
                    )
                # Renderer framing: frames_i = ceil(pcm_bytes/4000)+8 with
                # pcm_bytes = duration*48000*2 -> ceil(duration*24)+8.
                estimated_frames = sum(math.ceil(d * FPS_CONST) + 8 for d in durations)
                estimated_video = estimated_frames / FPS_CONST
                duration_repair = None
                if not (window_min <= estimated_video < window_max):
                    takes, rep_durations, rep_est, duration_repair = self._repair_takes_duration(
                        scenes, takes, estimated_video, window_min, window_max
                    )
                    if duration_repair and rep_durations:
                        durations = rep_durations
                        estimated_video = rep_est

                # If STILL outside [window_min, window_max) after gentle speech-rate repair,
                # perform 1 bounded intelligent script revision (AI Script Mode ONLY!
                # Manual Script Mode NEVER automatically modifies user script text!).
                if (
                    not is_manual_mode
                    and not self.demo
                    and self.voice_backend == "pocket_tts"
                    and (estimated_video >= window_max or estimated_video < window_min)
                ):
                    over_cap = estimated_video >= window_max
                    self.log.warning(
                        "Measured narration %.2fs still %s delivery window [%.1f, <%.1f)s after speech-rate repair; "
                        "performing bounded intelligent script %s + re-synthesis.",
                        estimated_video,
                        "reaches/exceeds" if over_cap else "falls below",
                        window_min,
                        window_max,
                        "compression" if over_cap else "expansion",
                    )
                    cur_wc = word_count(str(script.get("narration") or ""))
                    scale_words = max(
                        int(policy.get("words_min", TARGET_WORDS_MIN)) - 15,
                        min(
                            int(policy.get("words_max", TARGET_WORDS_MAX)) + 5,
                            int(cur_wc * (policy["target_seconds"] / max(1.0, estimated_video)) * (0.95 if over_cap else 1.04)),
                        ),
                    )
                    fb_msg = (
                        f"Measured Pocket TTS audio was {estimated_video:.1f}s, reaching/exceeding the strict "
                        f"under-{policy['hard_limit_seconds']:.0f}s ceiling. Intelligently compress the narration "
                        f"to ~{scale_words} words (~{policy['target_seconds']:.0f}s spoken) while preserving "
                        f"the hook, core physical mechanism, verbatim required safe_wording, and complete closing."
                        if over_cap else
                        f"Measured Pocket TTS audio was only {estimated_video:.1f}s, shorter than the "
                        f"{policy['min_seconds']:.0f}-{policy['max_seconds']:.0f}s target (strictly < {policy['hard_limit_seconds']:.0f}s). "
                        f"Expand the narration thoughtfully to {scale_words}-{min(int(policy.get('words_max', TARGET_WORDS_MAX)) + 5, scale_words + 18)} words "
                        f"(~{policy['target_seconds']:.0f}s spoken) by adding vivid everyday analogies and clearer "
                        f"step-by-step physical explanation for a curious general viewer — NO clichés ('Have you ever...', 'In this video...'), "
                        f"and keep every claim strictly grounded in the research and fact-check."
                    )
                    comp_payload = {
                        **base_payload,
                        "idea": scout,
                        "research": research,
                        "fact_check": fact_check,
                        "safe_wording": fact_check.get("safe_wording", []),
                        "must_avoid": fact_check.get("claims_that_must_not_be_used", []),
                        "previous_output": script,
                        "validation_feedback": fb_msg,
                    }
                    try:
                        comp_script, _ = self._execute_agent(
                            "script", team["scriptwriter"], comp_payload, "04_script.json"
                        )
                        script = comp_script
                        write_json(self.job_dir / "04_script.json", script)
                        (self.job_dir / "narration.txt").write_text(
                            str(script.get("narration") or "").strip() + "\n", encoding="utf-8"
                        )
                        storyboard = CreativeDirector._preserve_script_narration(storyboard, {"script": script})
                        scenes = storyboard.get("scenes") or scenes
                        write_json(self.job_dir / "05_storyboard.json", storyboard)
                        voice = VoiceDirector._preserve_script_narration(voice, {"script": script})
                        takes, delivery_records = self._generate_takes_tts(
                            scenes,
                            keep_raw=True,
                            pronunciation_notes=None,
                            pronunciation_map=None,
                            delivery_intentions=voice.get("segment_delivery_plan"),
                        )
                        durations = [self._probe_duration(p, engine.ffprobe_path) for p in takes]
                        estimated_video = sum(math.ceil(d * FPS_CONST) + 8 for d in durations) / FPS_CONST
                        if not (window_min <= estimated_video < window_max):
                            takes, rep_d2, rep_e2, _ = self._repair_takes_duration(
                                scenes, takes, estimated_video, window_min, window_max
                            )
                            if rep_d2:
                                durations = rep_d2
                                estimated_video = rep_e2
                        duration_repair = {
                            "attempted": True,
                            "method": (
                                "intelligent_script_compression_and_resynthesis"
                                if over_cap else
                                "intelligent_script_expansion_and_resynthesis"
                            ),
                            "repaired_estimated_seconds": round(estimated_video, 2),
                        }
                    except Exception as exc:
                        self.log.warning("Intelligent script pacing pass failed: %s", exc)

                # Clean up raw intermediate takes now that final takes are finalized
                for raw_file in (self.job_dir / "takes").glob("take*_raw.wav"):
                    raw_file.unlink(missing_ok=True)
                if not (window_min <= estimated_video <= window_max):
                    manual_hint = (
                        " Your manual script was NOT altered automatically; please shorten or edit your script and retry."
                        if is_manual_mode
                        else " Adjust the script length or speech rate; nothing was rendered."
                    )
                    raise ProductionError(
                        "takes",
                        f"Narration totals {sum(durations):.1f}s of audio "
                        f"(~{estimated_video:.1f}s video with breaths), outside the "
                        f"delivery window [{window_min:.0f}, {window_max:.0f}]s "
                        f"(ceiling <= {policy['hard_limit_seconds']:.0f}s)."
                        f"{manual_hint}",
                        error_type="DurationGate",
                    )
                for take in takes:
                    self._add_artifact(take.stem, take)

                # Run narration audio quality audit across all takes
                if self.voice_backend == "pocket_tts":
                    try:
                        narration_qa = engine.audit_narration_takes(
                            takes,
                            [str(sc.get("narration_segment") or "") for sc in scenes],
                            delivery_records=delivery_records,
                            hard_limit_seconds=policy["hard_limit_seconds"],
                        )
                        nar_qa_path = self.job_dir / "narration_qa.json"
                        write_json(nar_qa_path, narration_qa)
                        self._add_artifact("narration_qa", nar_qa_path)
                    except Exception as exc:
                        self.log.warning("Narration take audit failed softly: %s", exc)

                voice["tts_backend"] = self.voice_backend
                if duration_repair:
                    voice["duration_repair"] = duration_repair
                voice["takes"] = [
                    {
                        "scene_number": index,
                        "file": str(take.relative_to(self.job_dir)),
                        "duration_seconds": round(duration, 3),
                        "delivery_intention": (
                            delivery_records[index - 1].get("intention")
                            if index - 1 < len(delivery_records) else None
                        ),
                    }
                    for index, (take, duration) in enumerate(zip(takes, durations), start=1)
                ]
                write_json(self.job_dir / "07_voice_plan.json", voice)
                repair_note = " (duration auto-repaired)" if duration_repair else ""
                self._stage_state(
                    "takes", "PASSED",
                    f"{len(takes)} takes, {sum(durations):.1f}s narration, "
                    f"est. {estimated_video:.1f}s video ({self.voice_backend}){repair_note}",
                )

            # --- Episode assembly + Render + Technical QA + Creative QA ----
            # Bounded auto-repair loop: at most 1 targeted storyboard repair
            # when Creative QA fails on non-demo runs. Thresholds are NEVER
            # lowered; if repair still fails, episode is QUALITY_REJECTED.
            creative_repairs_attempted = 0
            while True:
                self._stage_state("episode", "RUNNING")
                first_claim = ""
                key_claims = research.get("key_claims") or []
                if key_claims and isinstance(key_claims[0], dict):
                    first_claim = str(key_claims[0].get("claim") or "")
                research_note = str(
                    research.get("research_question") or first_claim or topic
                )
                episode = episode_contract.build_episode(
                    topic=topic,
                    pillar=seed_pillar,
                    research_note=research_note,
                    storyboard=storyboard,
                    script_title=str(script.get("title", "")),
                    takes=takes,
                    source=episode_contract.resolve_source(research, fact_check),
                    episode_number=self._next_episode_number(),
                    qa_extra={
                        "job_id": job_id,
                        "llm_mode": self.status["mode"]["llm"],
                        "tts_backend": self.voice_backend,
                        "fact_check_verdict": verdict,
                        "evidence_gate_status": gate["evidence_gate_status"],
                        "publication_approval_status": gate["publication_approval_status"],
                        "hard_duration_limit_seconds": policy["hard_limit_seconds"],
                        "generated_at": _now(),
                    },
                )
                episode["script_source"] = self.script_source
                episode["editorial_review_status"] = (
                    "skipped_manual_input" if is_manual_mode else "completed"
                )
                episode["duration_policy"] = {
                    **policy,
                    "window_min_seconds": window_min,
                    "window_max_seconds": window_max,
                }
                episode_path = self.job_dir / "episode.json"
                write_json(episode_path, episode)
                self._add_artifact("episode", episode_path)
                self._stage_state(
                    "episode", "PASSED",
                    f"{len(episode['scenes'])} scenes — narration verbatim, "
                    f"motifs: {', '.join(water_render.classify_motif(s) for s in episode['scenes'])}",
                )

                # --- Hero Reference Assets & Official Veo / Atlas Scene Orchestration ---
                from production.water import atlas_assets as _atlas_assets
                from integrations.veo_provider import GoogleVeoProvider, SceneGenerationOrchestrator, VeoConfig

                _atlas_assets.export_hero_reference_images(self.job_dir, episode)
                veo_cfg = VeoConfig.from_env(
                    settings=self.settings,
                    resource_center=getattr(self, "resource_center", None),
                )
                scene_orch = SceneGenerationOrchestrator(
                    self.job_dir,
                    provider=GoogleVeoProvider(veo_cfg),
                    job_id=job_id,
                )
                if veo_cfg.provider == "google_veo":
                    self._stage_state("render", "RUNNING", "orchestrating official Google Veo 3.1 scene clips")
                    veo_state = scene_orch.run_episode(episode)
                    self._add_artifact("scene_generation_state", scene_orch.state_path)
                    if veo_state.get("status") != "APPROVED":
                        failed_sc = [
                            f"{k}:{v.get('error_class') or v.get('state')}"
                            for k, v in (veo_state.get("scenes") or {}).items()
                            if v.get("state") != "APPROVED"
                        ]
                        raise ProductionError(
                            "render",
                            f"Official Google Veo scene generation incomplete ({', '.join(failed_sc)}). "
                            "Silent fallback to generic local geometry is disabled.",
                            error_type="VEO_SCENE_GENERATION_FAILED",
                            report=veo_state,
                        )
                else:
                    scene_orch.record_local_atlas_state(episode)
                    self._add_artifact("scene_generation_state", scene_orch.state_path)

                # --- Water renderer (audio sync + Illustrated Atlas / Veo clip composite + FFmpeg) -----
                _check_disk_space(self.job_dir)
                film_target = self.job_dir / "film.mp4"
                film_backup = self.job_dir / "film_prev_attempt.mp4"
                if film_target.is_file():
                    shutil.copy2(film_target, film_backup)
                self._stage_state("render", "RUNNING",
                                  "rendering Illustrated Atlas motion scenes, syncing audio, encoding H.264/AAC")
                try:
                    scene_timing = water_render.build(self.job_dir, episode)
                except Exception:
                    if film_backup.is_file() and not film_target.is_file():
                        shutil.copy2(film_backup, film_target)
                    raise
                if film_backup.is_file():
                    film_backup.unlink(missing_ok=True)
                # Persist enriched timing + clause sync_events back to episode.json
                write_json(episode_path, episode)
                film = self.job_dir / "film.mp4"
                self._add_artifact("film", film)
                self._add_artifact("qa_json", self.job_dir / "qa.json")
                asset_manifest_path = self.job_dir / "assets" / "asset_manifest.json"
                if asset_manifest_path.is_file():
                    self._add_artifact("asset_manifest", asset_manifest_path)
                total_frames = sum(s["frames"] for s in scene_timing)
                self._stage_state(
                    "render", "PASSED",
                    f"{total_frames} frames @ {FPS_CONST:.0f}fps = "
                    f"{total_frames / FPS_CONST:.2f}s, encoder verified",
                )

                # --- Technical Media & Audio QA ------------------------------
                self._stage_state("qa", "RUNNING",
                                  "FFprobe contract + EBU R128 loudness + frame integrity + assets")
                qa = json.loads((self.job_dir / "qa.json").read_text(encoding="utf-8"))
                video = next(s for s in qa["probe"]["streams"] if s["codec_type"] == "video")
                audio = next(s for s in qa["probe"]["streams"] if s["codec_type"] == "audio")
                duration = float(qa["probe"]["format"]["duration"])
                sync_delta = abs(float(audio.get("duration", 0)) - duration)
                film_sha = hashlib.sha256(film.read_bytes()).hexdigest()

                tech_report = technical_validator.validate_technical_quality(
                    self.job_dir,
                    window_min=window_min,
                    window_max=window_max,
                    hard_limit_seconds=policy["hard_limit_seconds"],
                    ffmpeg=engine.ffmpeg_path,
                    ffprobe=engine.ffprobe_path,
                    require_assets=asset_manifest_path.is_file(),
                )
                tech_path = self.job_dir / technical_validator.TECH_QA_FILENAME
                write_json(tech_path, tech_report)
                self._add_artifact("technical_qa_json", tech_path)
                if tech_report["status"] != "PASSED":
                    failed_tech = tech_report.get("failed_checks") or []
                    self._stage_state("qa", "FAILED", f"technical QA failed: {', '.join(failed_tech)}")
                    raise ProductionError(
                        "qa",
                        f"Technical Media QA failed checks: {', '.join(failed_tech)}. "
                        "See technical_qa.json for exact measurements.",
                        error_type="TECHNICAL_QA_FAILED",
                        report=tech_report,
                    )

                llm_summary = self._combined_llm_metrics()
                planned_sb_s = round(sum(float(sc.get("duration_seconds") or 0.0) for sc in scenes if isinstance(sc, dict)), 2)
                actual_narr_s = round(sum(durations), 3) if durations else round(float(audio.get("duration") or 0.0), 3)
                hard_check = check_hard_duration_limit(duration, hard_limit_seconds=policy["hard_limit_seconds"])
                duration_telemetry = {
                    "estimated_script_seconds": script.get("estimated_duration_seconds"),
                    "actual_narration_seconds": actual_narr_s,
                    "planned_storyboard_seconds": planned_sb_s,
                    "final_mp4_seconds": round(duration, 4),
                    "final_audio_stream_seconds": round(float(audio.get("duration") or 0.0), 4),
                    "target_range_seconds": [policy["min_seconds"], policy["max_seconds"]],
                    "delivery_window_seconds": [window_min, window_max],
                    "max_video_duration_seconds": policy["hard_limit_seconds"],
                    "hard_limit_seconds": policy["hard_limit_seconds"],
                    "within_90s_limit": bool(hard_check["passed"]),
                    "overshoot_seconds": hard_check["overshoot_seconds"],
                }
                report = {
                    "job_id": job_id,
                    "topic": topic,
                    "pillar": seed_pillar,
                    "status": "VERIFIED_TECHNICAL_DELIVERY",
                    "technical_qa_status": "PASSED",
                    "technical_qa_report": str(tech_path.relative_to(self.job_dir)),
                    "audio_engineering": tech_report.get("audio_engineering"),
                    "video_integrity": tech_report.get("video_integrity"),
                    "creative_qa_status": "PENDING",
                    "creative_repairs_attempted": creative_repairs_attempted,
                    "approval_required": True,
                    "approval_status": "PENDING_HUMAN_REVIEW",
                    "auto_publish_allowed": False,
                    "editorial_note": (
                        "Technical delivery contract passed (FFprobe + EBU R128 + frame integrity + hard 90s duration cap). "
                        "Editorial review, source verification and any publication "
                        "decision remain human-gated; this tool never publishes."
                    ),
                    "fact_check_verdict": verdict,
                    "script_source": self.script_source,
                    "script_version": script.get("script_version", 1),
                    "editorial_review_status": (
                        "skipped_manual_input" if is_manual_mode else "completed"
                    ),
                    "evidence_gate_status": gate["evidence_gate_status"],
                    "publication_approval_status": gate["publication_approval_status"],
                    "evidence_recovery": evidence_recovery_record,
                    "readability_report": script.get("readability_report"),
                    "narration_qa": narration_qa,
                    "duration_seconds": duration,
                    "duration_telemetry": duration_telemetry,
                    "delivery_window_seconds": [window_min, window_max],
                    "hard_duration_limit_seconds": policy["hard_limit_seconds"],
                    "resolution": [video["width"], video["height"]],
                    "fps": video["avg_frame_rate"],
                    "video_codec": video["codec_name"],
                    "video_profile": video.get("profile"),
                    "audio_codec": audio["codec_name"],
                    "audio_sample_rate": audio.get("sample_rate"),
                    "audio_channels": audio.get("channels"),
                    "frame_count": int(video["nb_frames"]),
                    "audio_sync_delta_seconds": round(sync_delta, 4),
                    "audio_audit": qa.get("audio", []),
                    "scene_timing": scene_timing,
                    "motifs": qa.get("motifs", []),
                    "renderer": qa.get("renderer"),
                    "render_cache": qa.get("render_cache"),
                    "source_provenance": qa.get("source", ""),
                    "mode": dict(self.status["mode"]),
                    "llm_metrics_summary": llm_summary,
                    "film_sha256": film_sha,
                    "film_size_bytes": film.stat().st_size,
                    "processing_seconds": round(time.perf_counter() - started, 2),
                    "finished_at": _now(),
                }
                report_path = self.job_dir / "production_report.json"
                atomic_write_json(report_path, report)
                self._add_artifact("production_report", report_path)
                self._write_provenance()
                lufs_val = (tech_report.get("audio_engineering") or {}).get("integrated_lufs")
                lufs_str = f", {lufs_val:.1f} LUFS" if isinstance(lufs_val, (int, float)) else ""
                self._stage_state(
                    "qa", "PASSED",
                    f"h264+aac verified ({tech_report['checks_passed']}/{tech_report['checks_total']} checks), "
                    f"{duration:.2f}s, {video['width']}x{video['height']}@{video['avg_frame_rate']}, "
                    f"sync Δ{sync_delta:.3f}s{lufs_str}",
                )

                # --- Creative QA (TerraMind V2.1, eight mandatory dimensions) ----
                self._stage_state(
                    "qa_creative", "RUNNING",
                    f"measuring {CREATIVE_STANDARD} dimensions from film.mp4 + artifacts",
                )
                creative_report = creative_validator.validate_creative_quality(
                    self.job_dir
                )
                creative_path = self.job_dir / "creative_qa.json"
                write_json(creative_path, creative_report)
                self._add_artifact("creative_qa_json", creative_path)
                try:
                    review_pack = creative_validator.generate_visual_review_pack(
                        self.job_dir, ffmpeg=engine.ffmpeg_path
                    )
                    if review_pack.get("manifest_path"):
                        self._add_artifact("review_pack_manifest", Path(review_pack["manifest_path"]))
                    if review_pack.get("contact_sheet_path"):
                        self._add_artifact("contact_sheet", Path(review_pack["contact_sheet_path"]))
                except Exception:
                    pass
                # --- Universal Semantic Visual QA (5-level independent validation) ---
                semantic_qa_report = None
                try:
                    from production.water.semantic import pipeline_bridge as _sem_qa_bridge
                    semantic_qa_report = _sem_qa_bridge.run_production_semantic_qa(
                        self.job_dir, episode=episode, verify_decoded_video=True,
                    )
                    sem_qa_path = self.job_dir / "semantic_qa.json"
                    if sem_qa_path.is_file():
                        self._add_artifact("semantic_qa_json", sem_qa_path)
                    for art_name, fname in (
                        ("semantic_alignment", "semantic_alignment.json"),
                        ("scene_graphs", "scene_graphs.json"),
                        ("asset_selection_report", "asset_selection_report.json"),
                        ("audio_mix_report", "audio_mix_report.json"),
                    ):
                        ap = self.job_dir / fname
                        if ap.is_file():
                            self._add_artifact(art_name, ap)
                    report["semantic_pipeline_executed"] = True
                    report["semantic_qa_status"] = semantic_qa_report["status"]
                    report["semantic_qa"] = {
                        "standard": semantic_qa_report["standard"],
                        "status": semantic_qa_report["status"],
                        "overall_score_out_of_5": semantic_qa_report["overall_score_out_of_5"],
                        "blocking_defect_count": semantic_qa_report["blocking_defect_count"],
                        "human_review_required": semantic_qa_report["human_review_required"],
                        "domain_adapter": semantic_qa_report.get("domain_adapter"),
                    }
                    if semantic_qa_report["blocking_defect_count"] > 0:
                        self._stage_state(
                            "qa_creative", "FAILED",
                            f"Semantic QA blocked delivery ({semantic_qa_report['blocking_defect_count']} blocking defect(s))",
                        )
                        raise ProductionError(
                            "qa_creative",
                            f"SEMANTIC_QA_FAILED: {semantic_qa_report['blocking_defect_count']} blocking semantic defect(s) detected; see semantic_qa.json.",
                            error_type="SEMANTIC_QA_FAILED",
                            report=report["semantic_qa"],
                        )
                except ProductionError:
                    raise
                except Exception as _sem_exc:
                    self.log.warning("Semantic QA execution warning: %s", _sem_exc)
                self._write_provenance()
                report["creative_qa_status"] = creative_report["status"]
                report["creative_qa"] = {
                    "standard": creative_report["standard"],
                    "status": creative_report["status"],
                    "dimensions_passed": creative_report["dimensions_passed"],
                    "dimensions_total": creative_report["dimensions_total"],
                    "mandatory_failures": creative_report["mandatory_failures"],
                    "llm_used": creative_report["llm_used"],
                    "frames_sampled": creative_report["frames_sampled"],
                    "limitations": creative_report["limitations"],
                    "repairs_attempted": creative_repairs_attempted,
                    "report_path": str(
                        creative_path.relative_to(self.job_dir)
                    ),
                }
                write_json(report_path, report)

                if creative_report["status"] == "PASSED":
                    break

                failing = creative_report["mandatory_failures"]
                issues = []
                for name in failing:
                    dimension = creative_report["dimensions"][name]
                    reasons = [line for line in dimension["evidence"]
                               if line.startswith("FAIL reason")]
                    issues.append({
                        "dimension": name,
                        "criteria": dimension["criteria"],
                        "reasons": reasons,
                        "measurements": dimension["measurements"],
                        "measured_from": dimension["measured_from"],
                    })

                repairable_dims = {"continuity", "camera", "art_direction", "informational_motion", "depth"}
                can_repair = (
                    (not self.demo)
                    and creative_repairs_attempted < 1
                    and bool(set(failing) & repairable_dims)
                )
                if can_repair:
                    creative_repairs_attempted += 1
                    self.log.warning(
                        "Creative QA failed (%s); attempting bounded storyboard repair #1",
                        ", ".join(failing),
                    )
                    repair_feedback = (
                        "Creative QA V2.1 failed on: " + ", ".join(failing) + ". "
                        + " ".join(
                            f"{it['dimension']}: {'; '.join(it['reasons'])}"
                            for it in issues
                        )
                        + f" Keep the exact topic subject from '{topic}' clearly anchored in "
                        "at least 4 of the scenes' visual_description fields, and ensure "
                        "coherent motif continuity and varied explanatory motion. "
                        "Do NOT alter narration."
                    )
                    repair_payload = {
                        **storyboard_payload,
                        "validation_feedback": repair_feedback,
                        "previous_output": storyboard,
                        "revision_attempt": 1,
                    }
                    try:
                        repaired_sb, _rep_detail = self._execute_agent(
                            "storyboard", team["creative_director"],
                            repair_payload, "05_storyboard.json",
                        )
                        if repaired_sb.get("scenes") and len(repaired_sb["scenes"]) == len(takes):
                            storyboard = repaired_sb
                            scenes = storyboard["scenes"]
                            continue
                    except ProductionError:
                        self.log.warning("Bounded Creative QA repair failed; rejecting episode.")

                self._stage_state(
                    "qa_creative", "FAILED",
                    f"{creative_report['dimensions_passed']}/"
                    f"{creative_report['dimensions_total']} dimensions passed; "
                    f"failed: {', '.join(failing)}",
                )
                raise ProductionError(
                    "qa_creative",
                    f"{CREATIVE_STANDARD} creative validation failed "
                    f"{creative_report['dimensions_passed']}/"
                    f"{creative_report['dimensions_total']} dimensions "
                    f"({', '.join(failing)}). See creative_qa.json for the "
                    "measurements; the episode is not delivered until every "
                    "mandatory dimension passes.",
                    error_type="CREATIVE_QA_FAILED",
                    report={"issues": issues, **report["creative_qa"]},
                )

            report["delivery_status"] = "VERIFIED_TECHNICAL_AND_CREATIVE"
            report["observability"] = build_unified_production_report(
                job_id=job_id,
                topic=topic,
                category=seed_pillar,
                started_at=str(self.status.get("created_at") or _now()),
                finished_at=report.get("finished_at"),
                current_stage="qa_creative",
                canonical_state="HUMAN_REVIEW",
                agent_history=[r.get("provenance") for r in self._handoff_reports if isinstance(r, dict) and r.get("provenance")],
                provider_history=list((llm_summary or {}).get("providers_used") or []),
                fallback_events=[],
                retry_counts=int(sum(int(r.get("revision_attempts") or 0) for r in self._handoff_reports if isinstance(r, dict))),
                token_usage={"total_tokens": int((llm_summary or {}).get("total_tokens") or 0), "total_calls": int((llm_summary or {}).get("total_calls") or 0)},
                api_errors=[],
                render_duration_seconds=round(time.perf_counter() - started, 2),
                qa_results={
                    "technical_qa_status": report.get("technical_qa_status"),
                    "creative_qa_status": report.get("creative_qa_status"),
                    "semantic_qa_status": report.get("semantic_qa_status"),
                },
                evidence_status={
                    "fact_check_verdict": verdict,
                    "evidence_gate_status": gate["evidence_gate_status"],
                    "publication_approval_status": gate["publication_approval_status"],
                },
                human_approval_status=str(report.get("approval_status") or "PENDING_HUMAN_REVIEW"),
                final_artifact_location=str(film),
                final_artifact_hash=film_sha,
                jobs_dir=self.jobs_root,
            )
            atomic_write_json(report_path, report)
            self._write_provenance()
            self._stage_state(
                "qa_creative", "PASSED",
                f"{creative_report['dimensions_passed']}/"
                f"{creative_report['dimensions_total']} {CREATIVE_STANDARD} "
                f"dimensions passed ({creative_report['frames_sampled']} frames "
                "measured from the master)",
            )

            self.status["status"] = "VERIFIED"
            self.status["canonical_state"] = "HUMAN_REVIEW"
            self.status["outcome_class"] = "VERIFIED"
            self.status["current_stage"] = None
            self.status["error"] = None
            stale_err = self.job_dir / "error.json"
            if stale_err.is_file():
                try:
                    stale_err.replace(self.job_dir / "error_previous_attempt.json")
                except OSError:
                    stale_err.unlink(missing_ok=True)
            self._write_status()
            agent_exec_path = self.job_dir / "agent_execution_report.json"
            atomic_write_json(agent_exec_path, build_agent_execution_report(self.job_dir, self.status))
            self._add_artifact("agent_execution_report", agent_exec_path)
            self._write_status()
            self.log.info("Job %s VERIFIED in %.1fs", job_id,
                          time.perf_counter() - started)
            return {
                "job_id": job_id,
                "status": "VERIFIED",
                "job_directory": str(self.job_dir),
                "film": str(film),
                "qa_report": str(report_path),
                "technical_qa_report": str(tech_path),
                "duration_seconds": duration,
                "film_sha256": film_sha,
                "creative_qa_status": creative_report["status"],
                "creative_qa_report": str(creative_path),
                "creative_dimensions_passed":
                    creative_report["dimensions_passed"],
                "creative_standard": creative_report["standard"],
                "report": report,
            }

        except ProductionError as exc:
            self._fail(exc.stage, exc.error_type, str(exc), exc.report)
            raise
        except Exception as exc:
            failed_stage = self.status.get("current_stage") or "unknown"
            self._fail(failed_stage,
                       type(exc).__name__, str(exc), None)
            raise ProductionError(
                failed_stage,
                f"{type(exc).__name__}: {exc}",
                error_type=type(exc).__name__,
            ) from exc
        finally:
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass
            job_logger.removeHandler(handler)
            handler.close()

    def _fail(self, stage: str, error_type: str, message: str,
              report: dict | None) -> None:
        self.log.error("Job FAILED at %s: %s: %s", stage, error_type, message)
        plan_keys = {key for key, _ in STAGE_PLAN}
        target = stage if stage in plan_keys else self.status.get("current_stage")
        if target in plan_keys:
            self._stage_state(target, "FAILED", message)
        self.status["status"] = "FAILED"
        runtime_cls = classify_runtime_failure(error_type, message)
        self.status["canonical_state"] = (
            "BLOCKED"
            if runtime_cls["failure_class"] == "PERMANENT_CONTENT_OR_EVIDENCE_FAILURE"
            else "FAILED"
        )
        self.status["outcome_class"] = (
            "QUALITY_REJECTED"
            if error_type in {"CREATIVE_QA_FAILED", "TECHNICAL_QA_FAILED", "QualityGate"}
            else "FAILED"
        )
        rep = report if isinstance(report, dict) else {}
        failure_category = rep.get("failure_category")
        if not failure_category:
            if error_type == "INSUFFICIENT_EVIDENCE":
                failure_category = "UNSUPPORTED_CLAIM"
            elif error_type == "ScriptSchemaError":
                failure_category = "UNSUPPORTED_CLAIM" if "evidence" in message.lower() else "SCHEMA_VALIDATION_FAILURE"
            elif error_type == "QualityGate":
                failure_category = "FACT_CHECKER_REJECTION"
            elif error_type == "DurationGate":
                failure_category = "DURATION_LIMIT_EXCEEDED"
            elif error_type in {"TECHNICAL_QA_FAILED", "CREATIVE_QA_FAILED"}:
                failure_category = error_type
            else:
                failure_category = error_type
        is_research_failure = bool(
            stage in {"research", "fact_check"}
            or failure_category in {"SOURCE_RETRIEVAL_FAILURE", "UNSUPPORTED_CLAIM", "CONTRADICTORY_EVIDENCE", "FACT_CHECKER_REJECTION"}
            or ("insufficient verified evidence" in message.lower())
        )
        self.status["error"] = {
            "stage": stage,
            "type": error_type,
            "failure_category": failure_category,
            "message": message,
            "actual_reason": message,
            "is_research_failure": is_research_failure,
            "affected_claims": list(rep.get("affected_claims") or []),
            "missing_evidence": list(rep.get("missing_evidence") or []),
            "recommended_recovery_action": rep.get("recommended_recovery_action") or (
                "Re-run targeted scholarly research or narrow the topic scope and resume from the last valid stage."
                if is_research_failure
                else "Inspect the failed stage artifact and resume from the last valid stage."
            ),
            "evidence_gate_status": rep.get("evidence_gate_status"),
            "publication_approval_status": rep.get("publication_approval_status"),
            "can_resume_from_last_valid_stage": True,
            "issues": rep.get("issues", []),
            "failed_at": _now(),
        }
        self.status["error"]["operator_diagnostic"] = classify_operator_status(self.status)
        self.status["current_stage"] = None
        self._write_status()
        write_json(self.job_dir / "error.json", self.status["error"])
        # a failed job still records what it consumed and why it is not
        # production: the reasons are the actionable part
        try:
            self._write_provenance()
        except Exception:  # pragma: no cover - provenance must never mask a failure
            self.log.exception("Could not write provenance.json")
