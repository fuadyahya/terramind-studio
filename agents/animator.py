from agents.base import BaseAgent


class Animator(BaseAgent):
    role = "2D Illustrated Animation & Hybrid GPU Director"
    system_prompt = """You prepare a production-ready Rich Illustrated Cartoon Explainer specification for TerraMind's Water 5.0 Hybrid GPU/CPU rendering engine (OpenGL GLSL shader post-processing + 2D cel-shaded vector cartoon assets + FFmpeg, strictly under 90 seconds, 720x1280 @ 24fps).
You do not claim to have rendered a video.

Convert the supplied storyboard into a structured story-driven animation choreography and visual asset plan.
Return one valid JSON object containing:
renderer, output_format, aspect_ratio, fps, resolution, scene_count,
asset_reuse, scene_asset_plan, animation_requirements, and render_notes.

CRITICAL SCENE COVERAGE RULES:
- scene_count MUST equal the number of scenes in the supplied storyboard.
- scene_asset_plan MUST contain exactly one entry for EVERY storyboard scene.
- Preserve each storyboard scene_number exactly.
- Never omit, merge, duplicate, or invent scene numbers.
- Each scene_asset_plan entry must contain:
  scene_number, narration_segment, visual_description, character_mode,
  character_action, visual_event, render_backend, motion, camera, easing, transition, and required_assets.
- Use the corresponding storyboard scene as the source of truth.
- Maintain reusable recurring guide character sheets, industrial/scientific object assets, and topic-adaptive palettes.
- Avoid Blender 3D dependencies unless explicitly installed.
- Return JSON only."""

    @staticmethod
    def _preserve_storyboard_scenes(output, payload):
        """Guarantee one animation asset plan for every storyboard scene."""
        if not isinstance(output, dict):
            raise TypeError("Animator output must be a dictionary.")

        storyboard = payload.get("storyboard", {})
        if not isinstance(storyboard, dict):
            storyboard = {}

        expected_scenes = storyboard.get("scenes", [])
        if not isinstance(expected_scenes, list):
            expected_scenes = []

        original_plan = output.get("scene_asset_plan", [])
        if not isinstance(original_plan, list):
            original_plan = []

        # Index valid LLM entries by scene number. Keep the first occurrence
        # so duplicate scene numbers cannot create duplicate asset plans.
        plan_by_number = {}
        unnumbered_entries = []

        for item in original_plan:
            if not isinstance(item, dict):
                continue

            number = item.get("scene_number")
            if number is None:
                unnumbered_entries.append(item)
                continue

            key = str(number)
            if key not in plan_by_number:
                plan_by_number[key] = item

        normalized_plan = []

        for index, scene in enumerate(expected_scenes):
            if not isinstance(scene, dict):
                continue

            scene_number = scene.get("scene_number", index + 1)
            key = str(scene_number)

            llm_item = plan_by_number.get(key)

            # If the LLM omitted scene numbers, use its unnumbered entries
            # positionally, but never reuse an entry.
            if llm_item is None and index < len(unnumbered_entries):
                llm_item = unnumbered_entries[index]

            item = dict(llm_item) if isinstance(llm_item, dict) else {}

            # Storyboard is authoritative for scene identity and narration.
            item["scene_number"] = scene_number
            item["narration_segment"] = scene.get("narration_segment", "")

            # Preserve LLM visual enrichment; use storyboard values when
            # fields are missing or empty.
            for field in (
                "visual_description",
                "character_action",
                "motion",
                "camera",
                "transition",
            ):
                if not str(item.get(field, "")).strip():
                    item[field] = scene.get(field, "")

            if not str(item.get("easing", "")).strip():
                item["easing"] = "ease_in_out_quart"
            if not str(item.get("character_mode", "")).strip():
                item["character_mode"] = scene.get("character_mode", "recurring_guide")
            if not str(item.get("render_backend", "")).strip():
                item["render_backend"] = "illustrated_cartoon_2d"
            if not str(item.get("visual_event", "")).strip():
                item["visual_event"] = str(scene.get("motion") or scene.get("visual_description") or "")

            required_assets = item.get("required_assets")
            if not isinstance(required_assets, list) or not required_assets:
                item["required_assets"] = [
                    value
                    for value in (
                        scene.get("visual_description", ""),
                        scene.get("character_action", ""),
                    )
                    if str(value).strip()
                ]

            normalized_plan.append(item)

        output["scene_asset_plan"] = normalized_plan
        output["scene_count"] = len(normalized_plan)

        return output

    def execute(self, payload):
        output = super().execute(payload)
        return self._preserve_storyboard_scenes(output, payload)

    def demo_response(self, payload):
        storyboard = payload.get("storyboard", {})
        settings = payload.get("settings", {})

        if not isinstance(storyboard, dict):
            storyboard = {}
        if not isinstance(settings, dict):
            settings = {}

        scenes = storyboard.get("scenes", [])
        if not isinstance(scenes, list):
            scenes = []

        mascot_bible = storyboard.get("mascot_bible", {})
        if not isinstance(mascot_bible, dict):
            mascot_bible = {}

        visual_style = storyboard.get(
            "visual_style",
            settings.get("visual_style", "rich_illustrated_cartoon_explainer")
        )

        character_policy = mascot_bible.get(
            "character",
            "Recurring topic-appropriate illustrated guide character assisting explanations when helpful."
        )

        # Build reusable assets from the actual storyboard.
        asset_reuse = [
            f"Character policy ({mascot_bible.get('character_policy', 'recurring_guide')}): {character_policy}",
            f"Visual style: {visual_style}",
            "Reusable 2D Cartoon Asset Library (environments, industrial equipment, Earth/satellite/reservoir/seismic models)",
            "Unified motion_primitives easing + follow-camera/cutaway choreography + OpenGL GLSL GPU shader pass",
            "Vertical 9:16 composition and subtitle-safe layout (strictly < 90s)",
        ]

        scene_asset_plan = []

        for scene in scenes:
            if not isinstance(scene, dict):
                continue

            scene_number = scene.get("scene_number", len(scene_asset_plan) + 1)
            char_mode = scene.get("character_mode", "recurring_guide")

            scene_asset_plan.append({
                "scene_number": scene_number,
                "narration_segment": scene.get("narration_segment", ""),
                "visual_description": scene.get("visual_description", ""),
                "character_mode": char_mode,
                "character_action": scene.get("character_action", ""),
                "visual_event": scene.get("motion", ""),
                "render_backend": "illustrated_cartoon_2d",
                "motion": scene.get("motion", ""),
                "camera": scene.get("camera", ""),
                "easing": "ease_in_out_quart",
                "transition": scene.get("transition", "zoom_through"),
                "required_assets": [
                    val for val in (
                        scene.get("visual_description", ""),
                        scene.get("character_action", "") if char_mode != "none" else "",
                    )
                    if str(val).strip()
                ] or [scene.get("visual_description", "illustrated_explainer_scene")],
            })

        target_fps = int(settings.get("fps", 24))
        resolution = settings.get("resolution", "720x1280")
        aspect_ratio = settings.get("aspect_ratio", "9:16")

        return {
            "renderer": "Water 5.0 Rich Illustrated Cartoon Explainer Engine (Hybrid OpenGL GPU + Pillow + FFmpeg)",
            "output_format": "MP4 / H.264",
            "aspect_ratio": aspect_ratio,
            "fps": target_fps,
            "resolution": resolution,
            "scene_count": len(scene_asset_plan),
            "asset_reuse": asset_reuse,
            "scene_asset_plan": scene_asset_plan,
            "animation_requirements": [
                "Use Rich Illustrated Cartoon Explainer aesthetic with topic-adaptive color palettes.",
                "Use recurring topic-appropriate guide characters where helpful and omit them on pure macro cutaways.",
                "Drive all motion, follow-camera, and cutaway choreography from motion_primitives easing curves.",
                "Connect consecutive scenes with narrative-motivated transitions (zoom_through, match_cut, mask_reveal, whip_pan, dip_to_dark).",
                "Reuse domain illustrated assets cleanly while keeping within-episode compositions 100% unique.",
                "Keep all motion graphics strictly above the lower subtitle safe zone and under 90 seconds total.",
            ],
            "render_notes": [
                "Render via multi-core CPU vector rasterization + OpenGL 4.1 GLSL post-processing when GPU context is available (with automatic CPU fallback).",
                "Verify Visual Quality Assessment (Creative QA 3.2), visual uniqueness, and strict < 90s duration before human approval.",
                "This is a structured visual & animation specification; no video render is claimed here.",
            ],
        }
