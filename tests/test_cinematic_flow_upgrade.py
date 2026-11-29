"""Unit & live FFmpeg end-to-end tests for TerraMind Cinematic Flow/Omni Upgrade."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from integrations.veo_provider import VEO_MODELS
from production.water.audio_mixer import AudioMixConfig, build_mix_filtergraph, mix_cinematic_audio
from production.water.cinematic_assembler import AssemblyConfig, assemble_cinematic_episode
from production.water.omni_flow_studio import (
    build_character_bible,
    build_flow_shot_prompts,
    discover_imported_clips,
    export_flow_kit,
)
from production.water.viral_captions import (
    CaptionStyle,
    align_episode_words,
    build_ass_content,
    chunk_word_timings,
    format_ass_time,
    generate_viral_ass,
)


def _gen_test_clip(path: Path, color: str, seconds: float = 2.0) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", f"color=c={color}:s=720x1280:r=24:d={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def _gen_test_tone(path: Path, freq: int, seconds: float = 2.0) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", f"sine=frequency={freq}:sample_rate=44100:duration={seconds}",
            "-c:a", "pcm_s16le", "-ac", "2",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


class TestCinematicFlowUpgrade(unittest.TestCase):
    def test_gemini_omni_registered_in_veo_models(self):
        self.assertIn("gemini-omni-1.2-flash", VEO_MODELS)
        spec = VEO_MODELS["gemini-omni-1.2-flash"]
        self.assertEqual(spec["surface"], "gemini_api")
        self.assertTrue(spec["supports_reference_images"])
        self.assertEqual(spec["fps"], 24)

    def test_viral_captions_chunking_and_ass_generation(self):
        self.assertEqual(format_ass_time(65.432), "0:01:05.43")
        scenes = [
            {"narration_segment": "A wild horse charges at the young emperor.", "duration_seconds": 3.0},
            {"narration_segment": "A poor stable boy jumps in and stops it.", "duration_seconds": 3.0},
        ]
        words = align_episode_words(scenes)
        self.assertEqual(len(words), 17)
        chunks = chunk_word_timings(words, max_words=3, max_chars=24)
        self.assertTrue(all(1 <= len(c) <= 3 for c in chunks))

        style = CaptionStyle(play_res_x=1080, play_res_y=1920, bottom_safe_ratio=0.18)
        self.assertEqual(style.margin_v, 346)
        ass_text = build_ass_content(words, style=style)
        self.assertIn("PlayResX: 1080", ass_text)
        self.assertIn("PlayResY: 1920", ass_text)
        self.assertIn("&H004DD8FF", ass_text)
        self.assertIn("Dialogue:", ass_text)

    def test_audio_mixer_filtergraph_has_sidechain_and_loudnorm(self):
        cfg = AudioMixConfig(target_lufs=-16.0)
        fg, label = build_mix_filtergraph(has_bgm=True, has_sfx=False, cfg=cfg)
        self.assertEqual(label, "[aout]")
        self.assertIn("sidechaincompress", fg)
        self.assertIn("loudnorm=I=-16.0", fg)

    def test_flow_kit_export_and_end_to_end_ffmpeg_assembly(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            job_dir = Path(tmp_dir)
            episode = {
                "topic": "How a Stable Boy Became Byzantine Emperor",
                "mascot_bible": {"character": "Broad-jawed Byzantine stable boy in cobalt robe"},
                "scenes": [
                    {
                        "scene_number": 1,
                        "duration_seconds": 2.0,
                        "narration_segment": "A wild horse charges at the young emperor.",
                        "visual_description": "Sunlit Byzantine palace courtyard with charging horse.",
                        "camera": "Snap zoom-in then 3D orbital sweep.",
                        "transition": "whip_pan",
                        "sound_effect": "Horse neigh and hoofbeats.",
                        "audio": "take1.wav",
                    },
                    {
                        "scene_number": 2,
                        "duration_seconds": 2.0,
                        "narration_segment": "A poor stable boy jumps in and stops it.",
                        "visual_description": "Strong stable boy grabbing reins casting crisp floor shadow.",
                        "camera": "Low-angle heroic dolly-in.",
                        "transition": "zoom_through",
                        "sound_effect": "Dramatic orchestral hit.",
                        "audio": "take2.wav",
                    },
                ],
            }
            (job_dir / "episode.json").write_text(json.dumps(episode, indent=2), encoding="utf-8")

            # 1. Export Flow Kit
            kit = export_flow_kit(job_dir, episode, style_preset="viral_history_25d")
            self.assertTrue(Path(kit["character_bible_md"]).is_file())
            self.assertTrue(Path(kit["flow_shot_sheet_md"]).is_file())
            self.assertEqual(kit["shot_count"], 2)

            # 2. Create synthetic clips, takes, and BGM
            clips_dir = Path(kit["clips_dir"])
            _gen_test_clip(clips_dir / "scene_01.mp4", "#1D4ED8", seconds=2.5)
            _gen_test_clip(clips_dir / "scene_02.mp4", "#D97706", seconds=2.5)
            _gen_test_tone(job_dir / "take1.wav", 440, seconds=2.0)
            _gen_test_tone(job_dir / "take2.wav", 520, seconds=2.0)
            bgm = job_dir / "bgm.wav"
            _gen_test_tone(bgm, 220, seconds=3.0)

            disc = discover_imported_clips(job_dir, 2)
            self.assertTrue(disc["complete"])

            # 3. Assemble final 1080x1920 24fps MP4 with whip-pan, sidechain BGM, and ASS captions
            res = assemble_cinematic_episode(
                job_dir,
                bgm_path=bgm,
                config=AssemblyConfig(
                    width=1080,
                    height=1920,
                    fps=24,
                    prefer_whisper=False,  # deterministic alignment in sandbox
                    preset="ultrafast",
                ),
            )
            self.assertEqual(res["status"], "ASSEMBLED")
            film = Path(res["film"])
            self.assertTrue(film.is_file())
            self.assertTrue(Path(res["qa_json"]).is_file())
            self.assertTrue(Path(res["captions_ass"]).is_file())

            qa = json.loads(Path(res["qa_json"]).read_text(encoding="utf-8"))
            v_stream = next(s for s in qa["probe"]["streams"] if s["codec_type"] == "video")
            a_stream = next(s for s in qa["probe"]["streams"] if s["codec_type"] == "audio")
            self.assertEqual(v_stream["width"], 1080)
            self.assertEqual(v_stream["height"], 1920)
            self.assertEqual(v_stream["r_frame_rate"], "24/1")
            self.assertEqual(a_stream["codec_name"], "aac")
            self.assertTrue(qa["audio_mix"]["sidechain_ducking"])
            self.assertGreater(qa["captions"]["word_count"], 10)


if __name__ == "__main__":
    unittest.main()
