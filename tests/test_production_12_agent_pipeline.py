import json

from core.director import StudioDirector


class RecordingAgent:
    def __init__(self, name, output):
        self.name = name
        self.output = output
        self.calls = []

    def execute(self, payload):
        self.calls.append(payload)
        return self.output


class FakeAudioEngine:
    """Simulate successful audio production without external services."""

    def __init__(self, voice, language, ffmpeg_path, **kwargs):
        self.voice = voice
        self.language = language
        self.ffmpeg_path = ffmpeg_path
        self.extra_config = kwargs
        self.pipeline_kwargs = None
        self.__class__.last_instance = self

    def run_full_pipeline(
        self,
        narration_text,
        output_dir,
        episode_id,
        generate_comparison=False,
        **kwargs,
    ):
        self.pipeline_kwargs = kwargs
        output_dir.mkdir(parents=True, exist_ok=True)

        wav_path = output_dir / "final.wav"
        mp3_path = output_dir / "final.mp3"

        wav_path.write_bytes(b"MOCK_WAV_AUDIO")
        mp3_path.write_bytes(b"MOCK_MP3_AUDIO")

        minimum = kwargs.get("target_duration_min_seconds")
        maximum = kwargs.get("target_duration_max_seconds")
        tolerance = kwargs.get("duration_tolerance_seconds", 5)
        if minimum is not None and maximum is not None:
            duration_bounds = {
                "min": max(0.0, float(minimum) - float(tolerance)),
                "max": float(maximum) + float(tolerance),
            }
        elif kwargs.get("target_duration_seconds") is not None:
            target = float(kwargs["target_duration_seconds"])
            duration_bounds = {
                "min": max(0.0, target - float(tolerance)),
                "max": target + float(tolerance),
            }
        else:
            duration_bounds = {"min": 5.0, "max": 89.99}

        return {
            "success": True,
            "quality_passed": True,
            "final_wav": str(wav_path),
            "final_mp3": str(mp3_path),
            "episode_id": episode_id,
            "duration_bounds_seconds": duration_bounds,
            "mock_audio": True,
        }


def test_production_12_agent_pipeline_with_mock_audio(
    tmp_path,
    monkeypatch,
):
    import core.director as director_module

    monkeypatch.setattr(
        director_module,
        "AudioEngine",
        FakeAudioEngine,
    )

    (tmp_path / "logs").mkdir(parents=True)

    topic = "Earthquakes"

    narration = (
        "Earthquakes happen when stress builds up along geological faults "
        "and rocks suddenly move. This movement releases energy that travels "
        "through the Earth as seismic waves. These waves cause the ground "
        "to shake and can be recorded by seismic instruments. The location "
        "where an earthquake begins underground is called the focus, while "
        "the point directly above it at the surface is the epicenter. "
        "Earthquake size can be described using magnitude, while intensity "
        "describes the effects observed at different locations. Scientists "
        "study earthquake patterns to understand tectonic processes and "
        "improve hazard awareness. Although earthquakes cannot be predicted "
        "with certainty, monitoring and preparedness can reduce their risks. "
        "Understanding how faults move helps explain why the ground shakes."
    )

    script = {
        "title": "Why Earthquakes Happen",
        "narration": narration,
        "word_count": len(narration.split()),
    }

    storyboard = {
        "scenes": [{
            "scene_number": 1,
            "narration_segment": narration,
            "visual_description": "A geological fault showing movement",
            "duration_seconds": 55,
        }]
    }

    outputs = {
        "studio_manager": {
            "production_goal": "Create an educational science short",
            "selected_pillar": "science",
            "audience": "General audience",
            "creative_principle": "Clear and engaging",
            "handoff_notes": "Keep scientific explanations understandable",
        },
        "trend_scout": {
            "topic": topic,
            "working_title": "Why Earthquakes Happen",
            "content_angle": "Understanding geological fault movement",
            "opening_hook": "Why does the ground suddenly shake?",
            "audience_question": "What causes earthquakes?",
        },
        "researcher": {
            "research_question": "Why do earthquakes happen?",
            "key_claims": [
                "Earthquakes happen when stress is released along faults."
            ],
            "source_status": "verified",
            "scholarly_search_status": "COMPLETED",
            "relevant_source_count": 1,
            "scholarly_sources": [{
                "source_id": "doi:10.1234/earthquake-test",
                "title": "Earthquake rupture mechanisms",
                "doi": "10.1234/earthquake-test",
                "abstract": (
                    "This study investigates earthquake rupture mechanisms "
                    "and seismic fault processes."
                ),
            }],
        },
        "fact_checker": {
            "verdict": "PASS_WITH_SOURCES",
            # A PASS_WITH_SOURCES handoff must carry the assessed claim it
            # is passing: zero assessed claims can never satisfy the gate.
            "claim_assessments": [{
                "claim": (
                    "Earthquakes happen when stress is released along faults."
                ),
                "assessment": "ACCURATE",
                "reason": "Supported by the mapped seismology source.",
                "safe_wording": "",
            }],
            "evidence_assessments": [{
                "claim": (
                    "Earthquakes happen when stress is released along faults."
                ),
                "source_id": "doi:10.1234/earthquake-test",
                "classification": "SUPPORTS",
            }],
            "claim_accounting": {
                "research_claim_count": 1,
                "eligible_factual_claim_count": 1,
                "unresolved_count": 0,
                "claims_assessed_count": 1,
                "claims_verified_count": 1,
                "claims_rejected_count": 0,
                "insufficient_evidence": False,
            },
            "claims_assessed_count": 1,
            "issues": [],
            "safe_wording": [],
            "claims_that_must_not_be_used": [],
            "source_review_required": False,
        },
        "scriptwriter": script,
        "creative_director": storyboard,
        "animator": {
            "scene_count": 1,
            "scene_asset_plan": [{
                "scene_number": 1,
                "visual_asset": "geological_fault",
            }],
        },
        "voice_director": {
            "spoken_text": narration,
        },
        "video_editor": {
            "timeline": [{
                "scene_number": 1,
                "duration_seconds": 55,
            }],
        },
        "quality_controller": {
            "status": "APPROVED_FOR_HUMAN_REVIEW",
            "checks": {
                "script": True,
                "storyboard": True,
                "audio": True,
            },
            "blockers": [],
            "required_actions": [],
            "score_out_of_100": 85,
        },
        "publisher": {
            "title": script["title"],
            "description": narration + " Learn more about earthquake science.",
            "hashtags": ["#Earthquakes", "#Science", "#Shorts"],
            "tags": ["earthquake", "geology", "science"],
        },
        "growth_analyst": {
            "success_metrics": ["Audience retention"],
            "hypotheses": ["A strong opening improves retention"],
            "experiment_ideas": ["Compare two opening hooks"],
            "data_needed_after_publish": ["View duration"],
        },
    }

    team = {
        name: RecordingAgent(name, output)
        for name, output in outputs.items()
    }

    director = StudioDirector(
        tmp_path,
        {
            "database": {"enabled": False},
            "studio_name": "Production Integration Test",
            "target_words_min": 105,
            "target_words_max": 218,
            "target_duration_min_seconds": 75,
            "target_duration_max_seconds": 85,
            "content_pillars": ["science"],
            "llm": {"provider": "hybrid"},
            "audio": {
                "voice": "test_voice",
                "language": "English",
                "duration_tolerance_seconds": 5,
            },
            "production": {
                "ffmpeg_binary": "ffmpeg",
            },
        },
    )

    director._agent_team = lambda demo: team

    result = director.run(
        topic=topic,
        pillar="science",
        demo=False,
    )

    assert "package" in result, result
    assert "artifacts" in result

    package = result["package"]
    artifacts = result["artifacts"]

    # All 12 agents must execute exactly once.
    assert len(team) == 12

    for name, agent in team.items():
        assert len(agent.calls) == 1, (
            f"{name} executed {len(agent.calls)} times"
        )

    # Verify Production mode was actually selected.
    assert package["mode"] == "hybrid"

    # Verify duration range is passed from Director to AudioEngine.
    audio_kwargs = FakeAudioEngine.last_instance.pipeline_kwargs
    assert audio_kwargs["target_duration_seconds"] is None
    assert audio_kwargs["target_duration_min_seconds"] == 75
    assert audio_kwargs["target_duration_max_seconds"] == 85
    assert audio_kwargs["duration_tolerance_seconds"] == 5

    # Verify important handoff payloads.
    assert team["trend_scout"].calls[0]["studio_brief"] == outputs["studio_manager"]
    assert team["researcher"].calls[0]["idea"] == outputs["trend_scout"]
    assert team["fact_checker"].calls[0]["research"] == outputs["researcher"]

    assert team["scriptwriter"].calls[0]["research"] == outputs["researcher"]
    assert team["scriptwriter"].calls[0]["fact_check"] == outputs["fact_checker"]

    assert team["creative_director"].calls[0]["script"] == script
    assert team["animator"].calls[0]["storyboard"] == storyboard
    assert team["voice_director"].calls[0]["script"] == script
    assert team["video_editor"].calls[0]["storyboard"] == storyboard
    assert team["quality_controller"].calls[0]["edit_plan"] == outputs["video_editor"]
    assert team["publisher"].calls[0]["script"] == script
    assert team["growth_analyst"].calls[0]["metadata"] == outputs["publisher"]

    # All handoffs must pass in this verified-source scenario.
    handoff = artifacts["handoff_validation"]
    summary = handoff["summary"]
    reports = handoff["reports"]

    assert summary["agent_count"] == 12
    assert summary["all_agents_executed"] is True
    assert summary["all_agents_validated"] is True
    assert summary["all_handoffs_passed"] is True
    assert summary["passed_count"] == 12
    assert summary["validated_count"] == 12
    assert summary["warning_count"] == 0
    assert summary["blocked_count"] == 0
    assert summary["invalid_count"] == 0
    assert summary["revision_attempt_count"] == 0

    assert len(reports) == 12

    for report in reports:
        assert report["status"] == "PASS", (
            f"{report['stage']}: {report['issues']}"
        )
        assert report["revision_attempts"] == 0

    # Audio pipeline must succeed using the local mock.
    audio_report = artifacts["audio_report"]

    assert audio_report["success"] is True
    assert audio_report["quality_passed"] is True
    assert audio_report["mock_audio"] is True

    assert package["voiceover_generated"] is True
    assert package["audio_quality_passed"] is True

    assert artifacts["voice_plan"]["tts_status"] == (
        "AUDIO_GENERATED_AND_QC_PASSED"
    )

    # Production remains a draft, not a finished or uploaded video.
    assert package["status"] == "DRAFT_READY_FOR_HUMAN_REVIEW"
    assert package["video_rendered"] is False
    assert package["youtube_uploaded"] is False

    assert artifacts["quality_report"]["status"] == (
        "APPROVED_FOR_HUMAN_REVIEW"
    )

    blockers = artifacts["quality_report"]["enforced_blockers"]

    assert any("MP4" in item for item in blockers)
    assert any("YouTube upload" in item for item in blockers)

    # Verify persisted artifacts.
    job_dir = tmp_path / package["job_directory"]

    for filename in (
        "handoff_validation.json",
        "package_index.json",
        "07_audio_report.json",
        "09_quality_report.json",
        "10_youtube_metadata.json",
        "11_analytics_plan.json",
        "subtitles_draft.srt",
    ):
        assert (job_dir / filename).exists(), filename

    saved_validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    assert saved_validation["agent_count"] == 12
    assert saved_validation["warning_count"] == 0
    assert saved_validation["blocked_count"] == 0
    assert saved_validation["revision_attempt_count"] == 0

    saved_audio_report = json.loads(
        (job_dir / "07_audio_report.json").read_text()
    )
    assert saved_audio_report["duration_bounds_seconds"] == {
        "min": 70.0,
        "max": 90.0,
    }

    assert (job_dir / "audio" / "final.wav").is_file()
    assert (job_dir / "audio" / "final.mp3").is_file()


def test_production_warning_continues_all_12_agents(
    tmp_path,
    monkeypatch,
):
    import core.director as director_module

    monkeypatch.setattr(
        director_module,
        "AudioEngine",
        FakeAudioEngine,
    )

    (tmp_path / "logs").mkdir(parents=True)

    topic = "Earthquakes"

    narration = (
        "Earthquakes happen when stress builds up along geological faults "
        "and rocks suddenly move. This movement releases energy that travels "
        "through the Earth as seismic waves. These waves cause the ground "
        "to shake and can be recorded by seismic instruments. The location "
        "where an earthquake begins underground is called the focus, while "
        "the point directly above it at the surface is the epicenter. "
        "Earthquake size can be described using magnitude, while intensity "
        "describes the effects observed at different locations. Scientists "
        "study earthquake patterns to understand tectonic processes and "
        "improve hazard awareness. Although earthquakes cannot be predicted "
        "with certainty, monitoring and preparedness can reduce their risks. "
        "Understanding how faults move helps explain why the ground shakes."
    )

    script = {
        "title": "Why Earthquakes Happen",
        "narration": narration,
        "word_count": len(narration.split()),
    }

    storyboard = {
        "scenes": [{
            "scene_number": 1,
            "narration_segment": narration,
            "visual_description": "A geological fault showing movement",
            "duration_seconds": 55,
        }]
    }

    outputs = {
        "studio_manager": {
            "production_goal": "Create an educational science short",
            "selected_pillar": "science",
            "audience": "General audience",
            "creative_principle": "Clear and engaging",
            "handoff_notes": "Keep scientific explanations understandable",
        },
        "trend_scout": {
            "topic": topic,
            "working_title": "Why Earthquakes Happen",
            "content_angle": "Understanding geological fault movement",
            "opening_hook": "Why does the ground suddenly shake?",
            "audience_question": "What causes earthquakes?",
        },
        "researcher": {
            "research_question": "Why do earthquakes happen?",
            "key_claims": [
                "Earthquakes happen when stress is released along faults."
            ],
            "source_status": "candidate_not_checked",
        },
        "fact_checker": {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "claim_assessments": [],
            "evidence_assessments": [],
            "issues": [],
            "safe_wording": [],
            "claims_that_must_not_be_used": [],
            "source_review_required": False,
        },
        "scriptwriter": script,
        "creative_director": storyboard,
        "animator": {
            "scene_count": 1,
            "scene_asset_plan": [{
                "scene_number": 1,
                "visual_asset": "geological_fault",
            }],
        },
        "voice_director": {
            "spoken_text": narration,
        },
        "video_editor": {
            "timeline": [{
                "scene_number": 1,
                "duration_seconds": 55,
            }],
        },
        "quality_controller": {
            "status": "APPROVED_FOR_HUMAN_REVIEW",
            "checks": {
                "script": True,
                "storyboard": True,
                "audio": True,
            },
            "blockers": [],
            "required_actions": [],
            "score_out_of_100": 85,
        },
        "publisher": {
            "title": script["title"],
            "description": narration + " Learn more about earthquake science.",
            "hashtags": ["#Earthquakes", "#Science", "#Shorts"],
            "tags": ["earthquake", "geology", "science"],
        },
        "growth_analyst": {
            "success_metrics": ["Audience retention"],
            "hypotheses": ["A strong opening improves retention"],
            "experiment_ideas": ["Compare two opening hooks"],
            "data_needed_after_publish": ["View duration"],
        },
    }

    team = {
        name: RecordingAgent(name, output)
        for name, output in outputs.items()
    }

    director = StudioDirector(
        tmp_path,
        {
            "database": {"enabled": False},
            "studio_name": "Production Integration Test",
            "target_words_min": 105,
            "target_words_max": 250,
            "target_duration_seconds": 55,
            "content_pillars": ["science"],
            "llm": {"provider": "hybrid"},
            "audio": {
                "voice": "test_voice",
                "language": "English",
            },
            "production": {
                "ffmpeg_binary": "ffmpeg",
            },
        },
    )

    director._agent_team = lambda demo: team

    result = director.run(
        topic=topic,
        pillar="science",
        demo=False,
    )

    assert "package" in result, result
    assert "artifacts" in result

    package = result["package"]
    artifacts = result["artifacts"]

    # All 12 agents must execute exactly once.
    assert len(team) == 12

    for name, agent in team.items():
        assert len(agent.calls) == 1, (
            f"{name} executed {len(agent.calls)} times"
        )

    # Verify Production mode was actually selected.
    assert package["mode"] == "hybrid"

    # Verify important handoff payloads.
    assert team["trend_scout"].calls[0]["studio_brief"] == outputs["studio_manager"]
    assert team["researcher"].calls[0]["idea"] == outputs["trend_scout"]
    assert team["fact_checker"].calls[0]["research"] == outputs["researcher"]

    assert team["scriptwriter"].calls[0]["research"] == outputs["researcher"]
    assert team["scriptwriter"].calls[0]["fact_check"] == outputs["fact_checker"]

    assert team["creative_director"].calls[0]["script"] == script
    assert team["animator"].calls[0]["storyboard"] == storyboard
    assert team["voice_director"].calls[0]["script"] == script
    assert team["video_editor"].calls[0]["storyboard"] == storyboard
    assert team["quality_controller"].calls[0]["edit_plan"] == outputs["video_editor"]
    assert team["publisher"].calls[0]["script"] == script
    assert team["growth_analyst"].calls[0]["metadata"] == outputs["publisher"]

    # All handoffs must pass in this verified-source scenario.
    handoff = artifacts["handoff_validation"]
    summary = handoff["summary"]
    reports = handoff["reports"]

    assert summary["agent_count"] == 12
    assert summary["all_agents_validated"] is True
    assert summary["warning_count"] == 1
    assert summary["revision_attempt_count"] == 0

    assert len(reports) == 12

    for report in reports:
        expected_status = (
            "WARNING" if report["stage"] == "research" else "PASS"
        )
        assert report["status"] == expected_status, (
            f"{report['stage']}: {report['issues']}"
        )
        assert report["revision_attempts"] == 0

    # Audio pipeline must succeed using the local mock.
    audio_report = artifacts["audio_report"]

    assert audio_report["success"] is True
    assert audio_report["quality_passed"] is True
    assert audio_report["mock_audio"] is True

    assert package["voiceover_generated"] is True
    assert package["audio_quality_passed"] is True

    assert artifacts["voice_plan"]["tts_status"] == (
        "AUDIO_GENERATED_AND_QC_PASSED"
    )

    # Production remains a draft, not a finished or uploaded video.
    assert package["status"] == "DRAFT_READY_FOR_HUMAN_REVIEW"
    assert package["video_rendered"] is False
    assert package["youtube_uploaded"] is False

    assert artifacts["quality_report"]["status"] == (
        "APPROVED_FOR_HUMAN_REVIEW"
    )

    blockers = artifacts["quality_report"]["enforced_blockers"]

    assert any("MP4" in item for item in blockers)
    assert any("YouTube upload" in item for item in blockers)

    # Verify persisted artifacts.
    job_dir = tmp_path / package["job_directory"]

    for filename in (
        "handoff_validation.json",
        "package_index.json",
        "07_audio_report.json",
        "09_quality_report.json",
        "10_youtube_metadata.json",
        "11_analytics_plan.json",
        "subtitles_draft.srt",
    ):
        assert (job_dir / filename).exists(), filename

    saved_validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    assert saved_validation["agent_count"] == 12
    assert saved_validation["warning_count"] == 1
    assert saved_validation["blocked_count"] == 0
    assert saved_validation["revision_attempt_count"] == 0

    assert (job_dir / "audio" / "final.wav").is_file()
    assert (job_dir / "audio" / "final.mp3").is_file()
