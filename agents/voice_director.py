from agents.base import BaseAgent
from core.duration_policy import TARGET_DURATION_SECONDS
from core.storytelling import build_script_segments


class VoiceDirector(BaseAgent):
    role = "Voice Director"

    system_prompt = """You are an expressive narration and voice-direction specialist
for an educational storytelling channel.

CRITICAL TEXT PRESERVATION:
- Preserve the Scriptwriter narration verbatim; never treat spoken_text as a field to rewrite, summarize, or annotate.
- To avoid redundant token generation, set spoken_text to "" — Python deterministically restores spoken_text verbatim from the Scriptwriter narration.
- Put all performance instructions in separate metadata fields (voice_profile, pronunciation_dictionary, pacing_notes, delivery_map, tts_status).
- Keep pacing_notes and delivery_map concise and specific to the actual narration.

VOICE IDENTITY:
An excited storyteller: warm, curious, expressive, confident, and conversational.
Energetic but never shouting. Avoid monotonous delivery and artificial excitement.

STORY DELIVERY:
1. HOOK: Start with immediate curiosity and energetic articulation.
2. CURIOSITY GAP: Build anticipation and invite the listener to wonder.
3. EXPLANATION: Sound confident and clear, with natural variation in pace.
4. REVELATION: Build emphasis, slow slightly, and let the key insight land.
5. CLOSING: Deliver the final takeaway warmly and deliberately.

Use selective emphasis and strategic pauses. Avoid excessive pauses or rushing.
Make pacing_notes practical and specific to the actual narration.

Pocket TTS may not support direct emotion controls. These directions are
performance guidance, not a guarantee of synthesized emotional expression.

Return one compact JSON object containing:
voice_profile, spoken_text, pronunciation_dictionary, pacing_notes,
delivery_map, and tts_status.

Keep the JSON concise (under 400 tokens):
- spoken_text MUST be "" (empty string; Python restores the full narration verbatim).
- pacing_notes: 3-4 brief strings (max 12 words each).
- delivery_map: exactly 5 brief items (HOOK, CURIOSITY GAP, EXPLANATION, REVELATION, CLOSING), each with short 2-6 word values for section, delivery, pace, emphasis, and pause_guidance.
- pronunciation_dictionary: only unusual technical terms (max 6 entries, or empty object {}).

Do not claim that audio has been generated."""

    @staticmethod
    def _preserve_script_narration(output, payload):
        """Keep Scriptwriter narration as the authoritative spoken text."""
        if not isinstance(output, dict):
            raise TypeError("VoiceDirector output must be a dictionary.")

        script = payload.get("script", {})
        if not isinstance(script, dict):
            script = {}

        narration = script.get("narration", "")
        if not isinstance(narration, str):
            narration = str(narration or "")

        # Voice direction belongs in metadata. The spoken text must remain
        # exactly as authored by Scriptwriter.
        output["spoken_text"] = narration
        target_dur = float(
            script.get("duration_target_seconds")
            or payload.get("target_duration_seconds")
            or TARGET_DURATION_SECONDS
        )
        segments = build_script_segments(narration, target_duration_seconds=target_dur, scene_count=6)
        output["segment_delivery_plan"] = [
            {
                "segment_number": seg["segment_number"],
                "role": seg["role"],
                "delivery_intention": seg["delivery_intention"],
                "tts_controls": seg["tts_controls"],
            }
            for seg in segments
        ]
        output["direction_is_guidance_only"] = True
        output["pocket_tts_capabilities"] = {
            "supported_cli_controls": [
                "--temperature",
                "--eos-threshold",
                "--frames-after-eos",
                "--sampler-decode-steps",
            ],
            "native_emotion_tags_supported": False,
            "note": (
                "Pocket TTS does not provide emotion tags; storyteller delivery "
                "uses calibrated per-segment --temperature, --eos-threshold, "
                "--frames-after-eos, pronunciation preprocessing, and broadcast mastering."
            ),
        }

        return output

    def execute(self, payload):
        output = super().execute(payload)
        return self._preserve_script_narration(output, payload)

    def demo_response(self, payload):
        script = payload.get("script", {})
        narration = str(script.get("narration", ""))

        return {
            "voice_profile": (
                "American English; excited storyteller; warm, curious, "
                "expressive, confident, and conversational. "
                "Energetic but never shouted."
            ),
            "spoken_text": narration,
            "pronunciation_dictionary": {
                "vacuum": "VAK-yoom",
                "universe": "YOO-nuh-vurs",
            },
            "pacing_notes": [
                "Open with immediate curiosity and energetic articulation.",
                "Build anticipation during the curiosity gap without rushing.",
                "Vary pace naturally through the explanation.",
                "Emphasize the central revelation, then leave a short beat.",
                "Deliver the final takeaway warmly and deliberately.",
            ],
            "delivery_map": [
                {
                    "section": "HOOK",
                    "delivery": "Intriguing, energetic, and direct",
                    "pace": "Brisk but clear",
                    "emphasis": "The surprising question or key phrase",
                    "pause_guidance": "Brief beat after the hook",
                },
                {
                    "section": "CURIOSITY GAP",
                    "delivery": "Playful anticipation",
                    "pace": "Moderate, with varied phrasing",
                    "emphasis": "The question that keeps viewers curious",
                    "pause_guidance": "Short pause before the explanation",
                },
                {
                    "section": "EXPLANATION",
                    "delivery": "Confident and conversational",
                    "pace": "Steady, with natural variation",
                    "emphasis": "Important concepts and concrete examples",
                    "pause_guidance": "Small pauses between major ideas",
                },
                {
                    "section": "REVELATION",
                    "delivery": "Build anticipation, then land the insight",
                    "pace": "Slightly slower on the key reveal",
                    "emphasis": "The central insight",
                    "pause_guidance": "Brief beat before the reveal",
                },
                {
                    "section": "CLOSING",
                    "delivery": "Warm and memorable",
                    "pace": "Deliberate; do not rush",
                    "emphasis": "The final takeaway",
                    "pause_guidance": "Natural finish",
                },
            ],
            "tts_status": "TEXT_PREPARED_AUDIO_NOT_GENERATED",
            "direction_is_guidance_only": True,
        }
