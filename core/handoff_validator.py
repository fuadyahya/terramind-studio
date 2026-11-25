import re
from typing import Any

from core.utils import optional_float, optional_int

# Derivational suffixes with their extra length guards (the remaining
# stem must exceed len(suffix) + guard characters). "-ant" is deliberately
# absent: it collapsed "important" onto the unrelated word "import".
# "-ance" is stricter than "-ence" because "distance" must not shrink
# onto short stems.
_DERIVATIONAL_RULES = (
    ("tional", 3),
    ("tion", 3),
    ("sion", 3),
    ("ence", 3),
    ("ent", 3),
    ("ance", 4),
    ("ment", 3),
    ("ness", 3),
    ("ity", 3),
    ("ly", 3),
)

# Stems the -ence/-ent rules may never produce. "sentence" collapsing
# onto "sent" (< mittere) vs "sentence" (< sententia) are two unrelated
# families; collapsing them produced false-positive matches.
_BLOCKED_DERIVATIONAL_STEMS = frozenset({"sent"})


def _token_variants(token):
    """Return all plausible stems for a single token.

    Deterministic and conservative on purpose: it collapses the
    inflectional variants that caused false-negative handoff rejections
    (e.g. "languages"/"language", "different"/"differ",
    "volcanoes"/"volcano", "migration"/"migrate") without pretending to
    be a full Porter stemmer or a semantic model. Every token on both
    sides of a comparison goes through the same function, so genuine
    mismatches are still rejected.

    Intentionally NOT handled (accepted, documented gaps):
    "-ize"/"-ization" families, "-ceive"/"-ception",
    "-solve"/"-solution", and synonyms of any kind. These produce
    false negatives at worst, never false positives beyond the
    documented families.
    """
    word = str(token).lower()
    variants = {word}

    if word.endswith("'s"):
        word = word[:-2]
        variants.add(word)

    # Noun/verb inflection: -ies -> -y, then -es and -s plurals.
    if len(word) > 4 and word.endswith("ies"):
        variants.add(word[:-3] + "y")
    if len(word) > 3 and word.endswith("es"):
        variants.add(word[:-2])
    if (
        len(word) > 3
        and word.endswith("s")
        and not word.endswith(("ss", "us", "is"))
    ):
        variants.add(word[:-1])

    # Final silent "e" (Porter step 5a): "state" -> "stat",
    # "operate" -> "operat", "argue" -> "argu", which is what makes the
    # "-ment"/"-tion" expansions meet their verb forms. Disabled for
    # "ee" endings ("agree" -> not "agr") and words of five letters or
    # fewer are kept to avoid collisions on short stems.
    if len(word) > 4 and word.endswith("e") and not word.endswith("ee"):
        variants.add(word[:-1])

    # -ing / -ed forms, including consonant-doubling (running -> run).
    for candidate in list(variants):
        for suffix in ("ing", "ed"):
            if len(candidate) > len(suffix) + 2 and candidate.endswith(suffix):
                stem = candidate[: -len(suffix)]
                variants.add(stem)
                if (
                    len(stem) >= 4
                    and stem[-1] == stem[-2]
                    and stem[-1] not in "aeiou"
                ):
                    variants.add(stem[:-1])

    # Nominalization bridge for "-tion" words: adds the matching verb
    # forms, so "migration" -> "migrate", "create"/creation pair up, etc.
    # The X+"ute" variant is skipped when X already ends in "e" so that
    # "competition" never produces the unrelated "compute".
    for candidate in list(variants):
        if len(candidate) > 7 and candidate.endswith("tion"):
            base = candidate[:-4]
            variants.add(base + "te")
            variants.add(base + "ate")
            if not base.endswith("e"):
                variants.add(base + "ute")

    # Derivational suffixes, applied a bounded number of times so that
    # "differently" -> "different" -> "differ". The remaining stem must
    # exceed the suffix-specific guard so short words are left alone.
    for _ in range(2):
        changed = False
        for candidate in list(variants):
            for suffix, extra in _DERIVATIONAL_RULES:
                if len(candidate) <= len(suffix) + extra:
                    continue
                if not candidate.endswith(suffix):
                    continue
                stem = candidate[: -len(suffix)]
                if (
                    suffix in ("ence", "ent")
                    and stem in _BLOCKED_DERIVATIONAL_STEMS
                ):
                    continue
                variants.add(stem)
                changed = True
        if not changed:
            break

    return variants


def _variant_set(text):
    """Expand a text into the set of all token variants it contains."""
    return {
        variant
        for word in re.findall(r"[a-z0-9]+", str(text).lower())
        for variant in _token_variants(word)
    }


class HandoffValidator:
    """Deterministic validation for all 12 agent output contracts."""

    def __init__(self):
        self.stop_words = {
            "about", "after", "again", "also", "because", "could",
            "does", "from", "have", "into", "just", "more", "most",
            "that", "their", "there", "these", "this", "those",
            "through", "what", "when", "where", "which", "while",
            "with", "would", "your", "why", "how", "the", "and",
            "for", "are", "was", "were", "you", "can", "its", "in",
            # Function words excluded so topic tokens stay content words.
            "around", "across", "along", "among", "amongst", "toward",
            "towards", "upon", "under", "over", "above", "below",
            "beneath", "beside", "besides", "beyond", "between",
            "against", "throughout", "within", "without", "near", "via",
            "per", "out", "off", "every", "each", "many",
            "much", "some", "such", "own", "same", "than", "then",
            "even", "ever", "never", "always", "often", "sometimes",
            "usually", "really", "quite", "rather", "enough", "almost",
            "however", "therefore", "hence", "thus", "otherwise",
            "instead", "thing", "things", "people", "get", "make",
            "made", "take",
            # Auxiliaries and temporal connectives: never topic
            # discriminators ("why did ... before ... since ...").
            "did", "been", "being", "done", "doing",
            "before", "during", "since", "until", "unless",
        }

    @staticmethod
    def _dict(value):
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _list(value):
        return value if isinstance(value, list) else []

    @staticmethod
    def _normalize(text):
        return " ".join(str(text).lower().split())

    def _topic_tokens(self, topic):
        words = re.findall(r"[a-z0-9]+", str(topic).lower())
        return {
            word for word in words
            if len(word) > 2 and word not in self.stop_words
        }

    def _topic_overlap_detail(self, topic, text):
        """Return matched/missing topic terms for a candidate text.

        The pass threshold is unchanged (at least half of the topic's
        content terms must appear); only the matching is now
        morphologically fair.
        """
        topic_tokens = self._topic_tokens(topic)

        if not topic_tokens:
            return {
                "required": [],
                "matched": [],
                "missing": [],
                "ratio": 1.0,
                "passed": True,
            }

        text_variants = _variant_set(text)

        matched = sorted(
            word for word in topic_tokens
            if _token_variants(word) & text_variants
        )
        missing = sorted(topic_tokens - set(matched))
        ratio = len(matched) / len(topic_tokens)

        return {
            "required": sorted(topic_tokens),
            "matched": matched,
            "missing": missing,
            "ratio": round(ratio, 3),
            "passed": ratio >= 0.5,
        }

    def _topic_overlap(self, topic, text):
        return self._topic_overlap_detail(topic, text)["passed"]

    def validate(self, stage, topic, source, output):
        source = self._dict(source)
        output = self._dict(output)

        issues = []
        warnings = []
        topic_overlap = None
        source_verification = None

        def require(condition, message):
            if not condition:
                issues.append(message)

        if stage == "manager":
            for field in (
                "production_goal",
                "selected_pillar",
                "audience",
                "creative_principle",
                "handoff_notes",
            ):
                require(
                    bool(output.get(field)),
                    f"StudioManager field '{field}' is missing."
                )

        elif stage == "scout":
            for field in (
                "topic",
                "working_title",
                "content_angle",
                "opening_hook",
                "audience_question",
            ):
                require(
                    bool(output.get(field)),
                    f"TrendScout field '{field}' is missing."
                )

            scout_topic = str(output.get("topic", "")).strip()
            if scout_topic and topic:
                topic_overlap = self._topic_overlap_detail(topic, scout_topic)
                if not topic_overlap["passed"]:
                    issues.append(
                        "TrendScout selected a topic inconsistent with the requested topic."
                    )

        elif stage == "research":
            research_question = str(output.get("research_question", ""))
            key_claims = self._list(output.get("key_claims"))

            require(
                bool(research_question),
                "Research question is missing."
            )
            require(
                bool(key_claims),
                "Research key_claims must be a non-empty list."
            )

            source_status = str(
                output.get("source_status") or ""
            ).strip().lower()

            if source_status != "verified":
                warnings.append(
                    "Research sources have not been verified."
                )

            # Explicit source-verification state (production requirement).
            # A warning-only research report must never be readable as
            # evidence-verification success, and research that retrieved
            # zero relevant sources must never be reported as successful.
            # Gates fire only on fields the Researcher reports explicitly,
            # so the detail block stays purely observational.
            search_status = str(
                output.get("scholarly_search_status") or ""
            ).strip().upper()
            relevant_count = output.get("relevant_source_count")
            scholarly_sources = output.get("scholarly_sources")
            reported_count = relevant_count if isinstance(
                relevant_count, int) else (
                len(scholarly_sources)
                if isinstance(scholarly_sources, list) else None
            )
            source_verification = {
                "source_status": source_status or "unknown",
                "scholarly_search_status": search_status or "NOT_REPORTED",
                "relevant_source_count": reported_count,
                "evidence_verification": "NOT_ESTABLISHED",
                "note": (
                    "Retrieval, DOI metadata reachability, landing-page "
                    "checks, and identity checks never establish that a "
                    "source supports a claim. This stage reports candidate "
                    "material only; claim-level evidence remains unverified "
                    "until fact-check and human source review."
                ),
            }

            if search_status in {"FAILED", "NO_RELEVANT_SOURCES"}:
                issues.append(
                    "Research retrieval produced no usable sources "
                    f"(scholarly_search_status={search_status}). The research "
                    "stage is not successful and no claim can be "
                    "evidence-backed in this run."
                )
            elif isinstance(relevant_count, int) and relevant_count <= 0:
                issues.append(
                    "Research returned zero relevant sources after semantic "
                    "relevance filtering. The research stage is not "
                    "successful and no claim can be evidence-backed."
                )

            research_text = research_question + " " + " ".join(
                str(item.get("claim", ""))
                if isinstance(item, dict) else str(item)
                for item in key_claims
            )

            if research_text.strip():
                topic_overlap = self._topic_overlap_detail(
                    topic, research_text
                )
                if not topic_overlap["passed"]:
                    issues.append(
                        "Research output does not contain recognizable topic keywords."
                    )

        elif stage == "fact_check":
            verdict = output.get("verdict")
            require(
                verdict in {
                    "PASS_WITH_SOURCES",
                    "NEEDS_HUMAN_SOURCE_REVIEW",
                    "NEEDS_REVISION",
                },
                "FactChecker returned an unrecognized verdict."
            )

            for field in (
                "claim_assessments",
                "evidence_assessments",
                "issues",
                "safe_wording",
                "claims_that_must_not_be_used",
            ):
                require(
                    isinstance(output.get(field), list),
                    f"FactChecker field '{field}' must be a list."
                )

            require(
                "source_review_required" in output,
                "FactChecker source_review_required is missing."
            )

            # Vacuous-PASS guard: PASS_WITH_SOURCES with zero assessed
            # factual claims can never satisfy the quality gate, whether
            # the claim list was empty from the start or fully filtered
            # out (for example every claim UNRESOLVED).
            if verdict == "PASS_WITH_SOURCES":
                accounting = self._dict(output.get("claim_accounting"))
                assessed_count = accounting.get(
                    "claims_assessed_count",
                    output.get("claims_assessed_count"),
                )
                if not self._list(output.get("claim_assessments")) or (
                    isinstance(assessed_count, int) and assessed_count <= 0
                ):
                    issues.append(
                        "FactChecker returned PASS_WITH_SOURCES with zero "
                        "assessed factual claims. An empty or fully filtered "
                        "claim list can never satisfy the quality gate; the "
                        "verdict must be NEEDS_REVISION or an explicit "
                        "insufficient-evidence result."
                    )

        elif stage == "script":
            title = str(output.get("title", "")).strip()
            narration = str(output.get("narration", "")).strip()

            require(bool(title), "Script title is missing.")
            require(bool(narration), "Script narration is missing.")

            if narration:
                topic_overlap = self._topic_overlap_detail(topic, narration)
                if not topic_overlap["passed"]:
                    issues.append(
                        "Script narration does not contain recognizable topic keywords."
                    )

            research = self._dict(source.get("research"))
            if not self._list(research.get("key_claims")):
                warnings.append("Script received no research directions.")

            schema_issues = output.get("schema_issues")
            if isinstance(schema_issues, list):
                warnings.extend(
                    f"Scriptwriter schema: {issue}"
                    for issue in schema_issues
                    if str(issue).strip()
                )

            # Enforce FactChecker restrictions on the generated narration.
            fact_check = self._dict(source.get("fact_check"))
            assessments = self._list(
                fact_check.get("claim_assessments")
            )
            narration_check = " ".join(narration.lower().split())

            def normalize_for_match(value):
                value = str(value).lower()
                value = "".join(
                    char if char.isalnum() or char.isspace() else " "
                    for char in value
                )
                return " ".join(value.split())

            def contains_phrase(text, phrase):
                normalized_text = normalize_for_match(text)
                normalized_phrase = normalize_for_match(phrase)

                if not normalized_phrase:
                    return False

                return (
                    f" {normalized_phrase} "
                    in f" {normalized_text} "
                )

            for assessment in assessments:
                if not isinstance(assessment, dict):
                    continue

                claim = str(assessment.get("claim", "")).strip()
                status = str(
                    assessment.get("assessment", "")
                ).upper()
                safe_wording = str(
                    assessment.get("safe_wording", "")
                ).strip()

                if not claim:
                    continue

                if status == "INACCURATE":
                    if contains_phrase(narration_check, claim):
                        issues.append(
                            "Script uses an INACCURATE claim: " + claim
                            + " | Remove this claim from the narration "
                            "entirely; do not rephrase it."
                        )

                elif status == "NEEDS_QUALIFICATION":
                    if not safe_wording:
                        issues.append(
                            "FactChecker provided no safe wording for "
                            "a claim requiring qualification: " + claim
                            + " | The approved replacement sentence does "
                            "not exist; do not invent one."
                        )
                        continue

                    if not contains_phrase(narration_check, safe_wording):
                        issues.append(
                            "Script does not use the required safe wording "
                            "for a claim requiring qualification: " + claim
                            + " | Insert this approved sentence verbatim, "
                            "character for character: \"" + safe_wording
                            + "\" | Remove or replace the unqualified "
                            "claim sentence; do not leave it in the narration."
                        )
                    else:
                        remaining_narration = normalize_for_match(
                            narration_check
                        ).replace(
                            normalize_for_match(safe_wording),
                            " ",
                        )
                        if contains_phrase(remaining_narration, claim):
                            issues.append(
                                "Script repeats an unqualified claim outside "
                                "the approved safe wording: " + claim
                                + " | Remove the unqualified restatement; "
                                "keep only the approved wording."
                            )

            forbidden_claims = self._list(
                fact_check.get("claims_that_must_not_be_used")
            )
            for forbidden in forbidden_claims:
                forbidden = str(forbidden).strip()
                if forbidden and contains_phrase(narration_check, forbidden):
                    issues.append(
                        "Script uses a claim listed under "
                        "claims_that_must_not_be_used: " + forbidden
                        + " | Remove it from the narration entirely."
                    )

            # Unresolved research claims may appear only as explicit questions.
            unresolved = [
                item for item in self._list(research.get("key_claims"))
                if isinstance(item, dict)
                and str(item.get("research_classification", "")).upper()
                    == "UNRESOLVED"
            ]

            sentence_parts = re.findall(r"[^.!?]+[.!?]?", narration)
            for item in unresolved:
                claim = str(item.get("claim") or "").strip()
                if not claim:
                    continue
                normalized_claim = normalize_for_match(claim)
                for sentence in sentence_parts:
                    if contains_phrase(sentence, claim) and not sentence.strip().endswith("?"):
                        issues.append(
                            "Script presents an UNRESOLVED research claim "
                            "as an assertion (classification: UNRESOLVED, "
                            "no verified supporting evidence): " + claim
                            + " | Remove the assertion entirely, or "
                            "reframe it as an explicit open question "
                            "(ending with a question mark). Do not "
                            "paraphrase it into another factual statement."
                        )
                        break

        elif stage == "storyboard":
            script = self._dict(source.get("script"))
            narration = str(script.get("narration", "")).strip()
            scenes = self._list(output.get("scenes"))

            require(bool(scenes), "Storyboard has no scenes.")

            scene_text = " ".join(
                str(scene.get("narration_segment", "")).strip()
                for scene in scenes
                if isinstance(scene, dict)
            )

            require(
                self._normalize(scene_text) == self._normalize(narration),
                "Storyboard narration does not preserve the complete script."
            )

            # Creative Director records structural repairs/anomalies here;
            # surface them as warnings, never silently.
            schema_issues = output.get("schema_issues")
            if isinstance(schema_issues, list):
                warnings.extend(
                    f"Creative Director schema: {issue}"
                    for issue in schema_issues
                    if str(issue).strip()
                )

        elif stage == "animation":
            storyboard = self._dict(source.get("storyboard"))
            expected_scenes = self._list(storyboard.get("scenes"))
            planned_scenes = self._list(output.get("scene_asset_plan"))

            require(
                output.get("scene_count") == len(expected_scenes),
                "Animation scene_count does not match storyboard."
            )
            require(
                len(planned_scenes) == len(expected_scenes),
                "Animation scene_asset_plan does not cover every storyboard scene."
            )

        elif stage == "voice":
            script = self._dict(source.get("script"))
            narration = self._normalize(script.get("narration", ""))
            spoken_text = self._normalize(output.get("spoken_text", ""))

            require(bool(spoken_text), "VoiceDirector spoken_text is missing.")
            require(
                spoken_text == narration,
                "VoiceDirector changed or omitted the script narration."
            )

        elif stage == "editor":
            storyboard = self._dict(source.get("storyboard"))
            expected_scenes = [
                scene
                for scene in self._list(storyboard.get("scenes"))
                if isinstance(scene, dict)
            ]

            expected_numbers = []
            expected_durations = {}

            for index, scene in enumerate(expected_scenes, start=1):
                number = optional_int(scene.get("scene_number"))
                if number is None:
                    number = index
                expected_numbers.append(number)
                duration = optional_float(scene.get("duration_seconds"))
                if duration is not None:
                    expected_durations.setdefault(number, duration)

            timeline = self._list(output.get("timeline"))
            actual_numbers = [
                optional_int(entry.get("scene_number"))
                if isinstance(entry, dict)
                else None
                for entry in timeline
            ]
            mapped_numbers = [n for n in actual_numbers if n is not None]

            expected_set = set(expected_numbers)
            present = set(mapped_numbers)
            missing = sorted(expected_set - present)
            unexpected = sorted(present - expected_set)
            duplicates = sorted(
                number for number in present
                if mapped_numbers.count(number) > 1
            )
            unnumbered = sum(1 for number in actual_numbers if number is None)

            if (
                len(timeline) != len(expected_scenes)
                or missing
                or unexpected
                or duplicates
                or unnumbered
            ):
                issues.append(
                    "VideoEditor timeline does not match the storyboard "
                    f"(expected {len(expected_scenes)} scenes numbered "
                    f"{expected_numbers}, got {len(timeline)} timeline "
                    f"entries with scene_numbers "
                    f"{actual_numbers[:20]}"
                    f"{'...' if len(actual_numbers) > 20 else ''}; "
                    f"missing: {missing or 'none'}; "
                    f"duplicates: {duplicates or 'none'}; "
                    f"unexpected: {unexpected or 'none'}; "
                    f"unnumbered entries: {unnumbered})."
                )

            if duplicates:
                issues.append(
                    "Duplicate scene_number(s) in VideoEditor timeline: "
                    f"{duplicates}. Each storyboard scene requires exactly "
                    "one timeline entry."
                )

            if missing:
                issues.append(
                    "Missing storyboard scene_number(s) in VideoEditor "
                    f"timeline: {missing}."
                )

            if unexpected:
                issues.append(
                    "Unexpected scene_number(s) in VideoEditor timeline "
                    f"that are not in the storyboard: {unexpected}."
                )

            if unnumbered:
                issues.append(
                    f"{unnumbered} VideoEditor timeline "
                    f"entr{'y is' if unnumbered == 1 else 'ies are'} "
                    "missing a valid scene_number."
                )

            if not (missing or unexpected or duplicates or unnumbered):
                if actual_numbers != expected_numbers:
                    issues.append(
                        "VideoEditor timeline entries are not in "
                        "storyboard order."
                    )

            for entry in timeline:
                if not isinstance(entry, dict):
                    continue
                number = optional_int(entry.get("scene_number"))
                expected_duration = expected_durations.get(number)
                if expected_duration is None:
                    continue
                actual_duration = optional_float(
                    entry.get("duration_seconds")
                )
                if actual_duration is None or abs(
                    actual_duration - expected_duration
                ) > 0.001:
                    issues.append(
                        f"duration_seconds mismatch for scene {number}: "
                        f"timeline has {entry.get('duration_seconds')!r}, "
                        f"storyboard requires {expected_duration}."
                    )

            normalization = output.get("timeline_normalization")
            if isinstance(normalization, dict):
                if normalization.get("status") == "CONFLICT":
                    conflict_bits = []
                    dropped = normalization.get("dropped_unmappable_entries")
                    if dropped:
                        conflict_bits.append(
                            f"{dropped} timeline entr"
                            f"{'y was' if dropped == 1 else 'ies were'} "
                            "missing a valid scene_number and could not "
                            "be mapped to a storyboard scene"
                        )
                    dups = normalization.get("duplicate_scene_numbers")
                    if dups:
                        conflict_bits.append(
                            f"duplicate scene_number(s) {dups}"
                        )
                    unexpected = normalization.get("unexpected_scene_numbers")
                    if unexpected:
                        conflict_bits.append(
                            f"scene_number(s) {unexpected} not present "
                            "in the storyboard"
                        )
                    issues.append(
                        "Deterministic timeline repair could not resolve "
                        "conflicts: "
                        + "; ".join(conflict_bits or ["unknown conflict"])
                        + ". The storyboard was kept as the source of "
                        "truth; manual or model intervention is required."
                    )
                elif normalization.get("status") == "REPAIRED":
                    added = normalization.get("added_scene_numbers") or []
                    detail = (
                        f"added storyboard scene(s) {added}"
                        if added
                        else "adjusted scene order/durations"
                    )
                    warnings.append(
                        "Timeline was repaired deterministically from the "
                        f"storyboard ({detail}); LLM transitions and "
                        "editing details were preserved."
                    )

        elif stage == "quality":
            require(
                output.get("status") in {
                    "APPROVED_FOR_HUMAN_REVIEW",
                    "BLOCKED",
                },
                "QualityController returned an unrecognized status."
            )
            require(
                isinstance(output.get("checks"), dict),
                "QualityController checks must be a dictionary."
            )
            require(
                isinstance(output.get("blockers"), list),
                "QualityController blockers must be a list."
            )
            require(
                isinstance(output.get("required_actions"), list),
                "QualityController required_actions must be a list."
            )
            require(
                isinstance(output.get("score_out_of_100"), (int, float)),
                "QualityController score is missing or invalid."
            )

        elif stage == "publisher":
            script = self._dict(source.get("script"))
            title = str(output.get("title", "")).strip()
            description = str(output.get("description", "")).strip()
            script_title = str(script.get("title", "")).strip()
            narration = str(script.get("narration", "")).strip()

            require(bool(title), "Publisher title is missing.")
            require(bool(description), "Publisher description is missing.")
            require(
                title == script_title,
                "Publisher title differs from Scriptwriter title."
            )
            require(
                bool(narration)
                and self._normalize(narration[:100])
                in self._normalize(description),
                "Publisher description does not contain the script opening."
            )
            require(
                bool(self._list(output.get("hashtags"))),
                "Publisher hashtags are missing."
            )
            require(
                bool(self._list(output.get("tags"))),
                "Publisher tags are missing."
            )

        elif stage == "analyst":
            for field in (
                "success_metrics",
                "hypotheses",
                "experiment_ideas",
                "data_needed_after_publish",
            ):
                require(
                    bool(self._list(output.get(field))),
                    f"GrowthAnalyst field '{field}' must be a non-empty list."
                )

        else:
            issues.append(f"Unknown validation stage: {stage}")

        if issues:
            status = "BLOCKED"
        elif warnings:
            status = "WARNING"
        else:
            status = "PASS"

        report = {
            "stage": stage,
            "topic": topic,
            "status": status,
            "issues": issues,
            "warnings": warnings,
            "revision_attempts": 0,
        }
        if topic_overlap is not None:
            # Additive observability: lets the revision loop and the job
            # folder tell the model (and humans) exactly which content
            # terms were missing. Never affects pass/fail semantics.
            report["topic_overlap"] = topic_overlap
        if source_verification is not None:
            # Additive observability for the research stage: makes the
            # source-verification state explicit in the job folder so a
            # WARNING report can never be misread as verified evidence.
            report["source_verification"] = source_verification
        return report

    @staticmethod
    def revision_feedback(report):
        messages = list(report.get("issues", [])) + list(report.get("warnings", []))

        detail = report.get("topic_overlap") or {}
        missing = detail.get("missing") or []
        if missing:
            # Actionable correction signal: name the exact topic stems the
            # output failed to mention, without changing the gate itself.
            messages.append(
                "Include the requested topic's key term(s) explicitly "
                "and naturally in the text: "
                + ", ".join(missing)
                + "."
            )

        if not messages:
            return "No revision required."

        return (
            f"Please revise your {report.get('stage', 'agent')} output. "
            "Preserve the original topic and all verified information. "
            "Resolve these validation findings: "
            + " ".join(messages)
        )
