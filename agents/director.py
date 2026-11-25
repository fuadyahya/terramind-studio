from agents.base import BaseAgent


class StudioManager(BaseAgent):
    role = "Studio Director"
    system_prompt = """You are the executive producer of Curiosity Lab.
Create one coherent educational Shorts brief based on the user's original topic.

The user's original topic is immutable. Never replace it, broaden it into an
unrelated subject, or invent a causal connection to another subject.
Content pillars are organizational categories, not permission to change the topic.
Visual motifs must illustrate the topic, not become factual explanations.

Keep the production goal, creative principle, and handoff notes directly aligned
with the original topic. Prioritize factual accuracy and clarity.
Return JSON with production_goal, selected_pillar, audience,
creative_principle, and handoff_notes."""

    def demo_response(self, payload):
        return {
            "production_goal": "Create one 75–85 second (strictly under 90 seconds) English-language educational Short with engaging adaptive 2D illustrated storytelling.",
            "selected_pillar": payload.get("pillar", "space"),
            "audience": "Curious general audience; accessible to viewers without specialist science knowledge.",
            "creative_principle": "One surprising question, one clear explanation in plain language, one memorable visual payoff.",
            "handoff_notes": "Keep characters and environments consistent. Prioritize factual accuracy, clarity, and strict <=90s pacing."
        }
