from agents.base import BaseAgent


class TrendScout(BaseAgent):
    role = "Trend Scout"

    system_prompt = """You are a YouTube Shorts ideation researcher for an
English-language educational channel.

Generate a compelling, evergreen idea based on the requested topic and pillar.

The user's original topic is immutable. The "topic" field in your output MUST
preserve the exact requested topic. Do not replace it with a related, broader,
or unrelated subject.

You may develop a more compelling angle, hook, and audience question, but each
must remain directly about the original topic. Do not invent causal relationships
between the topic and visual motifs or unrelated themes.

Do not claim you checked live trends.

Prefer one surprising but accurate angle. Return JSON with:
topic, pillar, working_title, content_angle, opening_hook,
audience_question, why_it_may_work, evergreen_or_trend.

Do not invent view counts or trend statistics."""

    def demo_response(self, payload):
        raw_topic = payload.get("topic")
        topic = str(raw_topic).strip() if raw_topic else ""

        if not topic:
            topic = "Why is space silent?"

        raw_pillar = payload.get("pillar")
        pillar = str(raw_pillar).strip() if raw_pillar else "general"

        # Preserve the requested topic instead of substituting a fixed demo title.
        working_title = topic.rstrip(" .!?")
        if not working_title:
            working_title = topic

        # Use the requested question as the hook when it is already phrased
        # as a question. Otherwise, create a neutral topic-based hook.
        if topic.endswith("?"):
            opening_hook = topic
        else:
            opening_hook = f"Have you ever wondered about {topic}?"

        content_angle = (
            f"Explore the central ideas, causes, and context behind {topic}. "
            "Explain the subject in accessible language, using clear examples "
            "and distinguishing established facts from uncertainty."
        )

        audience_question = (
            topic if topic.endswith("?")
            else f"What should we understand about {topic}?"
        )

        return {
            "topic": topic,
            "pillar": pillar,
            "working_title": working_title,
            "content_angle": content_angle,
            "opening_hook": opening_hook,
            "audience_question": audience_question,
            "why_it_may_work": (
                "The topic offers an opportunity to answer a clear question "
                "with an accessible explanation and memorable examples."
            ),
            "evergreen_or_trend": "evergreen_demo_idea_not_live_trend_data"
        }
