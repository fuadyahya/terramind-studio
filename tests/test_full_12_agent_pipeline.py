from core.director import StudioDirector


class RecordingAgent:
    def __init__(self, name, output):
        self.name = name
        self.output = output
        self.calls = []

    def execute(self, payload):
        self.calls.append(payload)
        return self.output


def test_full_12_agent_pipeline_demo(tmp_path):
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
            # Deliberately simulate a Scout topic-drift failure.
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
            "source_review_required": True,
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
            "checks": {"script": True, "storyboard": True},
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
            "studio_name": "Full Pipeline Integration Test",
            "target_words_min": 105,
            "target_words_max": 250,
            "target_duration_seconds": 55,
            "content_pillars": ["science"],
        },
    )

    director._agent_team = lambda demo: team

    result = director.run(
        topic=topic,
        pillar="science",
        demo=True,
    )

    assert "package" in result
    assert "artifacts" in result

    package = result["package"]
    artifacts = result["artifacts"]

    # All 12 agents must execute exactly once.
    assert len(team) == 12
    for name, agent in team.items():
        assert len(agent.calls) == 1, (
            f"{name} executed {len(agent.calls)} times"
        )

    # Verify important handoff payloads.
    assert team["trend_scout"].calls[0]["studio_brief"] == outputs["studio_manager"]
    assert team["researcher"].calls[0]["idea"] == outputs["trend_scout"]
    assert team["researcher"].calls[0]["topic"] == topic
    assert artifacts["idea"]["topic"] == topic
    assert team["publisher"].calls[0]["topic"] == topic
    assert package["topic"] == topic
    assert team["fact_checker"].calls[0]["research"] == outputs["researcher"]

    script_payload = team["scriptwriter"].calls[0]
    assert script_payload["research"] == outputs["researcher"]
    assert script_payload["fact_check"] == outputs["fact_checker"]

    assert team["creative_director"].calls[0]["script"] == script
    assert team["animator"].calls[0]["storyboard"] == storyboard
    assert team["voice_director"].calls[0]["script"] == script
    assert team["video_editor"].calls[0]["storyboard"] == storyboard
    assert team["quality_controller"].calls[0]["edit_plan"] == outputs["video_editor"]
    assert team["publisher"].calls[0]["script"] == script
    assert team["growth_analyst"].calls[0]["metadata"] == outputs["publisher"]

    # Verify all 12 handoff reports.
    handoff = artifacts["handoff_validation"]
    summary = handoff["summary"]
    reports = handoff["reports"]

    assert summary["agent_count"] == 12
    assert summary["all_agents_executed"] is True
    assert summary["all_agents_validated"] is True
    assert summary["all_handoffs_passed"] is False
    assert summary["passed_count"] == 11
    assert summary["validated_count"] == 12
    assert summary["warning_count"] == 1
    assert summary["blocked_count"] == 0
    assert summary["invalid_count"] == 0
    assert summary["revision_attempt_count"] == 0

    assert len(reports) == 12
    assert [report["stage"] for report in reports] == [
        "manager",
        "scout",
        "research",
        "fact_check",
        "script",
        "storyboard",
        "animation",
        "voice",
        "editor",
        "quality",
        "publisher",
        "analyst",
    ]

    report_map = {report["stage"]: report for report in reports}

    assert report_map["research"]["status"] == "WARNING"
    assert report_map["research"]["revision_attempts"] == 0

    for stage, report in report_map.items():
        if stage != "research":
            assert report["status"] == "PASS", (
                f"{stage} unexpectedly returned {report['status']}: "
                f"{report['issues']}"
            )

    # Demo package must never be represented as a finished video.
    assert package["status"] == "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"
    assert package["video_rendered"] is False
    assert package["youtube_uploaded"] is False
    assert package["handoff_validation"]["agent_count"] == 12

    # Verify persisted artifacts.
    job_dir = tmp_path / package["job_directory"]

    assert (job_dir / "handoff_validation.json").exists()
    assert (job_dir / "package_index.json").exists()
    assert (job_dir / "09_quality_report.json").exists()
    assert (job_dir / "11_analytics_plan.json").exists()

    import json

    saved_validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    assert saved_validation["agent_count"] == 12
    assert saved_validation["warning_count"] == 1
    assert saved_validation["blocked_count"] == 0
    assert saved_validation["revision_attempt_count"] == 0
