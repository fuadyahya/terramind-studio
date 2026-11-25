import json

from agents.voice_director import VoiceDirector


class FakeLLM:
    def __init__(self, response):
        self.response = response

    def chat_json(self, system_prompt, payload):
        assert "never treat spoken_text" in system_prompt
        return json.dumps(self.response)


def test_voice_director_preserves_complete_script_verbatim():
    narration = (
        "Imagine a world with many languages. "
        "People migrated across continents. "
        "Communities developed different ways of speaking. "
        "That is why linguistic diversity exists."
    )

    response = {
        "spoken_text": "Imagine a world with one language.",
        "voice_profile": "Excited storyteller",
        "pacing_notes": ["Build curiosity", "Slow down for the reveal"],
        "delivery_map": [{"section": "HOOK", "pace": "Brisk"}],
        "tts_status": "TEXT_PREPARED_AUDIO_NOT_GENERATED",
    }

    director = VoiceDirector(llm=FakeLLM(response))
    output = director.execute({"script": {"narration": narration}})

    assert output["spoken_text"] == narration
    assert output["voice_profile"] == "Excited storyteller"
    assert output["pacing_notes"] == ["Build curiosity", "Slow down for the reveal"]
    assert output["delivery_map"][0]["section"] == "HOOK"


def test_voice_director_restores_missing_spoken_text():
    narration = "The original narration must remain unchanged."

    response = {
        "voice_profile": "Warm and curious",
        "pacing_notes": ["Natural variation"],
    }

    director = VoiceDirector(llm=FakeLLM(response))
    output = director.execute({"script": {"narration": narration}})

    assert output["spoken_text"] == narration


def test_voice_director_preserves_exact_whitespace_and_punctuation():
    narration = "First sentence!  Second sentence?\nFinal sentence."

    output = VoiceDirector._preserve_script_narration(
        {"spoken_text": "Rewritten text."},
        {"script": {"narration": narration}},
    )

    assert output["spoken_text"] == narration


def test_voice_director_demo_preserves_script():
    narration = "A complete narration for the demo."

    director = VoiceDirector(demo=True)
    output = director.execute({"script": {"narration": narration}})

    assert output["spoken_text"] == narration
    assert output["direction_is_guidance_only"] is True
