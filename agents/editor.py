from agents.base import BaseAgent
from core.utils import optional_float, optional_int


class VideoEditor(BaseAgent):
    role = "Video Editor"
    system_prompt = """You are a Shorts post-production editor. Prepare a practical edit plan for a vertical 9:16
video strictly under 90 seconds (target 75-85 seconds), using the supplied storyboard scene durations as the timeline authority.
When a QC-passed voiceover is supplied, the storyboard durations are already synchronized to its measured
duration. Preserve those scene durations and account for the full voiceover. Specify scene order, subtitle
style, audio mix priorities, transitions, and export settings. Do not claim the MP4 has been rendered.

The payload may contain voiceover_audio_path and audio_report.
If voiceover_audio_path is provided and audio_report confirms successful generation and quality checks,
treat the generated MP3 as an available voiceover asset. Use it as the primary narration audio source.
Account for its measured duration when planning the timeline. Do not list an available voiceover as missing.

Only list assets that are genuinely unavailable in missing_assets.

CRITICAL TIMELINE RULES (the storyboard is the source of truth):
- timeline MUST contain exactly one entry for EVERY storyboard scene.
- Each timeline entry MUST carry the scene_number and duration_seconds
  copied verbatim from its storyboard scene, in storyboard order.
- Never omit, merge, duplicate, renumber, or invent scenes.
- You may enrich each entry with editing details (transition, notes,
  subtitle_priority, overlay) but you MUST NOT change scene_number or
  duration_seconds.
- Return JSON with timeline, subtitles, audio_mix, export_settings, and missing_assets."""

    @staticmethod
    def _storyboard_scenes(payload):
        storyboard = payload.get("storyboard") if isinstance(payload, dict) else {}
        if not isinstance(storyboard, dict):
            return []

        scenes = storyboard.get("scenes", [])
        if not isinstance(scenes, list):
            return []

        expected = []
        seen_numbers = set()

        for index, scene in enumerate(scenes, start=1):
            if not isinstance(scene, dict):
                continue

            number = optional_int(scene.get("scene_number"))
            if number is None:
                number = index

            if number in seen_numbers:
                # Storyboard itself is pathological; keep the first
                # occurrence and record the collision upstream.
                continue

            seen_numbers.add(number)
            expected.append({
                "number": number,
                "duration": optional_float(scene.get("duration_seconds")),
            })

        return expected

    @classmethod
    def _normalize_timeline(cls, output, payload):
        """Deterministically repair the LLM timeline against the storyboard.

        The storyboard is the source of truth for scene identity, order,
        and duration. The repair never invents creative decisions; it only
        guarantees the scene accounting the contract requires, keeps every
        usable LLM detail, and records everything it did. Genuine
        conflicts (duplicate, unexpected, or unnumbered entries) are NOT
        silently resolved: they are preserved, flagged, and left for the
        validator to BLOCK with precise diagnostics.
        """
        if not isinstance(output, dict):
            raise TypeError("VideoEditor output must be a dictionary.")

        expected = cls._storyboard_scenes(payload)

        if not expected:
            output["timeline_normalization"] = {
                "status": "SKIPPED",
                "reason": "Storyboard scenes are unavailable; timeline left unchanged.",
                "source": "storyboard",
            }
            return output

        diagnostics = {
            "status": "OK",
            "source": "storyboard",
            "expected_scene_numbers": [scene["number"] for scene in expected],
            "added_scene_numbers": [],
            "auto_generated_scene_numbers": [],
            "duration_override_scene_numbers": [],
            "reordered": False,
            "dropped_unmappable_entries": 0,
            "duplicate_scene_numbers": [],
            "unexpected_scene_numbers": [],
        }

        raw_timeline = output.get("timeline")
        timeline_missing = raw_timeline is None
        if raw_timeline is not None and not isinstance(raw_timeline, list):
            diagnostics["note"] = (
                f"timeline was not a list (got {type(raw_timeline).__name__}); "
                "synthesized from the storyboard."
            )
            raw_timeline = []
        elif not isinstance(raw_timeline, list):
            raw_timeline = []

        # Bucket coercible entries by scene number. Anything that cannot
        # be mapped (non-dict entries, missing/invalid scene_number) is
        # counted, not silently discarded.
        buckets = {}

        for entry in raw_timeline:
            if not isinstance(entry, dict):
                diagnostics["dropped_unmappable_entries"] += 1
                continue

            number = optional_int(entry.get("scene_number"))

            if number is None:
                diagnostics["dropped_unmappable_entries"] += 1
                continue

            normalized_entry = dict(entry)
            normalized_entry["scene_number"] = number
            buckets.setdefault(number, []).append(normalized_entry)

        expected_numbers = [scene["number"] for scene in expected]
        expected_set = set(expected_numbers)
        expected_index = {number: i for i, number in enumerate(expected_numbers)}

        duplicate_numbers = sorted(
            number for number, members in buckets.items() if len(members) > 1
        )
        unexpected_numbers = sorted(
            number for number in buckets if number not in expected_set
        )

        diagnostics["duplicate_scene_numbers"] = duplicate_numbers
        diagnostics["unexpected_scene_numbers"] = unexpected_numbers

        # Rebuild in storyboard order. Every storyboard scene gets at
        # least one entry; duplicates are kept verbatim (never silently
        # deduplicated) so the validator can block on them.
        rebuilt = []
        duration_overrides = []
        added = []

        for scene in expected:
            number = scene["number"]
            duration = scene["duration"]
            matches = buckets.get(number, [])

            if matches:
                for match in matches:
                    item = dict(match)
                    if duration is not None:
                        existing = optional_float(item.get("duration_seconds"))
                        if existing is None or abs(existing - duration) > 1e-6:
                            duration_overrides.append(number)
                        item["duration_seconds"] = duration
                    rebuilt.append(item)
            else:
                rebuilt.append({
                    "scene_number": number,
                    "duration_seconds": duration,
                    "transition": "cut",
                    "auto_generated": True,
                    "note": (
                        "Deterministically filled from the storyboard: "
                        "the LLM returned no timeline entry for this scene."
                    ),
                })
                added.append(number)

        # Keep unexpected (out-of-storyboard) entries instead of dropping
        # them; they are flagged for the validator to reject.
        for number in unexpected_numbers:
            rebuilt.extend(buckets[number])

        diagnostics["added_scene_numbers"] = added
        diagnostics["auto_generated_scene_numbers"] = added
        diagnostics["duration_override_scene_numbers"] = sorted(
            set(duration_overrides)
        )

        # Order check: the storyboard-ordered portion must appear in
        # expected order; unexpected entries are parked at the end.
        matched_order = [
            entry["scene_number"]
            for entry in raw_timeline
            if isinstance(entry, dict)
            and optional_int(entry.get("scene_number")) in expected_set
        ]
        expected_order_for_present = sorted(
            matched_order, key=lambda number: expected_index[number]
        )
        diagnostics["reordered"] = matched_order != expected_order_for_present

        conflict = bool(
            duplicate_numbers
            or unexpected_numbers
            or diagnostics["dropped_unmappable_entries"]
        )
        repaired = bool(
            added
            or duration_overrides
            or diagnostics["reordered"]
            or timeline_missing
            or diagnostics.get("note")
        )

        if conflict:
            diagnostics["status"] = "CONFLICT"
        elif repaired:
            diagnostics["status"] = "REPAIRED"

        output["timeline"] = rebuilt
        output["timeline_normalization"] = diagnostics
        return output

    def execute(self, payload):
        output = super().execute(payload)
        return self._normalize_timeline(output, payload)

    def demo_response(self, payload):
        storyboard = payload.get("storyboard", {})
        scenes = storyboard.get("scenes", [])

        audio_report = payload.get("audio_report") or {}
        voiceover_path = payload.get("voiceover_audio_path")
        audio_available = bool(
            voiceover_path
            and audio_report.get("success")
            and audio_report.get("quality_passed")
        )

        missing_assets = [
            "Rendered 2D motion scene clips",
            "Licensed or original background music",
            "Final synchronized subtitle timings",
        ]

        if not audio_available:
            missing_assets.append("Generated voiceover audio")

        return {
            "timeline": [
                {
                    "scene_number": s.get("scene_number"),
                    "duration_seconds": s.get("duration_seconds"),
                    "transition": "short dissolve or motivated cut",
                }
                for s in scenes
            ],
            "subtitles": {
                "style": "Bold high-contrast sans-serif, sentence case, 1-2 lines maximum, centered in lower safe area.",
                "highlighting": "Highlight only key words; avoid excessive word-by-word flashing.",
                "safe_area": "Keep text clear of the bottom UI and right-side Shorts controls.",
            },
            "audio_mix": {
                "voice_priority": "Narration must remain clearly intelligible.",
                "voiceover_source": voiceover_path if audio_available else None,
                "voiceover_duration_seconds": (
                    audio_report.get("stages", {})
                    .get("quality_check", {})
                    .get("duration_s")
                    if audio_available else None
                ),
                "voiceover_status": "AVAILABLE_QC_PASSED" if audio_available else "MISSING",
                "music": "Low-volume instrumental bed with licensed or original audio only.",
                "effects": "Use brief effects to reinforce visual actions; never mask narration.",
            },
            "export_settings": {
                "container": "MP4",
                "video_codec": "H.264",
                "aspect_ratio": "9:16",
                "resolution": "720x1280",
                "fps": 24,
            },
            "missing_assets": missing_assets,
        }
