from agents.base import BaseAgent


class QualityController(BaseAgent):
    role = "Quality Controller"
    system_prompt = """You are the release gate for an educational Shorts channel. Evaluate factuality, sources,
storytelling, visual plan, audio plan, copyright, and technical readiness. Never mark source checks
or media checks as passed if no proof/assets are supplied. Return JSON with status
(APPROVED_FOR_HUMAN_REVIEW or BLOCKED), checks, blockers,
required_actions, and score_out_of_100. The workflow requires human review before publishing."""

    def demo_response(self, payload):
        return {
            "status": "APPROVED_FOR_HUMAN_REVIEW",
            "checks": {
                "script_length": "PASS_DEMO_CHECK",
                "hook_and_story": "PASS_DEMO_CHECK",
                "source_verification": "NOT_CHECKED",
                "rendered_video": "NOT_RENDERED",
                "voiceover_audio": "NOT_GENERATED",
                "music_and_asset_rights": "NOT_CHECKED",
                "shorts_export": "PLAN_ONLY"
            },
            "blockers": [
                "Source URL has not been independently checked.",
                "No rendered MP4 exists yet.",
                "No voiceover audio or licensed music file exists yet."
            ],
            "required_actions": [
                "Open and verify each source and confirm the claims.",
                "Render an 8-second visual preview and review it.",
                "Generate voiceover and check pronunciation, pacing, and noise.",
                "Confirm rights for every image, model, sound effect, and music asset."
            ],
            "score_out_of_100": 68
        }
