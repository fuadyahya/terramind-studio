from agents.base import BaseAgent
from core.duration_policy import (
    DEFAULT_SPEECH_RATE,
    HARD_DURATION_LIMIT_SECONDS,
    TARGET_DURATION_SECONDS,
    TARGET_WORDS_MAX,
    TARGET_WORDS_MIN,
    estimate_narration_duration_seconds,
)
from core.evidence import (
    GATE_CONTRADICTED_BLOCKED,
    GATE_INSUFFICIENT_EVIDENCE,
    STATUS_CONTRADICTED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_VERIFIED,
    build_canonical_claims,
    normalize_claim_record,
)
from core.llm import LLMTruncatedError, TruncatedResponseError
from core.storytelling import build_script_segments, evaluate_readability
from core.utils import word_count


class ScriptSchemaError(ValueError):
    """Raised before any LLM call when the payload contract is unusable.

    Distinct from LLMTruncatedError (model ran out of output budget) and
    from validation BLOCKED (model produced output that fails the gate):
    here the requested generation can never succeed, so no LLM call is
    made at all.
    """


def _partition_claims(key_claims):
    """Split research claims by narration usability.

    Normalizes both dict-form and string-form claims via the shared canonical
    normalizer so claims are never silently dropped during handoff.

    EVIDENCE_BACKED: usable with cautious framing (must have traceable source IDs).
    CONTEXTUAL (or unclassified): usable only with explicit qualification.
    UNRESOLVED: never usable as factual narration — open questions only.
    """
    verified, contextual, unresolved = [], [], []
    seen_keys = set()

    for idx, raw_item in enumerate(key_claims, start=1):
        item = normalize_claim_record(raw_item, index=idx)
        if item is None:
            continue
        key = " ".join(item["claim"].lower().split())
        if key in seen_keys:
            continue
        seen_keys.add(key)

        classification = item["research_classification"]

        if classification == "EVIDENCE_BACKED":
            ids = list(item.get("evidence_source_ids") or []) + list(
                item.get("direct_evidence_source_ids") or []
            )
            if ids:
                verified.append(item)
            else:
                # No traceable evidence ids on a claim labeled
                # EVIDENCE_BACKED: treat it as unusable, never promote it.
                unresolved.append(item)
        elif classification == "UNRESOLVED":
            unresolved.append(item)
        else:
            contextual.append(item)

    return verified, contextual, unresolved


def _compact_claim(item):
    keep_fields = (
        "claim_id", "claim", "claim_text", "claim_type",
        "verification_needed", "verification_status",
        "research_classification", "evidence_source_ids",
        "direct_evidence_source_ids",
        "contextual_evidence_source_ids",
        "evidence_basis", "evidence_status",
        "safe_wording", "limitations",
    )
    return {key: item[key] for key in keep_fields if key in item}


def _ensure_usable_evidence(payload):
    """Fail closed when research offers no usable factual material.

    The exact production failure (job 20261117T064104Z): every claim was
    UNRESOLVED, the model still asserted one as fact, and the handoff
    gate blocked it — twice. If no claim can be stated responsibly, we
    refuse to generate instead of inventing an answer.
    """
    story_bp = payload.get("story_blueprint")
    if isinstance(story_bp, dict) and not story_bp.get("requires_historical_citations", True):
        # Creative/traditional Story Engine modes rely on StoryArchitect beats and
        # Story QA epistemic classification instead of scholarly empirical citations.
        return

    research = payload.get("research")

    # Legacy callers may omit research entirely; keep that behavior.
    if research is None:
        return

    if not isinstance(research, dict):
        research = {}

    key_claims = research.get("key_claims")

    if key_claims is None:
        # Research present but no claim list at all: nothing verified.
        raise ScriptSchemaError(
            "Research produced no key_claims at all. Refusing to invent "
            "a scientifically responsible script. Regenerate the research "
            "stage or narrow the topic."
        )

    if not isinstance(key_claims, list):
        raise ScriptSchemaError(
            "Research key_claims is not a list. Refusing to generate "
            "from an unusable payload."
        )

    if not key_claims:
        raise ScriptSchemaError(
            "Insufficient verified evidence: research returned zero "
            "claims. Refusing to invent a scientifically responsible "
            "script. Narrow the topic or supply stronger sources."
        )

    verified, contextual, _unresolved = _partition_claims(key_claims)

    fact_check = payload.get("fact_check")
    if isinstance(fact_check, dict):
        gate_status = str(fact_check.get("evidence_gate_status") or "").upper().strip()
        if gate_status == GATE_CONTRADICTED_BLOCKED:
            raise ScriptSchemaError(
                "Evidence gate blocked script generation (CONTRADICTED_BLOCKED): "
                "one or more claims were contradicted or rejected by Fact Checker. "
                "Resolve 03_fact_check.json before writing a script."
            )
        if gate_status == GATE_INSUFFICIENT_EVIDENCE and not verified and not contextual:
            raise ScriptSchemaError(
                "Insufficient verified evidence (evidence_gate_status=INSUFFICIENT_EVIDENCE): "
                "zero usable verified or partially verified claims exist. "
                "Run targeted evidence recovery or narrow the topic."
            )
        # Check canonical claims when Fact Checker assessments are supplied
        if fact_check.get("claim_assessments") is not None:
            canonical = build_canonical_claims(research, fact_check)
            contradicted = [c for c in canonical if c["verification_status"] == STATUS_CONTRADICTED]
            usable_canonical = [
                c for c in canonical
                if c["verification_status"] in (STATUS_VERIFIED, STATUS_PARTIALLY_VERIFIED)
            ]
            if contradicted and not usable_canonical:
                raise ScriptSchemaError(
                    "Insufficient verified evidence: all assessed claims were "
                    "CONTRADICTED or UNRESOLVED. Refusing to invent factual explanations."
                )

    if not verified and not contextual:
        raise ScriptSchemaError(
            "Insufficient verified evidence: every research claim is "
            "UNRESOLVED. Refusing to invent causal explanations. "
            "Regenerate the research stage or narrow the topic."
        )


def _ensure_qualification_safe_wordings(payload):
    """Fail clearly instead of asking the model to guess safe wording.

    Any NEEDS_QUALIFICATION claim with an empty safe_wording means the
    gate would block whatever the model produced; the approved wording
    exists only in the fact check, so it must exist there.
    """
    fact = payload.get("fact_check")
    if not isinstance(fact, dict):
        return

    missing = []
    for item in fact.get("claim_assessments") or []:
        if not isinstance(item, dict):
            continue

        if str(item.get("assessment", "")).upper() != (
            "NEEDS_QUALIFICATION"
        ):
            continue

        claim = str(item.get("claim", "")).strip()
        wording = str(item.get("safe_wording", "")).strip()

        if claim and not wording:
            missing.append(claim)

    if missing:
        preview = "; ".join(missing[:3])
        raise ScriptSchemaError(
            "Fact Checker flagged NEEDS_QUALIFICATION claim(s) without "
            f"approved safe wording: {preview}. Refusing to ask the "
            "model to invent a replacement. Review 03_fact_check.json "
            "and regenerate the fact check."
        )


class Scriptwriter(BaseAgent):
    role = "Scriptwriter"

    _REQUIRED_TEXT_FIELDS = ("title", "hook", "narration", "closing_line")

    TRUNCATION_RECOVERY_NOTE = (
        "\n\nTRUNCATION RECOVERY - one attempt only. Your previous reply "
        "was cut off by the output token cap and was rejected incomplete. "
        "Rewrite the COMPLETE script from scratch in tighter prose: same "
        "safety rules and factual framing, but minimal wording. "
        "Narration near the low end of target_words is acceptable. Keep the "
        "whole reply under 700 output tokens. Return the same JSON object "
        "with every required field."
    )

    system_prompt = """You are an educational storyteller writing spoken American English scripts for curious general-audience short videos (TerraMind).

DURATION (STRICT 90s MAX): Target 75-85 seconds (~80s ideal, HARD MAX 90s — never exceed). Write 205-240 spoken words (6 short conversational beats of ~35-40 words each) focused on ONE clear central idea.

GENERAL-AUDIENCE STORYTELLING:
- Write for curious everyday viewers with NO specialist background; never sound like a textbook.
- Explain one idea at a time; translate any scientific term immediately in plain everyday words.
- Use relatable, accurate analogies and crisp speakable sentences (10-20 words, varied rhythm).
- MANDATORY CURIOSITY HOOK (OPENING SENTENCE): Open Scene 1 with a sharp, specific curiosity question (ending with "?") or a vivid counter-intuitive puzzle that directly names the episode's core phenomenon and gives viewers a compelling reason to watch to the end. NEVER open with flat textbook definitions, filler, or clichés ("Have you ever wondered...", "Did you know...", "In this video...", "Today we explore...").
- MANDATORY SUBJECT CONTINUITY (ALL SCENES): Anchor at least 4 of the 6 beats (>=60% of scenes) explicitly to the episode's central topic terms/phenomenon so every cut advances one coherent causal chain (Curiosity Problem -> Physical/Cognitive Mechanism -> Concrete Evidence -> Memorable Payoff). Never drift into unrelated tangents. End with a memorable insight.

FACTUAL RULES:
- Never invent interviews, experiments, facts, numbers, quotes, citations, or DOIs. Keep the topic's key words.
- MANDATORY: for every NEEDS_QUALIFICATION claim, include its safe_wording sentence verbatim; never state the unqualified claim.
- Never repeat claims in claims_that_must_not_be_used.
- key_claims = usable claims only: EVIDENCE_BACKED/VERIFIED (accurate framing) or CONTEXTUAL/PARTIALLY_VERIFIED (qualified). UNRESOLVED claims are never facts; open_questions may appear only as open questions.
- UNRESOLVED-as-fact flagged in revision: DELETE it or reframe as an open question.
- Treat candidate sources as research leads, not verified evidence. If verdict is NEEDS_HUMAN_SOURCE_REVIEW, never call sources independently verified.
- No production notes, timestamps, or stage directions in narration.

OUTPUT - return exactly one JSON object:
{"title": "...", "hook": "...", "narration": "...", "closing_line": "...", "word_count": 0, "pronunciation_notes": []}
- title: concise and accurate. hook: one vivid curiosity sentence (no clichés).
- narration: complete spoken narration (~205-240 words for 75-85s, strictly <=90s). closing_line: one memorable closing sentence.
- pronunciation_notes: at most 5 short entries ("Term: spoken-guide"); [] if none.
- Budget: keep the WHOLE reply under 750 output tokens. No commentary or markdown fences.

VALIDATION REVISION MODE:
If payload contains validation_feedback, resolve every finding using previous_output as the draft to repair. Include named topic keywords naturally. Return the complete corrected JSON with every required field. Never invent facts to fix formatting."""

    @staticmethod
    def _compact_payload(payload):
        """Reduce LLM context while preserving claims and evidence limitations."""
        compact = dict(payload)

        idea = payload.get("idea", {})
        if not isinstance(idea, dict):
            idea = {}

        idea_fields = (
            "topic", "pillar", "working_title", "content_angle",
            "opening_hook", "audience_question", "why_it_may_work",
            "evergreen_or_trend",
        )
        compact["idea"] = {
            key: idea[key] for key in idea_fields if key in idea
        }

        research = payload.get("research", {})
        if not isinstance(research, dict):
            research = {}

        all_claims = research.get("key_claims", [])
        if not isinstance(all_claims, list):
            all_claims = []
        verified, contextual, unresolved = _partition_claims(all_claims)

        # Factual narration may draw on usable claims only. UNRESOLVED
        # claims are never merged into the factual list.
        claims = [
            _compact_claim(item)
            for item in (verified + contextual)[:12]
        ]
        unusable = [
            {
                "claim": item.get("claim", ""),
                "research_classification": "UNRESOLVED",
                "evidence_status": item.get("evidence_status", "NOT_YET_CHECKED"),
            }
            for item in unresolved[:12]
        ]

        evidence = []
        for item in research.get("evidence_map", []):
            if isinstance(item, dict):
                candidates = item.get("candidate_sources", [])
                evidence.append({
                    "claim": item.get("claim", ""),
                    "mapping_status": item.get("mapping_status", "UNKNOWN"),
                    "candidate_source_count": (
                        len(candidates) if isinstance(candidates, list) else 0
                    ),
                })

        unresolved_questions = research.get(
            "unresolved_research_questions", []
        )
        if not isinstance(unresolved_questions, list):
            unresolved_questions = []

        uncertainty = research.get("uncertainty_notes", [])
        if not isinstance(uncertainty, list):
            uncertainty = []
        # Bound the context further: keep the first notes and cap each
        # note's length. Full text remains in the job folder artifacts.
        uncertainty = [str(note)[:400] for note in uncertainty[:8]]

        compact["research"] = {
            "research_question": research.get("research_question"),
            "source_status": research.get("source_status"),
            "scholarly_search_status": research.get("scholarly_search_status"),
            "key_claims": claims,
            "verified_claim_count": len(verified),
            "contextual_claim_count": len(contextual),
            "unresolved_claims": unusable,
            "unresolved_research_questions": [
                str(question)[:300] for question in unresolved_questions[:8]
            ],
            "open_questions": [
                str(question)[:300] for question in unresolved_questions[:8]
            ],
            "evidence_map": evidence,
            "uncertainty_notes": uncertainty,
        }

        fact = payload.get("fact_check", {})
        if not isinstance(fact, dict):
            fact = {}

        assessments = []
        for item in fact.get("claim_assessments", []):
            if isinstance(item, dict):
                assessments.append({
                    key: item[key]
                    for key in ("claim", "assessment", "reason", "safe_wording")
                    if key in item
                })

        compact["fact_check"] = {
            "verdict": fact.get("verdict"),
            "evidence_gate_status": fact.get("evidence_gate_status"),
            "publication_approval_status": fact.get("publication_approval_status"),
            "claim_assessments": assessments,
            "safe_wording": fact.get("safe_wording", []),
            "claims_that_must_not_be_used": fact.get(
                "claims_that_must_not_be_used", []
            ),
            "issues": fact.get("issues", []),
            "source_review_required": fact.get("source_review_required"),
            "source_status_at_decision": fact.get("source_status_at_decision"),
            "eligible_source_count": fact.get("eligible_source_count"),
            "approved_pair_count": fact.get("approved_pair_count"),
        }

        compact["safe_wording"] = fact.get("safe_wording", [])
        compact["must_avoid"] = fact.get(
            "claims_that_must_not_be_used", []
        )
        return compact

    @classmethod
    def _validate_script(cls, script):
        """Validate required Scriptwriter fields and types.

        Never invents, fills, or fabricates field values: issues are
        recorded on the script as ``schema_issues`` so the handoff
        validator can surface them (title/narration are hard gates; the
        rest are reported as warnings). Returns the list of issues.
        """
        issues = []

        if not isinstance(script, dict):
            raise ValueError(
                "Scriptwriter output must be a JSON object."
            )

        for field in cls._REQUIRED_TEXT_FIELDS:
            value = script.get(field)

            if value is None:
                issues.append(f"missing required field '{field}'")
                continue

            if not isinstance(value, str):
                issues.append(
                    f"required field '{field}' must be a string, "
                    f"got {type(value).__name__}"
                )
                script[field] = str(value)
                continue

            if not value.strip():
                issues.append(f"required field '{field}' is empty")

        notes = script.get("pronunciation_notes")

        if notes is None:
            issues.append("missing required field 'pronunciation_notes'")
            script["pronunciation_notes"] = []
        elif not isinstance(notes, list):
            issues.append(
                "required field 'pronunciation_notes' must be a list, "
                f"got {type(notes).__name__}"
            )
            script["pronunciation_notes"] = []
        elif len(notes) > 5:
            script["pronunciation_notes"] = [str(note) for note in notes[:5]]
            issues.append(
                "pronunciation_notes exceeded 5 entries; kept the first 5"
            )

        return issues

    @classmethod
    def _recover_from_truncation(cls, llm, system_prompt, request_payload):
        """Issue exactly one tighter rewrite after an output-cap truncation.

        The retry deliberately shrinks the input (no previous_output, no
        duplicated revision scaffolding) and tightens the written output.
        Any failure of this attempt propagates to the caller; there is no
        unbounded retry loop.
        """
        recovery_payload = {}

        for key in ("idea", "target_words", "target_duration_seconds"):
            if key in request_payload:
                recovery_payload[key] = request_payload[key]

        research = request_payload.get("research") or {}
        if isinstance(research, dict):
            claims = [
                {
                    claim_key: claim.get(claim_key)
                    for claim_key in (
                        "claim", "research_classification", "evidence_status",
                    )
                    if claim.get(claim_key) is not None
                }
                for claim in (research.get("key_claims") or [])[:6]
                if isinstance(claim, dict)
            ]
            recovery_payload["research"] = {
                "research_question": research.get("research_question"),
                "source_status": research.get("source_status"),
                "scholarly_search_status": research.get(
                    "scholarly_search_status"
                ),
                "key_claims": claims,
                "unresolved_research_questions": [
                    str(item)[:200]
                    for item in (research.get("unresolved_research_questions") or [])[:5]
                ],
            }

        fact_check = request_payload.get("fact_check") or {}
        if isinstance(fact_check, dict):
            assessments = [
                {
                    assessment_key: assessment.get(assessment_key)
                    for assessment_key in (
                        "claim", "assessment", "safe_wording",
                    )
                    if assessment.get(assessment_key) is not None
                }
                for assessment in (fact_check.get("claim_assessments") or [])[:6]
                if isinstance(assessment, dict)
            ]
            recovery_payload["fact_check"] = {
                "verdict": fact_check.get("verdict"),
                "claim_assessments": assessments,
                "claims_that_must_not_be_used": fact_check.get(
                    "claims_that_must_not_be_used", []
                ),
            }

        for key in ("safe_wording", "must_avoid"):
            if key in request_payload:
                recovery_payload[key] = request_payload[key]

        revision_feedback = None
        revision = request_payload.get("revision_requirements")
        if isinstance(revision, dict):
            revision_feedback = revision.get("validation_feedback")

        if revision_feedback:
            recovery_payload["validation_feedback"] = revision_feedback

        recovery_prompt = system_prompt + cls.TRUNCATION_RECOVERY_NOTE
        return llm.chat_json(recovery_prompt, recovery_payload)

    def execute(self, payload):
        if self.demo:
            return self.demo_response(payload)

        if self.llm is None:
            raise RuntimeError("Scriptwriter: LLM provider is not configured")

        if hasattr(self.llm, "set_agent_context"):
            self.llm.set_agent_context(self.role)

        # Fail fast: no NEEDS_QUALIFICATION claim may lack approved
        # safe wording. Otherwise the generation is guaranteed to be
        # unusable and we do not spend CPU asking the model anyway.
        _ensure_qualification_safe_wordings(payload)

        # Fail closed: insufficient verified evidence -> no script at
        # all. We never let the model invent causal explanations.
        _ensure_usable_evidence(payload)

        request_payload = self._compact_payload(payload)
        system_prompt = self.system_prompt
        story_bp = payload.get("story_blueprint")
        if isinstance(story_bp, dict) and not story_bp.get("requires_historical_citations", True):
            system_prompt += (
                "\n\nSTORY ENGINE MODE: Follow the 6 narrative beats in `story_blueprint` "
                f"({story_bp.get('story_subtype', 'original_drama')}). "
                f"Disclosure rule: {story_bp.get('disclosure', 'Frame honestly as story/fiction.')} "
                "CRITICAL OPENING HOOK: The VERY FIRST sentence of narration MUST open as an intriguing question ending with '?' "
                "(e.g., 'What happens when a sealed parcel waits in silence for forty years?'). "
                "Do not claim fictional or folklore events are verified scientific documentary proof. "
                "Write a vivid, spoken-ready 185-215 word narration in JSON with keys: "
                "title, central_question, target_audience, narrative_angle, hook, narration, closing_line."
            )

        validation_feedback = payload.get("validation_feedback")
        if validation_feedback:
            system_prompt += (
                "\n\nIMPORTANT: THIS IS A VALIDATION REVISION. "
                "Resolve every item in validation_feedback. "
                "Return all required Scriptwriter fields, especially title "
                "and narration. Use previous_output as the draft to repair. "
                "Do not omit fields or return only the changed field."
            )
            # Build the mandatory safe-wording contract from the ORIGINAL
            # (uncompacted) payload — never the compact copy — so the
            # approved wording cannot be lost by context trimming.
            original_fact = payload.get("fact_check")
            if not isinstance(original_fact, dict):
                original_fact = {}

            qualification_items = []
            for item in original_fact.get("claim_assessments", []):
                if not isinstance(item, dict):
                    continue
                if str(item.get("assessment", "")).upper() != (
                    "NEEDS_QUALIFICATION"
                ):
                    continue
                claim = str(item.get("claim", "")).strip()
                wording = str(item.get("safe_wording", "")).strip()
                if claim and wording:
                    qualification_items.append({
                        "claim": claim,
                        "assessment": "NEEDS_QUALIFICATION",
                        "required_verbatim_sentence": wording,
                        "instruction": (
                            "Narration MUST include required_verbatim_"
                            "sentence exactly, character for character, "
                            "with no synonym substitutions, reordering, "
                            "or added words. If the narration contains "
                            "the unqualified claim, remove or replace "
                            "that sentence with required_verbatim_sentence. "
                            "Do not leave the unqualified claim anywhere "
                            "in the narration."
                        ),
                    })

            original_research = payload.get("research")
            if not isinstance(original_research, dict):
                original_research = {}
            _v, _c, unresolved_original = _partition_claims(
                original_research.get("key_claims") or []
            )
            revision_unresolved = [
                {
                    "claim": str(item.get("claim", "")).strip(),
                    "research_classification": "UNRESOLVED",
                    "instruction": (
                        "This claim has NO verified supporting evidence. "
                        "It must not appear as an assertion anywhere in "
                        "the narration — remove it, or reframe it as an "
                        "explicit open question ('scientists still don't "
                        "know whether...') with no implied answer. "
                        "Paraphrasing the same claim is not acceptable."
                    ),
                }
                for item in unresolved_original
                if str(item.get("claim", "")).strip()
            ]

            request_payload = dict(request_payload)
            request_payload["revision_requirements"] = {
                "validation_feedback": validation_feedback,
                "required_fields": [
                    "title",
                    "hook",
                    "narration",
                    "closing_line",
                    "word_count",
                    "pronunciation_notes",
                ],
                "mandatory_verbatim_phrases": [
                    item["required_verbatim_sentence"]
                    for item in qualification_items
                ],
                "mandatory_safe_wording": qualification_items,
                "mandatory_unresolved_claims": revision_unresolved,
                "instruction": (
                    "Return the complete corrected JSON object. "
                    "Resolve all validation findings. Each "
                    "mandatory_safe_wording entry names one UNQUALIFIED "
                    "claim and the exact approved replacement sentence: "
                    "insert that sentence verbatim and remove or replace "
                    "the unqualified claim sentence. Any "
                    "mandatory_unresolved_claims entry must NOT appear "
                    "as an assertion anywhere — remove it or reframe it "
                    "as an explicit open question. Do not paraphrase "
                    "or omit any mandatory phrase."
                ),
            }

        try:
            result = self.llm.chat_json(system_prompt, request_payload)
        except TruncatedResponseError:
            # One bounded recovery attempt with an explicitly tighter
            # instruction. Works uniformly across Ollama, Gemini, and Deploy.
            # Never reissue the identical request: the cause changes
            # (output budget + from-scratch rewrite). If this also truncates,
            # the error propagates — no retry loops.
            result = self._recover_from_truncation(
                self.llm, system_prompt, request_payload
            )
            recovered = True
        else:
            recovered = False

        from core.utils import parse_json_response

        script = parse_json_response(result)
        schema_issues = self._validate_script(script)

        if recovered:
            script["truncation_recovery"] = True

        if schema_issues:
            script["schema_issues"] = schema_issues

        narration = str(script.get("narration", "")).strip()
        actual_count = word_count(narration)

        target_words = payload.get("target_words", {})
        if not isinstance(target_words, dict):
            target_words = {}

        min_words = int(target_words.get("min", TARGET_WORDS_MIN))
        max_words = int(target_words.get("max", TARGET_WORDS_MAX))

        if min_words < 1 or max_words < min_words:
            raise ValueError("Scriptwriter received an invalid target word range")

        # Attach deterministic pre-handoff Hook & Continuity quality report (advisory; never weakens Creative QA)
        idea_obj = payload.get("idea") if isinstance(payload.get("idea"), dict) else {}
        ep_topic = str(payload.get("topic") or idea_obj.get("topic") or script.get("title") or "").strip()
        if ep_topic and narration:
            hc_report = validate_script_hook_and_continuity(ep_topic, script)
            script["hook_continuity_check"] = hc_report

        target_dur = float(payload.get("target_duration_seconds") or TARGET_DURATION_SECONDS)
        hard_limit = float(payload.get("hard_duration_limit_seconds") or HARD_DURATION_LIMIT_SECONDS)
        speech_rate = float(payload.get("speech_rate") or DEFAULT_SPEECH_RATE)
        duration_est = estimate_narration_duration_seconds(
            narration,
            speech_rate=speech_rate,
            scene_count=6,
            hard_limit_seconds=hard_limit,
        )
        segments = build_script_segments(
            narration,
            target_duration_seconds=min(target_dur, duration_est["estimated_video_seconds"] or target_dur),
            scene_count=6,
        )
        readability = evaluate_readability(
            narration,
            title=str(script.get("title") or ""),
            hook=str(script.get("hook") or ""),
        )

        idea = payload.get("idea") if isinstance(payload.get("idea"), dict) else {}
        topic_text = str(
            payload.get("topic")
            or idea.get("topic")
            or idea.get("working_title")
            or script.get("title")
            or ""
        ).strip()
        canonical_claims = build_canonical_claims(
            payload.get("research"),
            payload.get("fact_check"),
        )
        evidence_refs = [
            {
                "claim_id": c["claim_id"],
                "claim_text": c["claim_text"],
                "verification_status": c["verification_status"],
                "source_ids": c["source_ids"],
                "source_urls": c["source_urls"],
            }
            for c in canonical_claims
            if c["verification_status"] in (STATUS_VERIFIED, STATUS_PARTIALLY_VERIFIED)
        ]

        # Word count is advisory. Actual audio duration is validated downstream.
        script["word_count"] = actual_count
        script["measured_word_count"] = actual_count
        script["word_count_in_range"] = min_words <= actual_count <= max_words
        script["word_count_is_gate"] = False
        script["duration_target_seconds"] = target_dur
        script["hard_duration_limit_seconds"] = hard_limit
        script["estimated_duration_seconds"] = duration_est["estimated_video_seconds"]
        script["duration_estimate"] = duration_est
        script["central_question"] = str(
            script.get("central_question")
            or idea.get("audience_question")
            or topic_text
        ).strip()
        script["target_audience"] = str(
            script.get("target_audience") or "curious_general_audience"
        ).strip()
        script["narrative_angle"] = str(
            script.get("narrative_angle")
            or idea.get("content_angle")
            or "plain-language visual explanation of one central mechanism"
        ).strip()
        script["segments"] = segments
        script["delivery_intentions"] = [
            {
                "segment_number": seg["segment_number"],
                "role": seg["role"],
                "intention": seg["delivery_intention"],
                "tts_controls": seg["tts_controls"],
            }
            for seg in segments
        ]
        script["evidence_references"] = evidence_refs
        script["readability_report"] = readability
        return script

    def demo_response(self, payload):
        idea = payload.get("idea", {})
        research = payload.get("research", {})
        fact_check = payload.get("fact_check", {})

        if not isinstance(idea, dict):
            idea = {}
        if not isinstance(research, dict):
            research = {}
        if not isinstance(fact_check, dict):
            fact_check = {}

        raw_topic = (
            idea.get("topic")
            or idea.get("working_title")
            or idea.get("title")
            or payload.get("topic")
        )
        topic = str(raw_topic).strip() if raw_topic else "an interesting question"
        title = str(idea.get("working_title") or topic).strip()

        hook = (
            topic if topic.endswith("?")
            else f"Look closely at {topic} — something surprising is happening right beneath the surface."
        )

        claims = research.get("key_claims", [])
        research_directions = []

        if isinstance(claims, list):
            for item in claims[:3]:
                if isinstance(item, dict):
                    claim = item.get("claim")
                    if claim:
                        research_directions.append(str(claim))

        safe_wording = fact_check.get("safe_wording", [])
        forbidden = fact_check.get("claims_that_must_not_be_used", [])

        if not isinstance(safe_wording, list):
            safe_wording = []
        if not isinstance(forbidden, list):
            forbidden = []

        forbidden_text = " ".join(
            str(item).lower() for item in forbidden
        )

        approved_phrases = []
        for item in safe_wording:
            phrase = str(item).strip()
            if (
                phrase
                and phrase.lower() not in forbidden_text
                and len(phrase.split()) <= 20
            ):
                approved_phrases.append(phrase)

        review_sentence = ""
        if approved_phrases:
            review_sentence = (
                "The current fact-check review permits this wording: "
                + approved_phrases[0]
                + ". "
            )

        directions_sentence = ""
        if research_directions:
            lead = research_directions[0].strip().rstrip(".")
            directions_sentence = (
                f"One clear place to start is this research lead: {lead}. "
                "Notice what that tells us—and what it leaves open. "
                "It points to where to look, not a finished verdict yet. "
            )

        narration = (
            f"{hook} To unpack {topic}, we start by zooming in on what actually happens "
            "and what causes it. Every surprising phenomenon has a hidden mechanism behind it, "
            "and separating real causes from tempting guesses takes careful evidence. "
            + review_sentence
            + directions_sentence
            + "A research lead is a starting map, not a finished answer. "
            "Each step in the explanation has to match real observations and trustworthy sources, "
            "while staying honest about what scientists are still checking. "
            "In this demo draft, the topic is locked in, but its scientific explanation "
            "still requires independent source verification. "
            "Next comes the real work: checking authoritative studies and shaping each visual scene "
            "around one verified mechanism at a time. "
            "Good science begins with curiosity, follows real evidence, "
            "and stays honest about what we still want to learn."
        )

        count = word_count(narration)
        target_words = payload.get("target_words", {})
        if not isinstance(target_words, dict):
            target_words = {}
        min_words = int(target_words.get("min", TARGET_WORDS_MIN))
        max_words = int(target_words.get("max", TARGET_WORDS_MAX))
        target_dur = float(payload.get("target_duration_seconds") or TARGET_DURATION_SECONDS)
        duration_est = estimate_narration_duration_seconds(narration, scene_count=6)
        segments = build_script_segments(narration, target_duration_seconds=target_dur, scene_count=6)
        readability = evaluate_readability(narration, title=title, hook=hook)

        return {
            "title": title,
            "central_question": topic,
            "target_audience": "curious_general_audience",
            "narrative_angle": "plain-language curiosity walkthrough grounded in evidence",
            "hook": hook,
            "narration": narration,
            "closing_line": (
                "Good science begins with curiosity, follows real evidence, "
                "and stays honest about what we still want to learn."
            ),
            "word_count": count,
            "measured_word_count": count,
            "word_count_in_range": min_words <= count <= max_words,
            "duration_target_seconds": target_dur,
            "hard_duration_limit_seconds": HARD_DURATION_LIMIT_SECONDS,
            "estimated_duration_seconds": duration_est["estimated_video_seconds"],
            "duration_estimate": duration_est,
            "segments": segments,
            "delivery_intentions": [
                {
                    "segment_number": seg["segment_number"],
                    "role": seg["role"],
                    "intention": seg["delivery_intention"],
                    "tts_controls": seg["tts_controls"],
                }
                for seg in segments
            ],
            "evidence_references": [],
            "readability_report": readability,
            "pronunciation_notes": [],
            "source_review_required": (
                fact_check.get("source_review_required", True)
            ),
            "publication_ready": False,
            "claims_used": [],
            "demo_note": (
                "Demo narration is a topic-specific research draft. "
                "Unverified research directions are not presented as facts."
            ),
            "research_directions_received": len(research_directions),
            "safe_wording_received": len(approved_phrases),
        }



_GENERIC_OPENING_CLICHES = (
    "have you ever wondered",
    "did you know",
    "in this video",
    "today we will",
    "today we are going to",
    "welcome to",
    "let's talk about",
)

_CURIOSITY_HOOK_MARKERS = (
    "why ", "how ", "what if", "imagine", "secret", "hidden", "strange",
    "paradox", "surprising", "actually", "turns out", "really", "mystery",
    "speed up", "never", "impossible", "trick", "illusion",
)

_HC_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "your",
    "does", "what", "when", "where", "which", "about", "there", "their",
    "they", "them", "then", "than", "have", "been", "were", "will", "would",
    "could", "should", "just", "more", "most", "some", "such", "only", "very",
    "seem", "seems", "make", "makes", "made", "get", "gets", "how", "why",
})


def _hc_terms(text: str) -> set[str]:
    import re
    words = re.findall(r"[a-z]{3,}", str(text or "").lower())
    return {w for w in words if w not in _HC_STOPWORDS}


def _hc_stems(terms: set[str]) -> set[str]:
    out: set[str] = set()
    for w in terms:
        if len(w) > 5 and w.endswith("ing"):
            out.add(w[:-3])
        elif len(w) > 4 and w.endswith("es"):
            out.add(w[:-2])
        elif len(w) > 4 and w.endswith("ed"):
            out.add(w[:-2])
        elif len(w) > 4 and w.endswith("s"):
            out.add(w[:-1])
        else:
            out.add(w)
    return out


def validate_script_hook_and_continuity(topic: str, script: dict) -> dict:
    """Deterministic pre-handoff validator for Opening Hook & Subject Continuity.

    Rejects generic cliché openings and flat declarative openers lacking curiosity,
    and verifies >= 60% of scenes/beats stay anchored to the episode topic.
    Does NOT weaken or replace Creative QA V2.1.
    """
    import re
    narration = str(script.get("narration") or "").strip()
    hook_field = str(script.get("hook") or "").strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", narration) if s.strip()]
    opening = sentences[0] if sentences else hook_field
    opening_low = opening.lower()

    is_cliche = any(opening_low.startswith(c) or c in opening_low[:45] for c in _GENERIC_OPENING_CLICHES)
    has_question = "?" in opening
    has_curiosity = any(m in opening_low for m in _CURIOSITY_HOOK_MARKERS)
    topic_terms = _hc_terms(topic)
    topic_stems = _hc_stems(topic_terms)
    opening_terms = _hc_terms(opening)
    opening_stems = _hc_stems(opening_terms)
    opening_on_topic = bool((topic_terms & opening_terms) or (topic_stems & opening_stems)) if topic_terms else True

    hook_issues: list[str] = []
    if is_cliche:
        hook_issues.append("Opening uses a generic cliché filler instead of a vivid curiosity hook.")
    if not (has_question or has_curiosity):
        hook_issues.append("Opening states neither a curiosity question nor a curiosity hook.")
    if not opening_on_topic:
        hook_issues.append("Opening does not directly introduce the episode's central phenomenon.")
    hook_ok = len(hook_issues) == 0

    raw_scenes = script.get("scenes") if isinstance(script.get("scenes"), list) and script.get("scenes") else None
    if raw_scenes:
        beats = [
            str(s.get("narration") or s.get("text") or "") if isinstance(s, dict) else str(s)
            for s in raw_scenes
        ]
    else:
        words = narration.split()
        n_beats = 5 if len(words) >= 25 else max(1, len(sentences))
        chunk = max(1, (len(words) + n_beats - 1) // n_beats)
        beats = [" ".join(words[i:i + chunk]) for i in range(0, len(words), chunk)] if words else []

    anchored = 0
    for b in beats:
        bt = _hc_terms(b)
        bs = _hc_stems(bt)
        if not topic_terms or (topic_terms & bt) or (topic_stems & bs):
            anchored += 1
    ratio = round(anchored / max(1, len(beats)), 3)
    continuity_ok = ratio >= 0.6
    continuity_issues: list[str] = []
    if not continuity_ok:
        continuity_issues.append(
            f"Scenes drift away from episode subject ({anchored}/{len(beats)} beats anchored, ratio {ratio:.2f} < 0.60)."
        )

    return {
        "passed": hook_ok and continuity_ok,
        "hook_passed": hook_ok,
        "continuity_passed": continuity_ok,
        "subject_scene_ratio": ratio,
        "anchored_scenes": anchored,
        "total_scenes": len(beats),
        "issues": hook_issues + continuity_issues,
    }


def regenerate_script_for_hook_and_continuity(
    scriptwriter: Scriptwriter,
    payload: dict,
    initial_script: dict,
    *,
    max_attempts: int = 2,
) -> tuple[dict, dict, int]:
    """Bounded regeneration (max 2 attempts) when Hook or Continuity fails pre-handoff checks.

    Never weakens Creative QA thresholds; passes exact failure diagnostics back into
    Scriptwriter via validation_feedback.
    """
    idea_obj = payload.get("idea") if isinstance(payload.get("idea"), dict) else {}
    topic = str(payload.get("topic") or idea_obj.get("topic") or initial_script.get("title") or "").strip()
    current = dict(initial_script)
    report = validate_script_hook_and_continuity(topic, current)
    attempts = 0
    while not report["passed"] and attempts < max(0, int(max_attempts)):
        attempts += 1
        rev_payload = dict(payload)
        rev_payload["previous_output"] = current
        rev_payload["validation_feedback"] = list(report["issues"])
        current = scriptwriter.execute(rev_payload)
        report = validate_script_hook_and_continuity(topic, current)
    return current, report, attempts
