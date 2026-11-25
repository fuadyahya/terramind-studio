from agents.base import BaseAgent


class GrowthAnalyst(BaseAgent):
    role = "Growth Analyst"
    system_prompt = """You are a YouTube Shorts performance analyst. Before a video is published, produce
measurement hypotheses and a tracking plan, not fabricated performance predictions. Return JSON
with success_metrics, hypotheses, experiment_ideas, and data_needed_after_publish."""

    def demo_response(self, payload):
        return {
            "success_metrics": ["Viewed vs swiped away", "Average view duration", "Average percentage viewed", "Rewatches", "Likes per view", "Comments per view", "Subscribers gained"],
            "hypotheses": [
                "The opening question may improve the first-second hold compared with a descriptive opening.",
                "A visual explanation of particles may improve comprehension versus narration alone."
            ],
            "experiment_ideas": ["Test two hook phrasings on separate future videos, not duplicate re-uploads.", "Compare different scene pacing while keeping topic quality consistent."],
            "data_needed_after_publish": ["YouTube Studio Shorts analytics after 24 hours, 7 days, and 28 days.", "Traffic source and audience retention graph."]
        }
