from __future__ import annotations

from typing import Any

from core.llm import OllamaClient
from core.utils import parse_json_response


class BaseAgent:
    role = "Base Agent"
    system_prompt = "Return one valid JSON object only."

    def __init__(self, llm: OllamaClient | None = None, demo: bool = False):
        self.llm = llm
        self.demo = demo

    def execute(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.demo:
            return self.demo_response(payload)
        if self.llm is None:
            raise RuntimeError(f"{self.role}: LLM provider is not configured")
        if hasattr(self.llm, "set_agent_context"):
            self.llm.set_agent_context(self.role)
        raw = self.llm.chat_json(self.system_prompt, payload)
        return parse_json_response(raw)

    def demo_response(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError(f"Demo response is not implemented for {self.role}")
