"""Story Architect Agent for TerraMind Phase 2 Story Engine."""
from __future__ import annotations

from typing import Any

from agents.base import BaseAgent
from core.story_engine import build_story_blueprint, classify_story_request


class StoryArchitect(BaseAgent):
    role = "Story Architect"

    system_prompt = """You are TerraMind's Story Architect.

Design a tightly paced 6-beat vertical short narrative (<= 90 seconds, 135-185 spoken words)
that balances emotional resonance with strict epistemic honesty.

You MUST label every beat and claim with exactly one of:
- VERIFIED_FACT
- TRADITIONAL_ACCOUNT
- HISTORICAL_INTERPRETATION
- FICTIONAL_RECONSTRUCTION

Never present folklore, myth, parable, or original fictional drama as proven scientific
or documentary fact. Return valid JSON with keys:
story_subtype, setting, characters_or_subjects, beats, disclosure."""

    def execute(self, payload: dict[str, Any]) -> dict[str, Any]:
        topic = str(payload.get("topic") or "").strip()
        req_sub = payload.get("story_subtype")
        research = payload.get("research") or {}
        target_dur = float(payload.get("target_duration_seconds") or 68.0)

        llm_bp: dict[str, Any] | None = None
        if not self.demo and self.llm is not None:
            cls = classify_story_request(topic, requested_subtype=req_sub)
            user_prompt = {
                "topic": topic,
                "classified_profile": cls,
                "target_duration_seconds": target_dur,
                "research_sources": (research.get("scholarly_sources") or [])[:5],
                "research_claims": (research.get("key_claims") or [])[:6],
                "required_beats": 6,
            }
            try:
                raw = self.llm.generate_json(self.system_prompt, user_prompt)
                if isinstance(raw, dict):
                    llm_bp = raw
            except Exception:
                llm_bp = None

        return build_story_blueprint(
            topic,
            requested_subtype=req_sub,
            research=research,
            target_duration_seconds=target_dur,
            llm_blueprint=llm_bp,
        )

    def demo_response(self, payload: dict[str, Any]) -> dict[str, Any]:
        topic = str(payload.get("topic") or "Untitled Story").strip()
        return build_story_blueprint(
            topic,
            requested_subtype=payload.get("story_subtype"),
            research=payload.get("research") or {},
            target_duration_seconds=float(payload.get("target_duration_seconds") or 68.0),
        )
