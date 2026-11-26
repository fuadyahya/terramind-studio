"""LEGACY CLI ORCHESTRATOR (`studio.py run`) — Development/Legacy 12-Agent Draft Runner.

Canonical live production uses `production.water.pipeline.ScreeningRoomPipeline`
orchestrated via `production.water.site` / `studio.py produce` / `core.production_orchestrator`.
Kept intact for backward-compatible CLI tests and 12-agent inspection.
"""
from __future__ import annotations

import json
import logging
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents import (
    Animator,
    CreativeDirector,
    FactChecker,
    GrowthAnalyst,
    Publisher,
    Researcher,
    Scriptwriter,
    StudioManager,
    TrendScout,
    VideoEditor,
    VoiceDirector,
    QualityController,
)
from core.llm import HybridLLMClient, OllamaClient, resolve_llm_selection
from integrations.audio_engine import AudioEngine
from core.utils import slugify, utc_job_id, word_count, write_json
from core.handoff_validator import HandoffValidator
from database import DatabaseManager


class _AgentExecutionError(RuntimeError):
    """Structured failure raised when an agent execution attempt fails."""

    def __init__(self, report: dict[str, Any]):
        self.report = report
        super().__init__(
            f"Agent execution failed at stage '{report['stage']}' "
            f"during attempt {report['execution_attempts']}: "
            f"{report['error_type']}: {report['error_message']}"
        )


def _persist_agent_metrics(
    db: Any,
    job_id: str,
    agent_id: str,
    agent_name: str,
    agent_obj: Any,
    metric_cursor: int,
    demo: bool,
    run_mode: str,
    duration_ms: float,
    err: str | None = None,
) -> int:
    """Persist every new LLM metric generated since the previous agent log."""
    if not db:
        return metric_cursor

    llm = getattr(agent_obj, "llm", None)
    metrics_history = getattr(llm, "metrics_history", None)

    if isinstance(metrics_history, list):
        new_metrics = [
            dict(metric)
            for metric in metrics_history[metric_cursor:]
            if isinstance(metric, dict)
        ]
        metric_cursor = len(metrics_history)
    else:
        last_metrics = getattr(llm, "last_metrics", {}) or {}
        new_metrics = [
            dict(last_metrics)
        ] if isinstance(last_metrics, dict) and last_metrics else []

    if not new_metrics:
        new_metrics = [{
            "provider": "demo" if demo else run_mode,
            "model": "demo" if demo else "default",
            "latency_ms": duration_ms,
            "input_tokens": 0,
            "output_tokens": 0,
            "status": "SUCCESS",
        }]

    for metric in new_metrics:
        provider = "demo" if demo else metric.get("provider", run_mode)
        model_used = "demo" if demo else metric.get("model", "default")
        status = "FAILED" if err else metric.get("status", "SUCCESS")

        try:
            db.log_agent_execution(
                job_id=job_id,
                agent_id=agent_id,
                agent_name=agent_name,
                provider=provider,
                model=model_used,
                latency_ms=metric.get("latency_ms", duration_ms),
                input_tokens=metric.get("input_tokens", 0),
                output_tokens=metric.get("output_tokens", 0),
                status=status,
                error_message=err or metric.get("error"),
            )
        except Exception:
            logging.getLogger(__name__).warning(
                "Database log_agent_execution failed",
                exc_info=True,
            )

    return metric_cursor


def _lock_manager_brief(
    brief: dict[str, Any],
    topic: str,
) -> dict[str, Any]:
    """Deterministically preserve the user's original topic in the production brief."""
    if not isinstance(brief, dict):
        raise TypeError("Studio Manager must return a dictionary.")

    topic = str(topic or "").strip()
    if not topic:
        return brief

    brief["production_goal"] = (
        f"Create an educational Short that clearly explains the user's "
        f"requested topic: {topic}."
    )
    brief["creative_principle"] = (
        "Use engaging storytelling and visuals to clarify the requested "
        "topic. Visuals must illustrate the subject, not introduce "
        "unsupported explanations or causal mechanisms."
    )
    brief["handoff_notes"] = (
        f"Keep every example, explanation, and visual directly relevant "
        f"to the original topic: {topic}. Do not introduce unrelated "
        "subjects or unsupported causal explanations. Treat unresolved "
        "explanations as questions, not established facts."
    )
    return brief


class StudioDirector:
    """Coordinates the role agents, logs execution state to SQLite, and persists every hand-off as an artifact."""

    def __init__(self, ROOT: Path, settings: dict[str, Any], db: DatabaseManager | None = None):
        self.root = ROOT
        self.settings = settings
        self.outputs = ROOT / "outputs"
        self.outputs.mkdir(parents=True, exist_ok=True)

        if db is not None:
            self.db = db
        elif settings.get("database", {}).get("enabled", True):
            db_rel = settings.get("database", {}).get("path", "database/terramind.db")
            self.db = DatabaseManager(ROOT / db_rel)
        else:
            self.db = None

    @staticmethod
    def _infer_pillar(topic: str) -> str:
        """Infer a configured content pillar from the topic.

        Routing is topic-aware: each pillar has its own keyword family, and
        the more specific pillars (technology, psychology, phenomena) are
        tested before the broad science bucket so a psychology topic is never
        silently filed as general science. Astronomy routes to ``science`` —
        the renderer specialises its plate identity to ASTRONOMY from the
        topic itself (see ``production/water/episode.resolve_identity``).
        """

        import re as _re

        text = str(topic).lower()

        def _matches_kw(kw: str) -> bool:
            if kw in ("story", "tale", "myth"):
                return bool(_re.search(rf"\b{_re.escape(kw)}\b", text))
            return kw in text

        categories = {
            "history": (
                "history", "historical", "ancient", "civilization",
                "civilisation", "war", "empire", "kingdom", "revolution",
                "historian", "dynasty", "archaeolog", "ruin", "pharaoh",
                "rome", "roman", "egypt", "greek", "medieval", "colonial",
                # cultural / economic / exploration history: topics that never
                # say the word "history" must not fall through to science.
                "printing press", "gutenberg", "movable type", "manuscript",
                "alexandria", "rosetta", "hieroglyph", "cuneiform",
                "alphabet", "writing system", "renaissance", "enlightenment",
                "industrial revolution", "silk road", "trade route", "barter",
                "coinage", "currency", "merchant", "exploration", "explorer",
                "voyage", "age of discovery", "coloniz", "conquest", "treaty",
                "battle", "siege", "artifact", "artefact", "antiquity",
                "pyramid", "mesopotamia", "babylon", "byzantine", "ottoman",
                "viking", "aztec", "maya", "inca", "feudal", "monarchy",
            ),
            "technology": (
                "technology", "computer", "software", "internet", "algorithm",
                "artificial intelligence", "machine learning", "robot",
                "robotic", "semiconductor", "chip", "processor", "battery",
                "smartphone", "encryption", "network", "internet", "code",
                "programming", "engine", "invention", "inventor", "satellite",
                "drone", "sensor", "quantum computing", "data center",
                "automation", "telegraph", "telephone", "electric car",
                "batteries", "battery", "solar panel", "wind turbine",
            ),
            "psychology": (
                "psychology", "psychological", "dream", "dreams", "memory",
                "memories", "brain", "mind", "emotion", "emotions", "fear",
                "anxiety", "sleep", "habit", "habits", "attention",
                "behaviour", "behavior", "consciousness", "stress",
                "motivation", "personality", "decision", "bias", "bias",
                "perception", "learning", "addiction", "depression",
                "cognitive", "why do we", "déjà vu", "deja vu", "forget",
                "forgets", "forgetting", "amnesia", "trauma", "empathy",
                "confidence", "loneliness", "boredom", "curiosity",
            ),
            "phenomena": (
                "phenomenon", "phenomena", "aurora", "northern lights",
                "mirage", "rainbow", "lightning", "thunder", "echo",
                "bioluminescence", "halo", "sundog", "green flash",
                "fog bow", "moonbow", "static shock", "magnetic storm",
                "supercell", "whirlpool", "geyser", "sinkhole", "fire whirl",
                "blood rain", "glow", "fluorescen",
            ),
            "story": (
                "story", "folklore", "myth", "mythology", "legend", "legends",
                "fictional", "drama", "true story", "keepers", "flannan",
                "tale", "folktale", "narrative", "parable", "vanishing",
            ),
            "space": (
                "astronomy", "space", "planet", "galaxy", "universe",
                "black hole", "astronaut", "cosmos", "solar system", "moon",
                "mars", "star", "orbit", "exoplanet", "nebula", "supernova",
                "rocket", "telescope", "milky way", "james webb",
            ),
            "science": (
                "earthquake", "volcano", "tectonic",
                "physics", "chemistry", "biology", "ocean", "climate",
                "weather", "electricity", "atom", "cell", "geology", "science",
            ),
        }

        for pillar_name in ("story", "history", "technology", "psychology",
                            "phenomena", "space", "science"):
            if any(_matches_kw(keyword) for keyword in categories[pillar_name]):
                return pillar_name

        return "science"

    def _agent_team(self, demo: bool):
        if demo:
            llm = None
        else:
            llm_cfg = self.settings.get("llm", {})
            selection = resolve_llm_selection(llm_cfg)
            if selection["provider"] == "ollama":
                llm = OllamaClient(llm_cfg.get("ollama", llm_cfg))
            else:
                llm = HybridLLMClient(llm_cfg)

        return {
            "studio_manager": StudioManager(llm, demo),
            "trend_scout": TrendScout(llm, demo),
            "researcher": Researcher(llm, demo),
            "fact_checker": FactChecker(llm, demo),
            "scriptwriter": Scriptwriter(llm, demo),
            "creative_director": CreativeDirector(llm, demo),
            "animator": Animator(llm, demo),
            "voice_director": VoiceDirector(llm, demo),
            "video_editor": VideoEditor(llm, demo),
            "quality_controller": QualityController(llm, demo),
            "publisher": Publisher(llm, demo),
            "growth_analyst": GrowthAnalyst(llm, demo),
        }

    def _save(self, job_dir: Path, filename: str, payload: dict[str, Any]) -> None:
        write_json(job_dir / filename, payload)

    @staticmethod
    def _estimate_content_duration(
        storyboard: dict[str, Any],
        target_duration_seconds: float = 80,
    ) -> float:
        """Estimate video duration from storyboard scene durations."""

        scenes = storyboard.get("scenes", [])
        durations = []

        for scene in scenes:
            try:
                duration = float(scene.get("duration_seconds", 0))
            except (TypeError, ValueError):
                continue

            if duration > 0:
                durations.append(duration)

        if durations:
            return round(sum(durations), 2)

        return round(float(target_duration_seconds), 2)

    @staticmethod
    def _fit_storyboard_to_duration(
        storyboard: dict[str, Any],
        target_duration_seconds: float,
    ) -> bool:
        """Scale scene durations proportionally to a measured voiceover duration."""

        try:
            target = float(target_duration_seconds)
        except (TypeError, ValueError):
            return False

        scenes = storyboard.get("scenes", [])
        if not isinstance(scenes, list) or not scenes or target <= 0:
            return False

        durations = []
        for scene in scenes:
            try:
                duration = float(scene.get("duration_seconds", 0))
            except (TypeError, ValueError, AttributeError):
                return False
            if duration <= 0:
                return False
            durations.append(duration)

        total = sum(durations)
        if total <= 0:
            return False

        scaled = [round(target * duration / total, 3) for duration in durations]
        scaled[-1] = round(target - sum(scaled[:-1]), 3)

        if any(duration <= 0 for duration in scaled):
            return False

        for scene, duration in zip(scenes, scaled):
            scene["duration_seconds"] = duration

        return True

    def _write_srt(self, storyboard: dict[str, Any], destination: Path) -> None:
        rows = []
        cursor = 0.0
        for scene in storyboard.get("scenes", []):
            duration = max(1.0, float(scene.get("duration_seconds", 6)))
            start = cursor
            end = cursor + duration
            text = str(scene.get("narration_segment", "")).strip()
            if text:
                rows.append((start, end, text))
            cursor = end

        def stamp(seconds: float) -> str:
            millis = int(round(seconds * 1000))
            hours, millis = divmod(millis, 3_600_000)
            minutes, millis = divmod(millis, 60_000)
            secs, millis = divmod(millis, 1000)
            return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

        lines = []
        for index, (start, end, text) in enumerate(rows, start=1):
            lines.extend([str(index), f"{stamp(start)} --> {stamp(end)}", text, ""])
        destination.write_text("\n".join(lines), encoding="utf-8")

    def _execute_validated_agent(
        self,
        stage: str,
        agent_obj: Any,
        payload: dict[str, Any],
        topic: str,
        demo: bool,
        validator: HandoffValidator,
        logger: logging.Logger,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Execute one agent, validate its handoff, and allow at most one revision."""

        try:
            output = agent_obj.execute(payload)
        except Exception as exc:
            report = {
                "stage": stage,
                "status": "FAILED",
                "issues": [],
                "warnings": [],
                "revision_attempts": 0,
                "execution_attempts": 1,
                "error_type": type(exc).__name__,
                "error_message": str(exc),
            }
            raise _AgentExecutionError(report) from exc

        initial_report = validator.validate(
            stage=stage,
            topic=topic,
            source=payload,
            output=output,
        )

        report = dict(initial_report)
        report["revision_attempts"] = 0

        if initial_report["status"] == "WARNING":
            logger.warning(
                "Non-critical handoff warning at %s: %s",
                stage,
                initial_report.get("warnings", []),
            )

        elif initial_report["status"] == "BLOCKED":
            logger.error(
                "Critical handoff violation at %s: %s",
                stage,
                initial_report.get("issues", []),
            )

            if demo:
                report["revision_skipped_demo"] = True
                report["revision_skipped_reason"] = (
                    "Demo mode does not retry. Critical handoff violations "
                    "must be blocked."
                )
            else:
                retry_payload = dict(payload)
                retry_payload.update({
                    "validation_feedback": validator.revision_feedback(initial_report),
                    "previous_output": output,
                    "revision_attempt": 1,
                })

                try:
                    revised_output = agent_obj.execute(retry_payload)
                except Exception as exc:
                    failed_report = {
                        "stage": stage,
                        "status": "FAILED",
                        "issues": [],
                        "warnings": [],
                        "revision_attempts": 1,
                        "execution_attempts": 2,
                        "error_type": type(exc).__name__,
                        "error_message": str(exc),
                        "initial_validation": initial_report,
                    }
                    raise _AgentExecutionError(failed_report) from exc

                final_report = validator.validate(
                    stage=stage,
                    topic=topic,
                    source=retry_payload,
                    output=revised_output,
                )

                report = dict(final_report)
                report["revision_attempts"] = 1
                report["initial_validation"] = initial_report
                output = revised_output

                if report["status"] == "BLOCKED":
                    logger.error(
                        "Handoff remains BLOCKED after one revision: %s",
                        stage,
                    )
                else:
                    logger.info(
                        "Handoff validation recovered after one revision: %s",
                        stage,
                    )

        return output, report

    def run(
        self,
        topic: str | None = None,
        pillar: str | None = None,
        demo: bool = False,
        force_review: bool = False,
        episode_id: str | None = None,
    ) -> dict[str, Any]:
        job_start_time = time.perf_counter()
        job_id = utc_job_id()
        seed_topic = topic or ("Why is space silent?" if demo else "")
        if demo and not seed_topic:
            seed_topic = "Why is space silent?"

        if pillar:
            seed_pillar = pillar
        elif seed_topic:
            seed_pillar = self._infer_pillar(seed_topic)
        else:
            seed_pillar = ""


        job_dir = self.outputs / f"{job_id}_{slugify(seed_topic or 'topic-to-be-selected')}"
        job_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.root / "logs" / f"{job_id}.log"
        logger = logging.getLogger(f"curiosity_lab_{job_id}")
        logger.setLevel(logging.INFO)
        logger.handlers.clear()
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
        logger.addHandler(handler)

        team = self._agent_team(demo)
        run_mode = "demo" if demo else self.settings.get("llm", {}).get("provider", "hybrid")

        if self.db:
            try:
                self.db.start_job(
                    job_id=job_id,
                    topic=seed_topic or "Topic Pending",
                    pillar=seed_pillar or "general",
                    run_mode=run_mode,
                    job_directory=str(job_dir.relative_to(self.root)),
                    episode_id=episode_id,
                )
            except Exception as exc:
                logger.warning("Database start_job failed: %s", exc)

        metric_cursor = 0

        def _log_agent(agent_id: str, agent_name: str, agent_obj: Any, start_t: float, err: str | None = None):
            nonlocal metric_cursor
            duration_ms = (time.perf_counter() - start_t) * 1000
            metric_cursor = _persist_agent_metrics(
                db=self.db,
                job_id=job_id,
                agent_id=agent_id,
                agent_name=agent_name,
                agent_obj=agent_obj,
                metric_cursor=metric_cursor,
                demo=demo,
                run_mode=run_mode,
                duration_ms=duration_ms,
                err=err,
            )

        base_payload = {
            "studio_name": self.settings.get("studio_name", "Curiosity Lab"),
            "topic": seed_topic or None,
            "pillar": seed_pillar or None,
            "target_duration_seconds": self.settings.get("target_duration_seconds", 80),
            "target_duration_min_seconds": self.settings.get("target_duration_min_seconds"),
            "target_duration_max_seconds": self.settings.get("target_duration_max_seconds"),
            "hard_duration_limit_seconds": self.settings.get("hard_duration_limit_seconds", 90),
            "target_words": {
                "min": self.settings.get("target_words_min", 185),
                "max": self.settings.get("target_words_max", 218),
            },
            "content_pillars": self.settings.get("content_pillars", []),
            "visual_style": self.settings.get("visual_style", "rich_illustrated_cartoon_explainer"),
        }

        artifacts: dict[str, Any] = {}

        handoff_validator = HandoffValidator()
        handoff_reports: list[dict[str, Any]] = []
        current_topic = seed_topic

        agent_identity = {
            "manager": ("00", "Studio Director"),
            "scout": ("01", "Trend Scout"),
            "research": ("02", "Researcher"),
            "fact_check": ("03", "Fact Checker"),
            "script": ("04", "Scriptwriter"),
            "storyboard": ("05", "Creative Director"),
            "animation": ("06", "3D Animator"),
            "voice": ("07", "Voice Director"),
            "editor": ("08", "Video Editor"),
            "quality": ("09", "Quality Controller"),
            "publisher": ("10", "SEO & Publisher"),
            "analyst": ("11", "Growth Analyst"),
        }

        def _collect_provenance(stage_key: str, agent_obj: Any, before_count: int) -> dict[str, Any]:
            agent_id, agent_name = agent_identity.get(stage_key, ("unknown", stage_key))
            llm_client = getattr(agent_obj, "llm", None)
            history = getattr(llm_client, "metrics_history", None)
            if isinstance(history, list):
                stage_metrics = [
                    m for m in history[before_count:] if isinstance(m, dict)
                ]
            else:
                last_m = getattr(llm_client, "last_metrics", None)
                stage_metrics = [last_m] if isinstance(last_m, dict) and last_m else []
            providers = sorted({str(m.get("provider")) for m in stage_metrics if m.get("provider")})
            models = sorted({str(m.get("model")) for m in stage_metrics if m.get("model")})
            return {
                "agent_id": agent_id,
                "agent_name": agent_name,
                "agent_role": getattr(agent_obj, "role", agent_name),
                "agent_class": type(agent_obj).__name__,
                "mode": "demo" if demo else run_mode,
                "provider": "demo" if demo else (providers[-1] if providers else run_mode),
                "providers_used": ["demo"] if demo else providers,
                "model": "demo" if demo else (models[-1] if models else None),
                "models_used": ["demo"] if demo else models,
                "llm_calls": 0 if demo else len(stage_metrics),
                "executed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }

        def _execute_validated(stage: str, agent_obj: Any, payload: dict[str, Any]):
            nonlocal current_topic

            llm_client = getattr(agent_obj, "llm", None)
            history_before = (
                len(llm_client.metrics_history)
                if isinstance(getattr(llm_client, "metrics_history", None), list)
                else 0
            )
            stage_start = time.perf_counter()
            try:
                output, report = self._execute_validated_agent(
                    stage=stage,
                    agent_obj=agent_obj,
                    payload=payload,
                    topic=current_topic,
                    demo=demo,
                    validator=handoff_validator,
                    logger=logger,
                )
            except _AgentExecutionError as exc:
                output = {}
                report = exc.report
                report["execution_duration_seconds"] = round(
                    time.perf_counter() - stage_start, 4
                )

            report["provenance"] = _collect_provenance(stage, agent_obj, history_before)
            handoff_reports.append(report)

            validation_artifact = {
                "topic": current_topic,
                "mode": "demo" if demo else run_mode,
                "agent_count": len(handoff_reports),
                "reports": handoff_reports,
                "warning_count": sum(
                    item.get("status") == "WARNING"
                    for item in handoff_reports
                ),
                "blocked_count": sum(
                    item.get("status") == "BLOCKED"
                    for item in handoff_reports
                ),
                "failed_count": sum(
                    item.get("status") == "FAILED"
                    for item in handoff_reports
                ),
                "revision_attempt_count": sum(
                    item.get("revision_attempts", 0)
                    for item in handoff_reports
                ),
                "execution_attempt_count": sum(
                    item.get("execution_attempts", 0)
                    for item in handoff_reports
                ),
            }

            self._save(
                job_dir,
                "handoff_validation.json",
                validation_artifact,
            )

            if report.get("status") == "FAILED":
                agent_id, agent_name = agent_identity.get(
                    stage, ("unknown", stage)
                )
                error_message = (
                    f"{report.get('error_type', 'Exception')}: "
                    f"{report.get('error_message', 'Unknown error')}"
                )
                if report.get("error_type") in {
                    "LLMTruncatedError",
                    "DeployTruncatedError",
                    "GeminiTruncatedError",
                    "TruncatedResponseError",
                }:
                    error_message += (
                        " Output hit the generation token cap; the "
                        "incomplete output was rejected and not retried "
                        "unchanged. See handoff_validation.json for the "
                        "token metrics (done_reason/finish_reason)."
                    )
                _log_agent(
                    agent_id,
                    agent_name,
                    agent_obj,
                    stage_start,
                    err=error_message,
                )
                raise RuntimeError(
                    f"Agent execution failed at stage '{stage}' "
                    f"({error_message}). "
                    "See handoff_validation.json for details."
                )

            if report.get("status") == "BLOCKED":
                raise RuntimeError(
                    f"Handoff blocked at stage '{stage}'. "
                    "See handoff_validation.json for validation details."
                )

            return output

        try:
            logger.info("Starting job %s (demo=%s, episode=%s)", job_id, demo, episode_id)

            t0 = time.perf_counter()
            manager = _execute_validated("manager", team["studio_manager"], base_payload)
            manager = _lock_manager_brief(manager, seed_topic)
            self._save(job_dir, "00_studio_brief.json", manager)
            artifacts["studio_brief"] = manager
            _log_agent("00", "Studio Director", team["studio_manager"], t0)
            logger.info("Studio Manager completed")

            t0 = time.perf_counter()
            scout = _execute_validated("scout", team["trend_scout"], {**base_payload, "studio_brief": manager})
            # Lock the original user topic. Scout may improve the angle,
            # but it cannot replace the requested subject.
            if seed_topic:
                scout["topic"] = seed_topic
                current_topic = seed_topic
            else:
                current_topic = str(scout.get("topic") or "")
            self._save(job_dir, "01_idea.json", scout)
            artifacts["idea"] = scout
            _log_agent("01", "Trend Scout", team["trend_scout"], t0)
            logger.info("Trend Scout completed")

            t0 = time.perf_counter()
            research = _execute_validated("research", team["researcher"], {**base_payload, "idea": scout})
            self._save(job_dir, "02_research.json", research)
            artifacts["research"] = research
            _log_agent("02", "Researcher", team["researcher"], t0)
            logger.info("Researcher completed")

            t0 = time.perf_counter()
            fact_check = _execute_validated("fact_check", team["fact_checker"], {
                "idea": scout,
                "research": research,
                "source_policy": "Never claim sources have been opened unless verified."
            })
            self._save(job_dir, "03_fact_check.json", fact_check)
            artifacts["fact_check"] = fact_check
            _log_agent("03", "Fact Checker", team["fact_checker"], t0)
            logger.info("Fact Checker completed: %s", fact_check.get("verdict", "unknown"))

            # Quality Gate 1: reject unsafe or unrecognized fact-check results.
            verdict = fact_check.get("verdict")

            if verdict == "NEEDS_REVISION":
                raise RuntimeError(
                    "Quality Gate blocked production: Fact Checker requires revision. "
                    "Review outputs/03_fact_check.json before retrying."
                )

            if verdict not in {"PASS_WITH_SOURCES", "NEEDS_HUMAN_SOURCE_REVIEW"}:
                raise RuntimeError(
                    f"Quality Gate blocked production: unrecognized fact-check verdict: {verdict!r}"
                )

            if verdict == "NEEDS_HUMAN_SOURCE_REVIEW":
                logger.warning(
                    "Human source review required. Draft may continue, but publication remains blocked."
                )

            script_payload = {
                **base_payload,
                "idea": scout,
                "research": research,
                "fact_check": fact_check,
                "safe_wording": fact_check.get("safe_wording", []),
                "must_avoid": fact_check.get("claims_that_must_not_be_used", []),
            }
            t0 = time.perf_counter()
            script = _execute_validated("script", team["scriptwriter"], script_payload)
            script_text = str(script.get("narration", "")).strip()
            measured_words = word_count(script_text)
            script["measured_word_count"] = measured_words
            script["target_word_range"] = [
                self.settings.get("target_words_min", 185),
                self.settings.get("target_words_max", 218),
            ]
            script["word_count_in_range"] = (
                self.settings.get("target_words_min", 185)
                <= measured_words
                <= self.settings.get("target_words_max", 218)
            )
            self._save(job_dir, "04_script.json", script)
            (job_dir / "narration.txt").write_text(script_text + "\n", encoding="utf-8")
            artifacts["script"] = script
            _log_agent("04", "Scriptwriter", team["scriptwriter"], t0)
            logger.info("Scriptwriter completed (%s words)", measured_words)

            t0 = time.perf_counter()
            storyboard = _execute_validated("storyboard", team["creative_director"], {
                "idea": scout,
                "script": script,
                "target_duration_seconds": self.settings.get("target_duration_seconds", 80),
                "target_duration_min_seconds": self.settings.get("target_duration_min_seconds"),
                "target_duration_max_seconds": self.settings.get("target_duration_max_seconds"),
                "visual_style": self.settings.get("visual_style", "rich_illustrated_cartoon_explainer"),
            })
            self._save(job_dir, "05_storyboard.json", storyboard)
            artifacts["storyboard"] = storyboard
            _log_agent("05", "Creative Director", team["creative_director"], t0)
            logger.info("Creative Director completed (%s scenes)", len(storyboard.get("scenes", [])))

            t0 = time.perf_counter()
            animation = _execute_validated("animation", team["animator"], {"storyboard": storyboard, "settings": self.settings})
            self._save(job_dir, "06_animation_plan.json", animation)
            artifacts["animation_plan"] = animation
            _log_agent("06", "3D Animator", team["animator"], t0)

            t0 = time.perf_counter()
            voice = _execute_validated("voice", team["voice_director"], {
                "script": script,
                "target_duration_seconds": self.settings.get("target_duration_seconds", 80),
                "target_duration_min_seconds": self.settings.get("target_duration_min_seconds"),
                "target_duration_max_seconds": self.settings.get("target_duration_max_seconds"),
            })
            spoken_text = str(voice.get("spoken_text", script_text)).strip()
            (job_dir / "voiceover.txt").write_text(spoken_text + "\n", encoding="utf-8")
            artifacts["voice_plan"] = voice
            _log_agent("07", "Voice Director", team["voice_director"], t0)

            # Audio production: never synthesize audio in demo mode.
            audio_report = None
            audio_generated = False
            measured_audio_duration = None
            audio_dir = job_dir / "audio"

            if demo:
                voice["tts_status"] = "SKIPPED_DEMO_MODE"
            else:
                audio_cfg = self.settings.get("audio", {})
                production_cfg = self.settings.get("production", {})
                audio_voice = audio_cfg.get("voice", "alba")
                audio_language = str(
                    audio_cfg.get("language", self.settings.get("language", "English"))
                ).lower()
                duration_target = float(
                    self.settings.get("target_duration_seconds", 80)
                )
                duration_min = self.settings.get("target_duration_min_seconds")
                duration_max = self.settings.get("target_duration_max_seconds")

                if (duration_min is None) != (duration_max is None):
                    raise ValueError(
                        "Both target_duration_min_seconds and "
                        "target_duration_max_seconds must be configured together."
                    )

                if duration_min is not None:
                    duration_min = float(duration_min)
                    duration_max = float(duration_max)
                    if duration_min <= 0 or duration_max < duration_min:
                        raise ValueError("Invalid audio duration bounds.")

                duration_tolerance = float(
                    audio_cfg.get("duration_tolerance_seconds", 5)
                )

                try:
                    if not audio_cfg.get("enabled", True):
                        raise RuntimeError("Audio generation disabled by configuration")

                    audio_engine = AudioEngine(
                        voice=audio_voice,
                        language=audio_language,
                        ffmpeg_path=audio_cfg.get(
                            "ffmpeg_path",
                            production_cfg.get("ffmpeg_binary", "ffmpeg"),
                        ),
                        ffprobe_path=audio_cfg.get("ffprobe_path", "ffprobe"),
                        device=audio_cfg.get("device", "cpu"),
                        quantize=audio_cfg.get("quantize", False),
                        temperature=audio_cfg.get("temperature", 0.7),
                        speech_rate=audio_cfg.get("speech_rate", 0.92),
                        target_lufs=audio_cfg.get("target_lufs", -16.0),
                        true_peak_dbfs=audio_cfg.get("true_peak_dbfs", -1.5),
                    )

                    audio_report = audio_engine.run_full_pipeline(
                        narration_text=spoken_text,
                        output_dir=audio_dir,
                        episode_id=episode_id or job_id,
                        generate_comparison=False,
                        target_duration_seconds=(
                            None if duration_min is not None else duration_target
                        ),
                        duration_tolerance_seconds=duration_tolerance,
                        target_duration_min_seconds=duration_min,
                        target_duration_max_seconds=duration_max,
                    )

                    if not isinstance(audio_report, dict):
                        raise TypeError(
                            "AudioEngine returned an invalid report type"
                        )

                except Exception as exc:
                    audio_disabled = not audio_cfg.get("enabled", True)

                    if audio_disabled:
                        logger.info("Audio generation skipped by configuration")
                    else:
                        logger.exception(
                            "Audio production failed; continuing pipeline"
                        )

                    audio_report = {
                        "episode_id": episode_id or job_id,
                        "voice": audio_voice,
                        "language": audio_language,
                        "success": False,
                        "quality_passed": False,
                        "failure_stage": (
                            "audio_disabled" if audio_disabled else "audio_engine"
                        ),
                        "error": (
                            f"{type(exc).__name__}: {exc}"
                        ),
                        "final_wav": None,
                        "final_mp3": None,
                    }

                self._save(job_dir, "07_audio_report.json", audio_report)

                final_wav = Path(audio_report.get("final_wav") or "")
                final_mp3 = Path(audio_report.get("final_mp3") or "")

                audio_generated = bool(
                    audio_report.get("success")
                    and audio_report.get("quality_passed")
                    and final_wav.is_file()
                    and final_mp3.is_file()
                    and final_wav.stat().st_size > 0
                    and final_mp3.stat().st_size > 0
                )

                if audio_generated:
                    voice["tts_status"] = "AUDIO_GENERATED_AND_QC_PASSED"
                elif audio_report.get("failure_stage") == "audio_disabled":
                    voice["tts_status"] = "AUDIO_DISABLED_BY_CONFIG"
                elif audio_report.get("failure_stage") == "audio_engine":
                    voice["tts_status"] = "AUDIO_ENGINE_EXCEPTION"
                else:
                    voice["tts_status"] = "AUDIO_GENERATION_OR_QC_FAILED"

            if audio_generated and audio_report:
                try:
                    measured = float(
                        audio_report.get("stages", {})
                        .get("quality_check", {})
                        .get("duration_s")
                    )
                except (TypeError, ValueError):
                    measured = 0.0

                if measured > 0:
                    measured_audio_duration = measured
                    if self._fit_storyboard_to_duration(storyboard, measured):
                        self._save(job_dir, "05_storyboard.json", storyboard)
                        artifacts["storyboard"] = storyboard
                        logger.info(
                            "Storyboard synchronized to measured voiceover duration: %.3f s",
                            measured,
                        )

            self._save(job_dir, "07_voice_plan.json", voice)
            artifacts["audio_report"] = audio_report
            logger.info(
                "Audio production completed: generated=%s",
                audio_generated,
            )

            t0 = time.perf_counter()
            edit_plan = _execute_validated("editor", team["video_editor"], {
                "storyboard": storyboard,
                "script": script,
                "voice_plan": voice,
                "audio_report": audio_report,
                "voiceover_audio_path": (
                    str(audio_report.get("final_mp3"))
                    if audio_generated and audio_report else None
                ),
                "settings": self.settings,
            })
            self._save(job_dir, "08_edit_plan.json", edit_plan)
            self._write_srt(storyboard, job_dir / "subtitles_draft.srt")
            artifacts["edit_plan"] = edit_plan
            _log_agent("08", "Video Editor", team["video_editor"], t0)

            t0 = time.perf_counter()
            qc = _execute_validated("quality", team["quality_controller"], {
                "script": script,
                "research": research,
                "fact_check": fact_check,
                "storyboard": storyboard,
                "animation_plan": animation,
                "voice_plan": voice,
                "audio_report": audio_report,
                "audio_generated": audio_generated,
                "edit_plan": edit_plan,
                "publish_policy": self.settings.get("safety", {}),
            })
            enforced_blockers = []

            if research.get("source_status") != "verified":
                enforced_blockers.append("Source verification is not recorded as verified.")

            if not demo and not audio_generated:
                enforced_blockers.append(
                    "Voiceover audio was not generated successfully or did not pass audio QC."
                )

            if demo:
                enforced_blockers.append(
                    "Audio generation was skipped because this is a demo run."
                )

            enforced_blockers.append(
                "A final MP4 has not yet been rendered and checked."
            )
            enforced_blockers.append(
                "YouTube upload is disabled until credentials and release approval are configured."
            )

            # Human review remains mandatory. Audio failure is a hard blocker.
            if qc.get("status") == "BLOCKED" or (not demo and not audio_generated):
                qc["status"] = "BLOCKED"
            else:
                qc["status"] = "APPROVED_FOR_HUMAN_REVIEW"
            qc["enforced_blockers"] = enforced_blockers
            qc["auto_publish_allowed"] = False
            self._save(job_dir, "09_quality_report.json", qc)
            artifacts["quality_report"] = qc
            _log_agent("09", "Quality Controller", team["quality_controller"], t0)

            t0 = time.perf_counter()
            metadata = _execute_validated("publisher", team["publisher"], {
                "topic": seed_topic or scout.get("topic", ""),
                "script": script,
                "idea": scout,
                "settings": self.settings,
            })
            metadata["publication_status"] = "DRAFT_ONLY_UPLOAD_NOT_CONFIGURED"
            self._save(job_dir, "10_youtube_metadata.json", metadata)
            artifacts["youtube_metadata"] = metadata
            _log_agent("10", "SEO & Publisher", team["publisher"], t0)

            t0 = time.perf_counter()
            analytics = _execute_validated("analyst", team["growth_analyst"], {"idea": scout, "script": script, "metadata": metadata})
            self._save(job_dir, "11_analytics_plan.json", analytics)
            artifacts["analytics_plan"] = analytics
            _log_agent("11", "Growth Analyst", team["growth_analyst"], t0)

            job_duration = time.perf_counter() - job_start_time

            handoff_statuses = [
                item.get("status") for item in handoff_reports
            ]
            expected_agent_count = 12
            passed_count = handoff_statuses.count("PASS")
            warning_count = handoff_statuses.count("WARNING")
            blocked_count = handoff_statuses.count("BLOCKED")
            validated_count = passed_count + warning_count
            invalid_count = len(handoff_statuses) - (
                passed_count + warning_count + blocked_count
            )
            all_agents_executed = len(handoff_reports) == expected_agent_count

            handoff_summary = {
                "agent_count": len(handoff_reports),
                "passed_count": passed_count,
                "warning_count": warning_count,
                "blocked_count": blocked_count,
                "validated_count": validated_count,
                "invalid_count": invalid_count,
                "revision_attempt_count": sum(
                    item.get("revision_attempts", 0)
                    for item in handoff_reports
                ),
                "all_agents_executed": all_agents_executed,
                "all_agents_validated": (
                    all_agents_executed
                    and validated_count == expected_agent_count
                ),
                "all_handoffs_passed": (
                    all_agents_executed
                    and passed_count == expected_agent_count
                ),
            }
            artifacts["handoff_validation"] = {
                "reports": handoff_reports,
                "summary": handoff_summary,
            }

            package = {
                "job_id": job_id,
                "episode_id": episode_id,
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                "topic": seed_topic or scout.get("topic", ""),
                "pillar": scout.get("pillar", seed_pillar),
                "mode": "demo" if demo else run_mode,
                "status": (
                    "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"
                    if demo
                    else (
                        "BLOCKED"
                        if qc.get("status") == "BLOCKED"
                        else "DRAFT_READY_FOR_HUMAN_REVIEW"
                    )
                ),
                "quality_status": qc.get("status"),
                "handoff_validation": handoff_summary,
                "duration_seconds": (
                    round(measured_audio_duration, 2)
                    if measured_audio_duration is not None
                    else self._estimate_content_duration(
                        storyboard,
                        self.settings.get("target_duration_seconds", 80),
                    )
                ),
                "processing_duration_seconds": round(job_duration, 2),
                "duration_source": (
                    "measured_voiceover_audio"
                    if measured_audio_duration is not None
                    else "storyboard_estimate"
                ),
                "video_rendered": False,
                "voiceover_generated": audio_generated,
                "voiceover_audio_path": (
                    str(Path(audio_report["final_mp3"]).relative_to(self.root))
                    if audio_generated and audio_report else None
                ),
                "audio_quality_passed": bool(
                    audio_report and audio_report.get("quality_passed")
                ),
                "youtube_uploaded": False,
                "job_directory": str(job_dir.relative_to(self.root)),
                "next_actions": [
                    "Verify source links and factual claims.",
                    "Generate an 8-second Blender preview and inspect it.",
                    *(
                        []
                        if audio_generated
                        else ["Generate voiceover audio and pass audio quality checks."]
                    ),
                    "Assemble and QC the final 9:16 MP4.",
                    "Configure YouTube API and explicitly enable publication only after release checks."
                ],
            }
            self._save(job_dir, "package_index.json", package)

            # Record completion and drafts in SQLite
            if self.db:
                try:
                    self.db.complete_job(
                        job_id=job_id,
                        quality_status=qc.get("status", "APPROVED_FOR_HUMAN_REVIEW"),
                        quality_score=qc.get("score_out_of_100", 70),
                        word_count=measured_words,
                        duration_seconds=round(job_duration, 2),
                    )
                    self.db.create_publishing_drafts(
                        job_id=job_id,
                        episode_id=episode_id,
                        title=metadata.get("title", seed_topic or scout.get("topic", "")),
                        caption=metadata.get("description", ""),
                    )
                except Exception as exc:
                    logger.warning("Database job completion tracking failed: %s", exc)

            logger.info("Job completed with status %s in %.2fs", package["status"], job_duration)
            return {"package": package, "artifacts": artifacts}

        except Exception as exc:
            job_duration = time.perf_counter() - job_start_time
            logger.exception("Job failed")
            error = {
                "job_id": job_id,
                "episode_id": episode_id,
                "status": "FAILED",
                "error": str(exc),
                "error_type": type(exc).__name__,
                "handoff_validation": {
                    "reports": handoff_reports,
                    "warning_count": sum(
                        item.get("status") == "WARNING"
                        for item in handoff_reports
                    ),
                    "blocked_count": sum(
                        item.get("status") == "BLOCKED"
                        for item in handoff_reports
                    ),
                    "failed_count": sum(
                        item.get("status") == "FAILED"
                        for item in handoff_reports
                    ),
                    "execution_attempt_count": sum(
                        item.get("execution_attempts", 0)
                        for item in handoff_reports
                    ),
                    "revision_attempt_count": sum(
                        item.get("revision_attempts", 0)
                        for item in handoff_reports
                    ),
                },
                "duration_seconds": round(job_duration, 2),
                "processing_duration_seconds": round(job_duration, 2),
                "job_directory": str(job_dir.relative_to(self.root)),
                "log_file": str(log_path.relative_to(self.root)),
            }
            self._save(job_dir, "error.json", error)
            if self.db:
                try:
                    self.db.fail_job(job_id=job_id, error_message=str(exc), duration_seconds=round(job_duration, 2))
                except Exception as e:
                    logger.warning("Database job failure tracking failed: %s", e)
            return error
        finally:
            logger.removeHandler(handler)
            handler.close()

    def get_status(self) -> dict[str, Any]:
        jobs = []
        for folder in sorted(self.outputs.iterdir(), reverse=True):
            if not folder.is_dir():
                continue
            index = folder / "package_index.json"
            error = folder / "error.json"
            if index.exists():
                try:
                    data = json.loads(index.read_text(encoding="utf-8"))
                    jobs.append({k: data.get(k) for k in ["job_id", "episode_id", "topic", "pillar", "status", "quality_status", "job_directory"]})
                except json.JSONDecodeError:
                    continue
            elif error.exists():
                try:
                    jobs.append(json.loads(error.read_text(encoding="utf-8")))
                except json.JSONDecodeError:
                    continue

        status_result: dict[str, Any] = {
            "studio": self.settings.get("studio_name", "Curiosity Lab"),
            "jobs": jobs[:20]
        }
        if self.db:
            try:
                status_result["database_summary"] = self.db.get_dashboard_summary()
            except Exception as exc:
                status_result["database_error"] = str(exc)

        return status_result
