"""Contract tests: generated episode data for the dynamic Water renderer."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from production.water import episode as ep  # noqa: E402


def _storyboard(narrations, visuals=None):
    visuals = visuals or ["A clear visual metaphor of the concept." ] * len(narrations)
    return {
        "scenes": [
            {
                "scene_number": i + 1,
                "duration_seconds": 20.0,
                "narration_segment": n,
                "visual_description": v,
            }
            for i, (n, v) in enumerate(zip(narrations, visuals))
        ]
    }


def _take_file(tmp: Path, index: int) -> Path:
    p = tmp / f"take{index}.wav"
    p.write_bytes(b"RIFFxxxxWAVEfmt ")  # content presence is what validate checks
    return p


class DerivationTests(unittest.TestCase):
    def test_title_is_first_sentence_fragment(self):
        self.assertEqual(
            ep.derive_title("The sky is dark. Stars are far away."),
            "The sky is dark",
        )
        # a longer first sentence is truncated to 4 words with an ellipsis
        self.assertEqual(
            ep.derive_title("The sky is dark at night. Stars are far away."),
            "The sky is dark…",
        )

    def test_title_adds_ellipsis_when_truncated(self):
        title = ep.derive_title("one two three four five six")
        self.assertTrue(title.endswith("…"))
        self.assertLessEqual(len(title.split()), 5)

    def test_title_handles_empty(self):
        self.assertEqual(ep.derive_title(""), "Untitled scene")

    def test_subtitle_is_first_clause(self):
        self.assertEqual(
            ep.derive_subtitle("Slow push-in on a glowing nebula, then fade."),
            "Slow push-in on a glowing nebula",
        )
        self.assertEqual(
            ep.derive_subtitle("A lonely comet crossing the dark. Then light."),
            "A lonely comet crossing the dark",
        )

    def test_tag_prefers_visual_and_narration_overlap(self):
        tag = ep.derive_tag(
            "Gravity bends light around massive objects like galaxies.",
            "Show gravity lensing light around a galaxy.",
            fallback="space",
        )
        self.assertEqual(tag, "Gravity")

    def test_tag_excludes_stopwords(self):
        tag = ep.derive_tag("This and that with the because.", "", fallback="Field note")
        self.assertEqual(tag, "Field note")

    def test_tag_falls_back(self):
        self.assertEqual(ep.derive_tag("", "", fallback="orbit"), "orbit")


class SourceResolutionTests(unittest.TestCase):
    def test_verified_claim_url_wins(self):
        research = {"key_claims": [
            {"source_url": "https://example.org/a", "verification_status": "UNRESOLVED"},
            {"source_url": "https://example.org/b", "verification_status": "EVIDENCE_BACKED"},
        ]}
        self.assertEqual(ep.resolve_source(research, {}), "https://example.org/b")

    def test_covered_scholarly_source_used(self):
        research = {
            "key_claims": [],
            "scholarly_sources": [
                {"url": "https://scholar.example/x", "coverage": "PARTIALLY_COVERED"},
                {"url": "https://scholar.example/y", "coverage": "COVERED"},
            ],
        }
        self.assertEqual(ep.resolve_source(research, {}), "https://scholar.example/y")

    def test_no_verified_source_states_review_required(self):
        src = ep.resolve_source({"key_claims": [{"source_url": None}]},
                                {"verdict": "NEEDS_HUMAN_SOURCE_REVIEW"})
        self.assertIn("human source review required", src)
        self.assertIn("NEEDS_HUMAN_SOURCE_REVIEW", src)
        self.assertNotIn("http", src.split(";")[0])


class BuildEpisodeTests(unittest.TestCase):
    def test_build_maps_storyboard_verbatim(self):
        narrations = [
            "Why is the night sky dark? Look up and think again.",
            "Stars are incredibly far away, and space keeps expanding.",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = [_take_file(tmp, i + 1) for i in range(2)]
            episode = ep.build_episode(
                topic="Why is the night sky dark?",
                pillar="space",
                research_note="Olbers' paradox summary.",
                storyboard=_storyboard(narrations),
                script_title="The Dark Sky Question",
                takes=takes,
                source="https://example.org/olbers",
                episode_number=7,
                qa_extra={"llm": "demo"},
            )
        self.assertEqual(episode["topic"], "Why is the night sky dark?")
        self.assertEqual(episode["series_label"], "SPACE STUDIES")
        self.assertEqual(episode["footer_label"], "COSMOS & ASTRONOMY   /   EPISODE 07")
        self.assertEqual(len(episode["scenes"]), 2)
        # narration carried VERBATIM
        self.assertEqual(episode["scenes"][0]["narration"], narrations[0])
        self.assertEqual(episode["scenes"][1]["narration"], narrations[1])
        self.assertTrue(episode["scenes"][0]["title"])
        self.assertTrue(episode["scenes"][0]["tag"])
        self.assertEqual(episode["takes"], [str(takes[0]), str(takes[1])])
        self.assertEqual(episode["qa_extra"], {"llm": "demo"})

    def test_unknown_pillar_defaults_to_science_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = [_take_file(tmp, i + 1) for i in range(2)]
            episode = ep.build_episode(
                topic="T", pillar="cooking", research_note="r",
                storyboard=_storyboard(["a b.", "c d."]), script_title="t",
                takes=takes, source="s", episode_number=1,
            )
        self.assertEqual(episode["series_label"], "SCIENCE STUDIES")

    def test_empty_storyboard_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "no scenes"):
            ep.build_episode(
                topic="T", pillar="space", research_note="r",
                storyboard={"scenes": []}, script_title="t",
                takes=[], source="s",
            )

    def test_scene_without_narration_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = [_take_file(tmp, i + 1) for i in range(2)]
            bad = _storyboard(["", "second scene narration."])
            with self.assertRaisesRegex(ValueError, "no narration_segment"):
                ep.build_episode(
                    topic="T", pillar="space", research_note="r",
                    storyboard=bad, script_title="t", takes=takes, source="s",
                )

    def test_take_count_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = [_take_file(tmp, 1)]
            with self.assertRaisesRegex(ValueError, "one voice take per scene"):
                ep.build_episode(
                    topic="T", pillar="space", research_note="r",
                    storyboard=_storyboard(["a.", "b."]), script_title="t",
                    takes=takes, source="s",
                )

    def test_missing_take_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = [tmp / "nope1.wav", tmp / "nope2.wav"]
            with self.assertRaisesRegex(ValueError, "take"):
                ep.build_episode(
                    topic="T", pillar="space", research_note="r",
                    storyboard=_storyboard(["a.", "b."]), script_title="t",
                    takes=takes, source="s",
                )

    def test_empty_topic_and_source_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = [_take_file(tmp, i + 1) for i in range(2)]
            with self.assertRaisesRegex(ValueError, "topic"):
                ep.build_episode(
                    topic="  ", pillar="space", research_note="r",
                    storyboard=_storyboard(["a.", "b."]), script_title="t",
                    takes=takes, source="s",
                )
            with self.assertRaisesRegex(ValueError, "source"):
                ep.build_episode(
                    topic="T", pillar="space", research_note="r",
                    storyboard=_storyboard(["a.", "b."]), script_title="t",
                    takes=takes, source="",
                )


if __name__ == "__main__":
    unittest.main()
