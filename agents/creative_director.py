from agents.base import BaseAgent
from core.utils import optional_float, optional_int


class CreativeDirector(BaseAgent):
    role = "Creative Director"
    system_prompt = """You are the animation and visual storytelling director for TerraMind (Visual Direction: 2D Cartoon Explainer — Rich Illustrated Cartoon Explainer; Character Style: Recurring Guide Character; Color System: Adaptive Palette).
Create exactly 6 distinct narrative acts that subdivide smoothly into 22-28 story-driven illustrated shots (strictly under 90 seconds, targeting 75-85s) combining recognizable 2D cartoon environments, detailed industrial/scientific objects, expressive guide characters when helpful, and complementary scientific diagrams with topic-adaptive color palettes.

CORE DESIGN PRINCIPLES (RICH ILLUSTRATED CARTOON EXPLAINER)
Show the object, environment, process, and physical interaction clearly so any viewer understands the concept even before reading captions:
1. Recognizable Illustrated Worlds & Equipment: show an actual satellite (thermal body, dish antenna, solar panels) around a recognizable Earth (continents, ocean, clouds), an actual steel offshore platform over ocean waves, layered geological reservoir traps, or seismic faults under city buildings.
2. Recurring Topic-Appropriate Guide Character: use a recurring guide (e.g., offshore engineer with safety helmet/coverall, geologist, aerospace engineer, science guide) when introducing, explaining, comparing, or operating equipment; omit the guide (`character_mode: "none"`) on pure macro/microscopic cutaways.
3. Purposeful Camera Choreography: use establishing wide shots, follow-camera tracking, cutaway reveals, close-ups, and pull-backs matched to the visual event.
4. Narrative-Driven Transitions: choose zoom_through, match_cut, mask_reveal, whip_pan, wipe_left, wipe_up, morph_dissolve, dip_to_dark, or object_based_transition cleanly.
NEVER force every subject onto dark navy abstract circles when a rich illustrated world belongs on screen.

CONTEXT
- The payload carries `narration` (immutable source text) and `target_duration_seconds`.
- Divide the narration into 6 contiguous, in-order acts for the 6 scenes.
- Do NOT output narration_segment: it is restored deterministically from the script.

OUTPUT FIELDS (per scene)
- scene_number: 1..6
- duration_seconds: positive number; durations sum to target_duration_seconds
- visual_description: concrete illustrated scene, primary object, environment, and visual interaction explaining what the narration says (max 20 words)
- character_mode: "recurring_guide" (when guide clarifies/points/operates) or "none" (pure macro/cutaway focus)
- character_action: brief expressive action if character_mode is active, otherwise "none — illustrated cutaway focus" (max 12 words)
- camera: purposeful cinematic framing, follow-camera or cutaway move (max 10 words)
- motion: concrete object interaction, fluid/drilling/orbital motion, and visual event (max 16 words)
- transition: narrative-motivated transition to next scene (one of: zoom_through, match_cut, mask_reveal, whip_pan, wipe_left, wipe_up, morph_dissolve, dip_to_dark, object_based_transition, dissolve)
- sound_effect: subtle ambient or physical motion cue (max 5 words)

CLEAN MP4 CONTRACT
- Never place internal production labels (HOOK, INTRODUCTION, PART 1..4, SETUP, MECHANISM, EVIDENCE, IMPLICATION, RESOLUTION, SCENE 01, CHAPTER 1) on screen.
- SUBJECT ANCHORING & CONTINUITY: Every scene must visually depict the episode's primary topic/phenomenon, maintain consistent main subject and recurring guide character identity across cuts, and use logical narrative-motivated transitions. Never generate eye-catching visuals that are unrelated to the narration.
- VISUAL UNIQUENESS: Give each scene a genuinely distinct composition, spatial hierarchy, and camera framing — NEVER repeat the same composition anywhere in the episode while preserving recurring guide character identity.
- Preserve scientific and historical accuracy from the narration; never invent unsupported claims.

TOP-LEVEL FIELDS
- visual_style: Rich Illustrated Cartoon Explainer — 2D cartoon, recurring guide, adaptive palette (max 14 words)
- mascot_bible: {"character_policy": "recurring_guide", "character": "topic-appropriate illustrated guide appearing when helpful to explain or operate equipment"}
- continuity_rules: at most 2 one-line visual, character, and palette continuity rules
- scenes: the 6 scenes above

RULES
- No narration text, no commentary, no copyrighted designs.
- Return one valid JSON object only."""

    @staticmethod
    def _compact_payload(payload):
        """Send only what the visuals need to the LLM.

        The full director-built payload carries the scout brief, the hook,
        the closing line, word-count telemetry, and pronunciation notes —
        none of which influence scene visuals. The narration is the only
        creative source text required, and it must remain verbatim.
        """
        if not isinstance(payload, dict):
            payload = {}

        idea = payload.get("idea")
        if not isinstance(idea, dict):
            idea = {}

        script = payload.get("script")
        if not isinstance(script, dict):
            script = {}

        compact = {
            "narration": str(script.get("narration", "")).strip(),
        }

        topic = str(
            idea.get("topic")
            or idea.get("working_title")
            or script.get("title")
            or ""
        ).strip()
        if topic:
            compact["topic"] = topic

        target = optional_float(payload.get("target_duration_seconds"))
        if target and target > 0:
            compact["target_duration_seconds"] = target

        visual_style = str(payload.get("visual_style", "")).strip()
        if visual_style:
            compact["visual_style"] = visual_style

        return compact

    @classmethod
    def _normalize_scenes(cls, output, payload):
        """Deterministically repair scene structure without touching creative text.

        - scene_number is coerced to ints and renumbered 1..N in order
          (the storyboard is the scene authority for Animator and Editor).
        - duration_seconds is coerced to a positive float; durations are
          rescaled proportionally to target_duration_seconds (if known)
          so the total always matches the script's target duration.
          Structural repair only: narration and visual text are untouched.
        - Missing/empty creative strings are left empty and recorded in
          schema_issues (never fabricated).
        """
        if not isinstance(output, dict):
            return output

        scenes = output.get("scenes")
        issues = []

        if not isinstance(scenes, list):
            output["scenes"] = []
            output["schema_issues"] = [
                "Storyboard 'scenes' was not a list; downstream "
                "agents receive no scenes.",
            ]
            return output

        from core.duration_policy import TARGET_DURATION_SECONDS
        target = optional_float(payload.get("target_duration_seconds"))
        if not target or target <= 0:
            target = None
        hard_limit = optional_float(payload.get("hard_duration_limit_seconds"))
        if target is None:
            effective_target = (
                min(hard_limit, TARGET_DURATION_SECONDS)
                if (hard_limit and hard_limit > 0)
                else TARGET_DURATION_SECONDS
            )
        elif hard_limit and hard_limit > 0:
            effective_target = min(hard_limit, target)
        else:
            effective_target = target
        if target is None:
            issues.append(
                f"target_duration_seconds missing; scene durations "
                f"normalized against the {TARGET_DURATION_SECONDS:.0f} s default."
            )

        count = len(scenes)
        durations = []

        for index, scene in enumerate(scenes, start=1):
            if not isinstance(scene, dict):
                issues.append(
                    f"Scene {index} was not an object and was replaced."
                )
                scene = {}
                scenes[index - 1] = scene

            # scene_number: sequential renumber (recorded).
            number = optional_int(scene.get("scene_number"))
            if number is None:
                issues.append(f"Scene {index}: scene_number missing/invalid; renumbered.")
            elif number != index:
                issues.append(
                    f"Scene {index}: scene_number {number} renumbered to {index}."
                )
            scene["scene_number"] = index

            # duration_seconds: coerce to positive float or None.
            duration = optional_float(scene.get("duration_seconds"))
            if duration is None or duration <= 0:
                issues.append(f"Scene {index}: duration_seconds invalid; recomputed.")
                duration = None
            durations.append(duration)

            # Normalize optional recurring-guide / minimal-character mode & transition hints
            char_mode = str(scene.get("character_mode") or "").strip().lower()
            if char_mode not in {"none", "minimal_context", "guide", "recurring_guide"}:
                raw_ca = str(scene.get("character_action") or "").strip().lower()
                char_mode = (
                    "none"
                    if (not raw_ca or raw_ca.startswith("none"))
                    else "recurring_guide"
                )
            scene["character_mode"] = char_mode
            if "transition" in scene:
                scene["transition"] = str(scene.get("transition") or "").strip()

            # Required creative strings: strip, record empties, never invent.
            for field in (
                "visual_description",
                "character_action",
                "camera",
                "motion",
                "sound_effect",
            ):
                value = scene.get(field)
                value = "" if value is None else str(value).strip()
                if not value:
                    if field == "character_action" and char_mode == "none":
                        scene[field] = "none — scientific motion focus"
                        continue
                    issues.append(f"Scene {index}: {field} is missing/empty.")
                scene[field] = value

        # Duration normalization: guarantee a positive, target-matching total.
        if count:
            valid = [d for d in durations if d is not None]
            average = (sum(valid) / len(valid)) if valid else (
                effective_target / count
            )
            durations = [d if d is not None else average for d in durations]
            total = sum(durations)
            if total > 0:
                scale = effective_target / total
                durations = [
                    round(duration * scale, 2) for duration in durations
                ]
                durations[-1] = round(
                    effective_target - sum(durations[:-1]), 2
                )
            for scene, duration in zip(scenes, durations):
                scene["duration_seconds"] = max(0.01, duration)

        output["scenes"] = scenes
        output["schema_issues"] = issues
        return output

    @staticmethod
    def _split_narration_for_scenes(
        script: dict,
        narration: str,
        max_scenes: int,
    ) -> list[str]:
        """Partition narration verbatim across up to ``max_scenes`` scenes.

        Reuses balanced ``script['segments']`` whenever it matches ``narration``
        verbatim; otherwise delegates to ``core.storytelling.build_script_segments``
        so short opening hooks are never stranded in an isolated <6-word scene.
        """
        max_scenes = max(1, int(max_scenes or 1))
        raw_segs = script.get("segments") if isinstance(script, dict) else None
        if isinstance(raw_segs, list) and raw_segs:
            seg_texts = [
                str(s.get("text") or "").strip()
                for s in raw_segs
                if isinstance(s, dict) and str(s.get("text") or "").strip()
            ]
            if (
                seg_texts
                and len(seg_texts) <= max_scenes
                and " ".join(" ".join(seg_texts).split()) == " ".join(narration.split())
            ):
                return seg_texts

        from core.storytelling import build_script_segments
        built = build_script_segments(narration, scene_count=max_scenes)
        groups = [str(s.get("text") or "").strip() for s in built if str(s.get("text") or "").strip()]
        return groups or [narration]

    @classmethod
    def _preserve_script_narration(
        cls,
        output: dict,
        payload: dict,
    ) -> dict:
        """Replace model-written scene narration with exact script segments."""
        if not isinstance(output, dict):
            raise TypeError("Creative Director must return a dictionary.")

        script = payload.get("script", {})
        if not isinstance(script, dict):
            return output

        narration = str(script.get("narration", "")).strip()
        scenes = output.get("scenes")

        if not narration or not isinstance(scenes, list) or not scenes:
            return output

        if not all(isinstance(scene, dict) for scene in scenes):
            return output

        groups = cls._split_narration_for_scenes(script, narration, len(scenes))
        scene_count = min(len(scenes), len(groups))

        for index, scene in enumerate(scenes):
            if index < scene_count:
                scene["narration_segment"] = groups[index]
            else:
                # Extra visual scenes must not invent or duplicate speech.
                scene["narration_segment"] = ""

        return output

    def execute(self, payload: dict) -> dict:
        """Generate visuals, then deterministically restore verbatim narration.

        The LLM sees a compact payload (no duplicated narration in its
        OUTPUT; it is rebuilt from the script afterwards). The original
        payload is used only for deterministic post-processing.
        """
        compact = self._compact_payload(payload)
        output = super().execute(compact)
        output = self._preserve_script_narration(output, payload)
        output = self._normalize_scenes(output, payload)
        output = self._attach_atlas_scene_contracts(output, payload)
        return output

    @staticmethod
    def _attach_atlas_scene_contracts(output: dict, payload: dict) -> dict:
        """Attach Section 5 Illustrated Atlas visual scene plans without breaking existing scene keys."""
        if not isinstance(output, dict) or not isinstance(output.get("scenes"), list):
            return output
        topic = str(payload.get("topic") or output.get("topic") or "").strip()
        try:
            from production.water import atlas_assets
            plan = atlas_assets.plan_topic_visual_concepts(topic, output["scenes"])
            output["atlas_visual_plan"] = {
                "style_identity": plan["style_identity"],
                "golden_reference": plan["golden_reference"],
                "domain": plan["domain"],
                "persistent_asset_ids": plan["persistent_asset_ids"],
                "scene_count": plan["scene_count"],
            }
        except Exception:
            pass
        return output

    # Mirrors production/water/episode.STOPWORDS: kept local so the agent layer
    # never imports the delivery renderer.
    _STOPWORDS = frozenset("""
    a an and are as at be because been before being below between both but by
    can cannot could did do does doing down during each even ever every few
    for from further gets getting go goes going had has have having he her
    here hers him his how however i if in into is it its itself just keep
    keeps like made make makes many may might more most much must my never no
    nor not now of on once one only or other our ours out over own really same
    shall she should show shows since so some still such take than that the
    their theirs them themselves then there these they thing things think this
    those through to too toward towards under until up very was way we well
    were what when where which while who whom why will with would you your
    we'll it's don't doesn't isn't aren't won't can't that's there's let's
    create visual metaphor clear simple recognizable objects expressive shapes
    clean educational composition help viewers understand spoken idea topic
    part this use must should would could
    """.split())

    @classmethod
    def _content_words(cls, text):
        """Subject vocabulary of a string, in order of appearance."""
        cleaned = "".join(
            c if c.isalnum() or c.isspace() else " " for c in str(text or "")
        )
        seen = []
        for word in cleaned.lower().split():
            word = word.strip('.\'"')
            if len(word) >= 3 and word not in cls._STOPWORDS and word not in seen:
                seen.append(word)
        return seen

    @classmethod
    def _subject_phrase(cls, topic, segment, limit=3):
        """The scene's own subject, in the topic's own words (max `limit`).

        Deterministic and topic-derived: nothing is invented, and no topic is
        hardcoded. Prefers topic words that the narration segment actually
        uses, so the on-screen subtitle stays on subject for that scene.
        """
        topic_words = cls._content_words(topic)
        segment_words = set(cls._content_words(segment))
        shared = [w for w in topic_words if w in segment_words]
        chosen = (shared or topic_words or cls._content_words(segment))[:limit]
        if not chosen:
            return "The scene subject"
        phrase = " ".join(chosen)
        return phrase[0].upper() + phrase[1:]

    def demo_response(self, payload):
        import re

        idea = payload.get("idea", {})
        script = payload.get("script", {})

        if not isinstance(idea, dict):
            idea = {}
        if not isinstance(script, dict):
            script = {}

        topic = str(
            payload.get("topic")
            or idea.get("topic")
            or idea.get("working_title")
            or script.get("title")
            or "An interesting question"
        ).strip()

        # execute() hands demo_response the COMPACT payload (v0.8), which
        # carries "narration" directly and has no "script" object. Reading
        # only script.narration silently collapsed demo storyboards to one
        # scene; accept both shapes so demo restores its documented
        # "up to six balanced scene groups" behavior.
        narration = str(payload.get("narration") or "").strip()

        if not narration:
            narration = str(script.get("narration", "")).strip()

        if not narration:
            narration = topic

        group_texts = self._split_narration_for_scenes(script, narration, 6)
        groups = [[g] for g in group_texts] if group_texts else [[narration]]

        target_duration = float(
            payload.get("target_duration_seconds", 80.0)
        )
        scene_duration = target_duration / len(groups)

        scenes = []
        total_scenes = len(groups)
        demo_transitions = (
            "fade_in",
            "zoom_through",
            "mask_reveal",
            "match_cut",
            "whip_pan",
            "dip_to_dark",
        )
        demo_cameras = (
            "Establishing wide, smooth push-in.",
            "Dynamic zoom-in toward core mechanism.",
            "Horizontal tracking pan across layered process.",
            "Macro detail push with controlled depth parallax.",
            "Elevated aerial track linking scale and effect.",
            "Smooth pull-back to resolve full system.",
        )

        for index, group in enumerate(groups, start=1):
            segment = " ".join(group)
            # A description of what is on screen — never an instruction. This
            # text becomes the plate's subtitle through episode.derive_subtitle
            # and feeds the renderer's motif classification, so it must carry
            # the scene's own subject vocabulary (TerraMind V2.1 dimensions 2,
            # 5 and 8 are measured from it).
            subject = self._subject_phrase(topic, segment)

            if index == 1:
                camera = demo_cameras[0]
            elif index == total_scenes:
                camera = demo_cameras[-1]
            else:
                camera = demo_cameras[(index - 1) % len(demo_cameras)]
            transition = demo_transitions[min(index - 1, len(demo_transitions) - 1)]

            use_guide = (index == 1 or index == total_scenes or index % 2 == 1)
            scenes.append({
                "scene_number": index,
                "duration_seconds": round(scene_duration, 2),
                "narration_segment": segment,
                "visual_description": f"{subject} rich illustrated 2D cartoon scene with cutaway detail.",
                "character_mode": "recurring_guide" if use_guide else "none",
                "character_action": (
                    "Topic guide introduces and points to key mechanism."
                    if use_guide
                    else "none — illustrated cutaway focus"
                ),
                "camera": camera,
                "motion": (
                    "Animate recognizable physical objects interacting visibly across the environment "
                    "with follow-camera continuity."
                ),
                "transition": transition,
                "sound_effect": (
                    "Subtle environmental ambience and mechanical motion cue."
                ),
            })

        return {
            "visual_style": (
                "Rich Illustrated Cartoon Explainer — 2D cartoon storytelling, recurring guide character, "
                "rich illustrated assets, story-driven animation, and topic-adaptive color palette."
            ),
            "mascot_bible": {
                "character_policy": "recurring_guide",
                "character": (
                    "Consistent topic-appropriate illustrated guide appearing on intro, explanation, "
                    "comparison, and closing shots while stepping aside on pure macro cutaways."
                ),
            },
            "scenes": scenes,
            "continuity_rules": [
                "Use topic-adaptive color palettes while keeping typography, cel outlines, and guide identity consistent.",
                "Connect consecutive scenes with motivated follow-camera choreography and narrative transitions.",
                "Show recognizable illustrated objects, environments, and interactions before relying on schematic diagrams.",
                "Keep all illustrations and guide figures cleanly inside the frame safe zone above lower subtitles.",
                "Preserve the complete narration verbatim across all storyboard scenes.",
            ],
        }
