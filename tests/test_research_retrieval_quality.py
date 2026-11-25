"""Topic-aware retrieval, semantic relevance, and evidence-gate regressions.

Reconstructs production job ``outputs/20261121T033422Z_why-is-space-silent``:
one generic search on the raw topic returned eight candidates sharing only
the words "silent"/"space" (silent reading, object-oriented philosophy,
silent music, library study space, frog acoustic ecology, refugee shelter
policy, monastic silence, personal space in transport). Zero claims were
EVIDENCE_BACKED or CONTEXTUAL, every claim was UNRESOLVED,
``source_status`` stayed ``candidate_not_checked``, and the script stage
failed closed with ``ScriptSchemaError: Insufficient verified evidence``.

Every source here is a deterministic synthetic fixture with an obviously
non-resolvable DOI (``10.9999/...``). These tests pin pipeline logic; they
are NOT live-source verification. Live OpenAlex/Crossref behaviour belongs
to tests/test_research_engine*.py plus a real run.
"""

import json

import pytest

from agents.researcher import Researcher
from agents.fact_checker import FactChecker
from agents.scriptwriter import ScriptSchemaError, _ensure_usable_evidence
from core.handoff_validator import HandoffValidator


TOPIC = "Why Is Space Silent?"

CLAIM_VACUUM = (
    "Sound cannot propagate through the near-vacuum of interplanetary space."
)
CLAIM_COMPOUND = (
    "Vacuum in space prevents sound propagation and reduces acoustic "
    "transmission."
)
CLAIM_OFF_TOPIC = (
    "Urban tolerance traits vary across bird species and cities."
)

# The eight off-topic candidates production actually retrieved.
IRRELEVANT = [
    (
        "10.9999/test-silent-reading",
        "Silent Reading Fluency and Comprehension in Primary School",
        "We measured silent reading fluency in fourth graders and compared "
        "comprehension scores with oral reading practice across two terms.",
    ),
    (
        "10.9999/test-object-oriented-philosophy",
        "Object-Oriented Philosophy and Silent Systems Design",
        "This essay reads object-oriented philosophy as a silent systems "
        "discipline, arguing that withdrawn objects resist paraphrase.",
    ),
    (
        "10.9999/test-silent-music",
        "Silent Music: Aesthetics of Quiet Sound in Contemporary Composition",
        "Composers of silent music treat quiet sound and silence itself as "
        "material, shaping listening habits without loud passages.",
    ),
    (
        "10.9999/test-library-study-space",
        "Library Study Space Usage and Student Concentration",
        "We surveyed library study space usage and found that individual "
        "carrels support longer concentration than open tables.",
    ),
    (
        "10.9999/test-frog-acoustic-ecology",
        "Acoustic Ecology of Frogs in Farmland Habitats",
        "Frog calls dominate the sound budget of farmland ponds, and the "
        "silent hours after pesticide application correlate with lower "
        "calling activity.",
    ),
    (
        "10.9999/test-refugee-shelter-policy",
        "Refugee Policy and Shelter Space Allocation in Urban Areas",
        "We compare refugee policy instruments that govern shelter space "
        "allocation, occupancy standards, and municipal coordination.",
    ),
    (
        "10.9999/test-monastic-silence",
        "Silence and Attention in Monastic Library Practice",
        "Rules of silence structure attention in monastic library practice, "
        "where reading aloud was restricted to designated hours.",
    ),
    (
        "10.9999/test-personal-space-transport",
        "Personal Space and Crowd Density in Public Transport",
        "Personal space expectations shift with crowd density in buses and "
        "trains, measured through passenger spacing surveys.",
    ),
]

# Genuinely relevant space-acoustics literature.
RELEVANT = [
    (
        "10.9999/test-space-acoustics",
        "Sound propagation in the near-vacuum of interplanetary space",
        "We examine how acoustic pressure waves propagate in a rarefied "
        "plasma. In the near-vacuum of interplanetary space the particle "
        "density is far too low for sound to travel, so pressure waves "
        "cannot reach a human ear. We also describe sonification of plasma "
        "wave observations recorded by spacecraft instruments.",
    ),
    (
        "10.9999/test-plasma-waves",
        "Plasma waves and magnetohydrodynamic coupling in the solar wind",
        "The solar wind is a magnetohydrodynamic plasma, so disturbances "
        "travel as plasma waves rather than as acoustic pressure waves that "
        "a human ear could detect in air.",
    ),
]

RELEVANT_IDS = {"doi:" + doi for doi, _title, _abstract in RELEVANT}
IRRELEVANT_IDS = {"doi:" + doi for doi, _title, _abstract in IRRELEVANT}
ALL_FIXTURE_IDS = RELEVANT_IDS | IRRELEVANT_IDS


def _source(doi, title, abstract, provider="OpenAlex"):
    return {
        "source_id": "doi:" + doi,
        "provider": provider,
        "title": title,
        "doi": doi,
        "publication_year": 2024,
        "authors": ["Fixture Author"],
        "journal": "Fixture Journal",
        "landing_page": "https://example.org/" + doi,
        "abstract": abstract,
        "abstract_status": "AVAILABLE",
        "retrieval_status": "METADATA_RETRIEVED",
        "evidence_status": "NOT_YET_CHECKED",
    }


class SpaceEngine:
    """Deterministic stand-in for OpenAlex/Crossref retrieval.

    Generic queries (the raw question or its keyword core) return exactly
    the off-topic pool production saw; only queries carrying a space
    physics domain concept return the genuinely relevant papers. That is
    how a real full-text index behaves, and it is why a single generic
    query can never answer this question.
    """

    DOMAIN_MARKERS = (
        "vacuum", "plasma", "interplanetary", "interstellar", "propagat",
        "sonification", "magnetosphere", "pressure wave", "solar wind",
        "heliosphere", "particle density", "space physics", "atmospher",
        "rarefied", "mean free path", "magnetohydrodynamic", "cosmic",
    )

    def __init__(self, include_relevant=True, fail=False, provider_errors=None):
        self.queries = []
        self.limits = []
        self.include_relevant = include_relevant
        self.fail = fail
        self.provider_errors = provider_errors or {}

    def search(self, query, limit=5):
        self.queries.append(query)
        self.limits.append(limit)

        if self.fail:
            raise RuntimeError(
                "Literature search failed for all providers: "
                "OpenAlex HTTP 503; Crossref HTTP 503"
            )

        domain_query = any(
            marker in str(query).lower() for marker in self.DOMAIN_MARKERS
        )
        rows = list(IRRELEVANT)
        if self.include_relevant and domain_query:
            rows = rows + list(RELEVANT)

        return {
            "query": query,
            "openalex": [
                _source(doi, title, abstract) for doi, title, abstract in rows
            ],
            "crossref": [],
            "source_status": "candidate_not_checked",
            "provider_errors": dict(self.provider_errors),
            "warning": (
                "Publication metadata is not proof that a source supports a "
                "scientific claim."
            ),
        }


class FakeLLM:
    """Three-role fake: claim generation, relevance, query planning."""

    def __init__(self, claims=None, planner=None, planner_error=None):
        self.claims = claims if claims is not None else [
            {"claim": CLAIM_VACUUM, "evidence_source_ids": []},
            {"claim": CLAIM_COMPOUND, "evidence_source_ids": []},
            {"claim": CLAIM_OFF_TOPIC, "evidence_source_ids": []},
        ]
        self.planner = planner if planner is not None else {}
        self.planner_error = planner_error
        self.calls = []

    def set_agent_context(self, role):
        self.role = role

    def chat_json(self, prompt, payload):
        self.calls.append((prompt, payload))

        if "search strategist" in prompt:
            if self.planner_error is not None:
                raise self.planner_error
            return json.dumps(self.planner)

        if "relevance assessor" in prompt:
            assessments = []
            for pair in payload["candidate_pairs"]:
                relevant = pair["source_id"] in RELEVANT_IDS
                assessments.append({
                    "claim_id": pair["claim_id"],
                    "source_id": pair["source_id"],
                    "relevance_level": "HIGH" if relevant else "LOW",
                    "relevance_score": 92 if relevant else 18,
                    "relevance_reason": (
                        "The abstract states the propagation mechanism the "
                        "claim describes."
                        if relevant else
                        "The abstract is about an unrelated subject."
                    ),
                    "abstract_quality": "ADEQUATE" if relevant else "POOR",
                    "evidence_scope": "DIRECT" if relevant else "NOT_CLEAR",
                    "limitations": [],
                })
            return json.dumps({"assessments": assessments})

        return json.dumps({
            "research_question": TOPIC,
            "key_claims": self.claims,
            "uncertainty_notes": [],
        })

    def prompts(self):
        return [prompt for prompt, _payload in self.calls]


class FakeVerifier:
    def __init__(self, status="IDENTITY_VERIFIED"):
        self.calls = []
        self.status = status

    def verify_source(self, source):
        self.calls.append(source["source_id"])
        return {
            "source_id": source["source_id"],
            "doi_verification": {"status": "DOI_REGISTERED"},
            "identity_verification": {"status": self.status},
            "landing_page_check": {"status": "REACHABLE", "http_status": 200},
            "limitations": [],
        }


class FakeRetriever:
    def retrieve(self, source):
        return {
            "retrieval_status": "FULL_TEXT_UNAVAILABLE",
            "download_status": "NOT_ATTEMPTED",
            "text_extraction_status": "NOT_ATTEMPTED",
            "full_text": None,
            "full_text_length": 0,
            "retrieved_url": None,
        }


def run(engine=None, llm=None, verifier=None):
    engine = engine if engine is not None else SpaceEngine()
    llm = llm if llm is not None else FakeLLM()
    verifier = verifier if verifier is not None else FakeVerifier()
    researcher = Researcher(
        llm=llm,
        demo=False,
        research_engine=engine,
        source_verifier=verifier,
        full_text_retriever=FakeRetriever(),
    )
    result = researcher.execute({"topic": TOPIC, "idea": {"topic": TOPIC}})
    return result, engine, llm


def classifications(result):
    return {
        str(item.get("claim")): str(item.get("research_classification"))
        for item in result["key_claims"]
    }


def all_source_ids(result):
    ids = {str(s.get("source_id")) for s in result["scholarly_sources"]}
    for report in result["source_verification_reports"]:
        ids.add(str(report.get("source_id")))
    for mapping in result["evidence_map"]:
        for candidate in mapping.get("candidate_sources", []):
            ids.add(str(candidate.get("source_id")))
    for claim in result["key_claims"]:
        for key in ("evidence_source_ids", "direct_evidence_source_ids",
                    "contextual_evidence_source_ids"):
            value = claim.get(key) or []
            if isinstance(value, list):
                ids.update(str(item) for item in value)
    return {item for item in ids if item and item != "None"}


# ------------------------------------------------------- production replay


def test_production_scenario_rejects_every_generic_keyword_candidate():
    """The eight production candidates share only 'silent'/'space'."""
    engine = SpaceEngine(include_relevant=False)
    result, engine, _llm = run(engine=engine)

    kept = {str(s.get("source_id")) for s in result["scholarly_sources"]}
    assert kept == set()
    assert result["relevant_source_count"] == 0

    dropped_ids = {
        str(item.get("source_id")) for item in result["dropped_candidates"]
    }
    # Deduplicated: the same eight candidates are never counted per query.
    assert dropped_ids == IRRELEVANT_IDS
    assert len(result["dropped_candidates"]) == len(IRRELEVANT)


def test_silent_music_is_rejected_despite_sound_and_silence_overlap():
    """Phenomenon vocabulary alone cannot qualify a domain-gated topic."""
    result, _engine, _llm = run(engine=SpaceEngine(include_relevant=False))

    music = next(
        item for item in result["dropped_candidates"]
        if item["source_id"] == "doi:10.9999/test-silent-music"
    )
    assert music["rejection_stage"] == "semantic"
    report = music["relevance_report"]
    assert report["relevant"] is False
    assert report["domain_concept_hits"] == []
    # It really does overlap the phenomenon vocabulary — and still fails.
    assert set(report["phenomenon_concept_hits"]) >= {"sound", "silence"}
    assert "domain" in music["reason"].lower()


def test_rejections_are_recorded_with_stage_and_reason():
    result, _engine, _llm = run(engine=SpaceEngine(include_relevant=False))

    stages = {
        item["source_id"]: item["rejection_stage"]
        for item in result["dropped_candidates"]
    }
    # Every one of the eight production candidates carries at least one
    # generic topic token or one phenomenon word, so all of them reach the
    # semantic gate — and all of them fail it for lack of a domain concept.
    assert set(stages.values()) == {"semantic"}
    assert len(stages) == len(IRRELEVANT)

    for item in result["dropped_candidates"]:
        assert item["reason"]
        assert item["title"]
        assert item["relevance_report"]["domain_concept_hits"] == []


def test_zero_signal_candidate_is_rejected_at_the_lexical_stage():
    """A candidate with no topic term and no concept is dropped earlier."""
    profile = Researcher(demo=True)._build_topic_profile(TOPIC)
    kept, dropped = Researcher._filter_candidates_semantic(
        [{
            "source_id": "doi:10.9999/test-zero-signal",
            "title": "Attention Rules in Monastic Library Practice",
            "abstract": (
                "Rules structure attention in monastic library practice, "
                "where reading aloud was restricted to designated hours."
            ),
        }],
        profile,
    )

    assert kept == []
    assert dropped[0]["rejection_stage"] == "lexical"
    assert dropped[0]["relevance_report"]["concept_hits"] == []


def test_domain_concept_match_without_topic_words_is_retained():
    """Relevant literature often never repeats the question's own words."""
    profile = Researcher(demo=True)._build_topic_profile(TOPIC)
    kept, dropped = Researcher._filter_candidates_semantic(
        [_source(*RELEVANT[1])], profile
    )

    assert dropped == []
    assert len(kept) == 1
    assert kept[0]["source_id"] == "doi:10.9999/test-plasma-waves"
    assert kept[0]["relevance_report"]["domain_concept_hits"]


def test_zero_relevant_sources_reports_explicit_state_not_success():
    result, _engine, _llm = run(engine=SpaceEngine(include_relevant=False))

    assert result["scholarly_search_status"] == "NO_RELEVANT_SOURCES"
    assert result["source_status"] == "candidate_not_checked"
    assert result["scholarly_sources"] == []
    assert result["source_verification_reports"] == []
    assert result["semantic_assessment_status"] == "NO_SEMANTIC_CANDIDATES"

    # Claims are still mapped, but to nothing: no candidate survived.
    assert result["evidence_map"]
    for mapping in result["evidence_map"]:
        assert mapping["candidate_sources"] == []
        assert mapping["mapping_status"] == "NO_CANDIDATE_ABSTRACT_MATCH"

    notes = " ".join(result["uncertainty_notes"]).lower()
    assert "no relevant sources" in notes
    assert "must not be reported as successful" in notes


def test_zero_relevant_sources_leaves_every_claim_unresolved():
    result, _engine, _llm = run(engine=SpaceEngine(include_relevant=False))

    assert result["key_claims"], "on-topic claims are kept, then unresolved"
    kinds = classifications(result)
    assert set(kinds.values()) == {"UNRESOLVED"}
    assert CLAIM_VACUUM in kinds

    for claim in result["key_claims"]:
        assert claim["evidence_source_ids"] == []
        assert claim["direct_evidence_source_ids"] == []
        assert claim["contextual_evidence_source_ids"] == []
        assert claim["primary_source_id"] is None
        assert claim["evidence_status"] == "PROVISIONAL_NOT_VERIFIED"
        assert "insufficient evidence" in str(claim["source_name"]).lower()


def test_no_source_is_fabricated_when_retrieval_yields_nothing_relevant():
    result, _engine, _llm = run(engine=SpaceEngine(include_relevant=False))

    assert all_source_ids(result) <= ALL_FIXTURE_IDS
    assert all_source_ids(result) == set()

    blob = json.dumps(result).lower()
    # No invented DOIs, titles, or quotations from the rejected pool.
    assert "10.1000" not in blob
    assert "10.1038" not in blob
    for _doi, title, _abstract in IRRELEVANT:
        assert title.lower() not in blob.replace(
            json.dumps(result["dropped_candidates"]).lower(), ""
        )


# ------------------------------------------------------- retrieval quality


def test_first_query_is_the_raw_question_and_expansion_uses_concepts():
    result, engine, _llm = run(engine=SpaceEngine())

    assert engine.queries[0] == TOPIC
    assert len(engine.queries) > 1
    assert any(
        marker in query.lower()
        for query in engine.queries
        for marker in SpaceEngine.DOMAIN_MARKERS
    )
    assert result["search_queries_used"] == engine.queries
    assert set(result["topic_profile"]["concept_terms"]) >= {
        "vacuum", "plasma", "interplanetary", "sonification"
    }
    assert result["topic_profile"]["query_core"] == "Space Silent"


def test_relevant_scientific_sources_are_retained_and_provenance_kept():
    result, engine, _llm = run(engine=SpaceEngine())

    kept = {str(s.get("source_id")) for s in result["scholarly_sources"]}
    assert kept == RELEVANT_IDS
    assert kept.isdisjoint(IRRELEVANT_IDS)
    assert result["relevant_source_count"] == len(RELEVANT)
    assert result["scholarly_search_status"] == "COMPLETED"

    finding_query = engine.queries[-1]
    for source in result["scholarly_sources"]:
        assert finding_query in source["retrieved_for_queries"]
        # Provider metadata and identity checks are preserved.
        assert source["provider"] == "OpenAlex"
        assert source["doi"]
        assert source["identity_verification_status"] == "IDENTITY_VERIFIED"
        assert source["evidence_status"] == "NOT_YET_CHECKED"


def test_evidence_backed_claim_maps_only_to_a_supporting_source():
    result, _engine, _llm = run(engine=SpaceEngine())

    kinds = classifications(result)
    assert kinds[CLAIM_VACUUM] == "EVIDENCE_BACKED"

    claim = next(
        item for item in result["key_claims"] if item["claim"] == CLAIM_VACUUM
    )
    assert claim["direct_evidence_source_ids"]
    assert set(claim["direct_evidence_source_ids"]) <= RELEVANT_IDS
    assert set(claim["evidence_source_ids"]) <= RELEVANT_IDS
    assert claim["source_name"]
    assert claim["source_url"]

    # Referential integrity: every mapped id exists in this run.
    known = {str(s["source_id"]) for s in result["scholarly_sources"]}
    assert set(claim["evidence_source_ids"]) <= known


def test_compound_claim_is_never_evidence_backed_and_is_split():
    result, _engine, _llm = run(engine=SpaceEngine())

    kinds = classifications(result)
    assert kinds[CLAIM_COMPOUND] != "EVIDENCE_BACKED"

    claim = next(
        item for item in result["key_claims"] if item["claim"] == CLAIM_COMPOUND
    )
    assert claim["compound_claim"] is True
    assert claim["split_required"] is True

    coverage = next(
        item for item in result["candidate_coverage"]
        if item["claim"] == CLAIM_COMPOUND
    )
    assert coverage["candidate_coverage_status"] != "COVERED"


def test_off_topic_generated_claim_is_still_dropped():
    result, _engine, _llm = run(engine=SpaceEngine())

    assert CLAIM_OFF_TOPIC not in classifications(result)
    assert CLAIM_OFF_TOPIC in {
        str(item.get("claim")) for item in result["dropped_claims"]
    }


def test_retrieval_expansion_is_bounded():
    engine = SpaceEngine(include_relevant=False)
    llm = FakeLLM(planner={
        "search_queries": [
            "acoustic wave propagation in rarefied gas",
            "spacecraft plasma wave sonification",
            "mean free path of sound in vacuum",
        ],
        "concept_terms": ["rarefied gas", "mean free path", "kinetic theory"],
    })
    result, engine, _llm = run(engine=engine, llm=llm)

    assert len(engine.queries) <= (
        Researcher.MAX_SEARCH_ROUNDS * Researcher.MAX_QUERIES_PER_ROUND
    )
    assert len(result["retrieval_rounds"]) <= Researcher.MAX_SEARCH_ROUNDS
    assert all(limit == Researcher.PER_QUERY_LIMIT for limit in engine.limits)

    # Planner queries were actually used, and concepts were merged in.
    assert "spacecraft plasma wave sonification" in engine.queries
    assert "rarefied gas" in result["topic_profile"]["concept_terms"]
    assert result["topic_profile"]["planner_status"] == "LLM_EXPANSION"


def test_planner_stops_expanding_as_soon_as_relevant_sources_exist():
    engine = SpaceEngine(include_relevant=True)
    llm = FakeLLM(planner={"search_queries": ["extra planner query"]})
    result, engine, _llm = run(engine=engine, llm=llm)

    assert "extra planner query" not in engine.queries
    assert "search strategist" not in " ".join(llm.prompts())
    assert result["relevant_source_count"] == len(RELEVANT)


def test_planner_vocabulary_from_rejected_candidates_is_discarded():
    engine = SpaceEngine(include_relevant=False)
    llm = FakeLLM(planner={
        "search_queries": ["silent reading comprehension"],
        "concept_terms": ["reading", "library", "carrel", "sonification"],
    })
    result, _engine, _llm = run(engine=engine, llm=llm)

    concepts = result["topic_profile"]["concept_terms"]
    assert "reading" not in concepts
    assert "library" not in concepts
    assert "carrel" not in concepts
    # A genuine domain concept proposed by the planner is kept.
    assert "sonification" in concepts

    notes = " ".join(result["topic_profile"]["planner_notes"]).lower()
    assert "discarded" in notes
    assert result["relevant_source_count"] == 0


def test_planner_nonsense_is_bounded_and_never_fabricates_sources():
    engine = SpaceEngine(include_relevant=False)
    llm = FakeLLM(planner={
        "search_queries": [
            "x" * 400,
            "one two three four five six seven eight nine ten eleven "
            "twelve thirteen fourteen fifteen",
            None,
            42,
        ],
        "concept_terms": "not-a-list",
    })
    result, engine, _llm = run(engine=engine, llm=llm)

    assert len(engine.queries) <= (
        Researcher.MAX_SEARCH_ROUNDS * Researcher.MAX_QUERIES_PER_ROUND
    )
    assert all(len(query.split()) <= 14 for query in engine.queries)
    assert result["scholarly_sources"] == []
    assert result["scholarly_search_status"] == "NO_RELEVANT_SOURCES"


def test_planner_crash_falls_back_to_deterministic_expansion():
    engine = SpaceEngine(include_relevant=False)
    llm = FakeLLM(planner_error=RuntimeError("provider unavailable"))
    result, engine, _llm = run(engine=engine, llm=llm)

    assert result["topic_profile"]["planner_status"] == "LLM_EXPANSION_FAILED"
    assert len(engine.queries) > 1
    assert "continuing with deterministic expansion" in " ".join(
        result["topic_profile"]["planner_notes"]
    ).lower()
    assert result["scholarly_sources"] == []


def test_provider_failure_is_reported_as_failed_not_as_empty_success():
    engine = SpaceEngine(fail=True)
    result, engine, _llm = run(engine=engine)

    assert result["scholarly_search_status"] == "FAILED"
    assert "Literature search failed" in result["scholarly_search_error"]
    assert result["scholarly_sources"] == []
    assert result["source_verification_reports"] == []
    assert result["evidence_map"] == []
    assert result["relevant_source_count"] == 0
    assert all_source_ids(result) == set()
    assert classifications(result) == {} or set(
        classifications(result).values()
    ) == {"UNRESOLVED"}


def test_partial_provider_failure_is_preserved_in_metadata():
    engine = SpaceEngine(provider_errors={"crossref": "HTTP 503"})
    result, _engine, _llm = run(engine=engine)

    assert result["research_provider_errors"] == {"crossref": "HTTP 503"}
    assert "partial provider failure" in " ".join(
        result["uncertainty_notes"]
    ).lower()


# ------------------------------------------------------- relevance scoring


def test_high_relevance_without_domain_concept_is_capped():
    """A HIGH rating on generic overlap can never become COVERED."""
    researcher = Researcher(llm=None, demo=False)
    profile = researcher._build_topic_profile(TOPIC)

    music = _source(*IRRELEVANT[2])
    assessments, coverage, status = researcher._assess_candidate_relevance(
        [{"claim": CLAIM_VACUUM}],
        [music],
        [{
            "claim": CLAIM_VACUUM,
            "candidate_sources": [{"source_id": music["source_id"]}],
        }],
        profile,
    )

    assert status != "COMPLETED" or assessments
    for item in coverage:
        assert item["candidate_coverage_status"] != "COVERED"


def test_concept_cap_is_recorded_when_model_overrates_generic_overlap():
    class OverratingLLM:
        def chat_json(self, prompt, payload):
            return json.dumps({"assessments": [
                {
                    "claim_id": pair["claim_id"],
                    "source_id": pair["source_id"],
                    "relevance_level": "HIGH",
                    "relevance_score": 99,
                    "relevance_reason": "Mentions silence.",
                    "abstract_quality": "ADEQUATE",
                    "evidence_scope": "DIRECT",
                    "limitations": [],
                }
                for pair in payload["candidate_pairs"]
            ]})

    researcher = Researcher(llm=OverratingLLM(), demo=False)
    profile = researcher._build_topic_profile(TOPIC)
    music = _source(*IRRELEVANT[2])

    assessments, coverage, _status = researcher._assess_candidate_relevance(
        [{"claim": "Silence shapes listening habits in quiet rooms."}],
        [music],
        [{
            "claim": "Silence shapes listening habits in quiet rooms.",
            "candidate_sources": [{"source_id": music["source_id"]}],
        }],
        profile,
    )

    assert len(assessments) == 1
    item = assessments[0]
    assert item["raw_relevance_level"] == "HIGH"
    assert item["relevance_level"] == "MEDIUM"
    assert item["capped_from_high"] is True
    # Phenomenon words matched ("sound", "silence") but no domain concept
    # did, so nothing qualifies this candidate as HIGH relevance.
    assert item["concept_hit_count"] == 0
    assert any(
        "no domain-concept match" in limitation
        for limitation in item["limitations"]
    )
    assert coverage[0]["candidate_coverage_status"] != "COVERED"


def test_domain_concept_match_keeps_high_relevance():
    class AccurateLLM:
        def chat_json(self, prompt, payload):
            return json.dumps({"assessments": [
                {
                    "claim_id": pair["claim_id"],
                    "source_id": pair["source_id"],
                    "relevance_level": "HIGH",
                    "relevance_score": 95,
                    "relevance_reason": "States the propagation mechanism.",
                    "abstract_quality": "ADEQUATE",
                    "evidence_scope": "DIRECT",
                    "limitations": [],
                }
                for pair in payload["candidate_pairs"]
            ]})

    researcher = Researcher(llm=AccurateLLM(), demo=False)
    profile = researcher._build_topic_profile(TOPIC)
    paper = _source(*RELEVANT[0])

    assessments, coverage, _status = researcher._assess_candidate_relevance(
        [{"claim": CLAIM_VACUUM}],
        [paper],
        [{
            "claim": CLAIM_VACUUM,
            "candidate_sources": [{"source_id": paper["source_id"]}],
        }],
        profile,
    )

    assert assessments[0]["relevance_level"] == "HIGH"
    assert assessments[0]["capped_from_high"] is False
    assert coverage[0]["candidate_coverage_status"] == "COVERED"
    assert coverage[0]["relevant_source_ids"] == [paper["source_id"]]


def test_unknown_domain_topic_keeps_legacy_lexical_rule():
    """Never reject a topic for lacking a vocabulary we do not have."""
    researcher = Researcher(llm=None, demo=False)
    topic = "Why do languages differ?"
    profile = researcher._build_topic_profile(topic)

    assert profile["concept_terms"] == []
    assert profile["requires_domain_concept"] is False
    assert profile["planner_status"] == "DETERMINISTIC_NO_LEXICON"

    paper = {
        "source_id": "doi:10.9999/test-language",
        "title": "Language and Management Forecasts Around the World",
        "abstract": "We study language diversity and forecast disclosure.",
    }
    report = researcher._score_candidate_relevance(paper, profile)
    assert report["relevant"] is True
    assert "legacy-lexical" in report["rule"]


# ------------------------------------------------------- compound splitting


def test_compound_claim_splits_into_independent_propositions():
    parts = Researcher._split_compound_claim(CLAIM_COMPOUND)

    assert parts == [
        "Vacuum in space prevents sound propagation",
        "Vacuum in space reduces acoustic transmission.",
    ]
    assert all(part.strip() for part in parts)
    assert parts[0] != parts[1]


def test_unsplittable_compound_claim_is_conservatively_flagged():
    claim = (
        "Urban tolerance traits correlate with noise levels and affect "
        "species survival."
    )
    assert Researcher._is_compound_claim(claim) is True
    assert Researcher._split_compound_claim(claim) is None

    annotated, records = Researcher._annotate_compound_claims([
        {"claim": claim},
        {"claim": "A vacuum is not a material medium."},
    ])

    assert annotated[0]["compound_claim"] is True
    assert annotated[0]["split_required"] is True
    assert "split_propositions" not in annotated[0]
    assert records[0]["status"] == "CONSERVATIVE_CONTEXTUAL_ONLY"
    assert records[0]["propositions"] == []

    # A simple claim is never flagged.
    assert "compound_claim" not in annotated[1]
    assert len(records) == 1


def test_split_propositions_are_reported_in_the_run_output():
    result, _engine, _llm = run(engine=SpaceEngine())

    splits = result["split_claims"]
    assert len(splits) == 1
    assert splits[0]["original"] == CLAIM_COMPOUND
    assert splits[0]["status"] == "SPLIT_SUGGESTED"
    assert len(splits[0]["propositions"]) == 2

    assert "compound claim" in " ".join(result["uncertainty_notes"]).lower()


# ------------------------------------------------------- verification state


def test_identity_verification_never_reads_as_evidence_verification():
    result, _engine, _llm = run(engine=SpaceEngine(), verifier=FakeVerifier())

    summary = result["source_verification_summary"]
    assert summary["source_count"] == len(RELEVANT)
    assert summary["identity_status_counts"] == {
        "IDENTITY_VERIFIED": len(RELEVANT)
    }
    assert summary["evidence_verification"] == "NOT_ESTABLISHED"
    assert result["source_status"] == "candidate_not_checked"

    for source in result["scholarly_sources"]:
        assert source["identity_verification_status"] == "IDENTITY_VERIFIED"
        assert source["evidence_status"] == "NOT_YET_CHECKED"


# ------------------------------------------------------- fact-check gates


def test_fact_checker_reports_accounting_when_no_claim_is_eligible():
    research = {
        "research_question": TOPIC,
        "key_claims": [
            {"claim": CLAIM_VACUUM, "research_classification": "UNRESOLVED"},
            {"claim": CLAIM_COMPOUND, "research_classification": "UNRESOLVED"},
        ],
        "unresolved_research_questions": [
            "Which plasma wave modes are audible after sonification?"
        ],
        "scholarly_sources": [],
        "source_status": "candidate_not_checked",
        "candidate_coverage": [],
        "source_verification_reports": [],
    }

    class NoEvidenceLLM:
        def __init__(self):
            self.prompts = []

        def chat_json(self, prompt, payload):
            self.prompts.append(prompt)
            if prompt == FactChecker.EVIDENCE_PROMPT:
                raise AssertionError(
                    "EVIDENCE_PROMPT must not run without eligible sources"
                )
            return json.dumps({
                "claim_assessments": [],
                "issues": [],
                "claims_that_must_not_be_used": [],
                "safe_wording": [],
            })

    llm = NoEvidenceLLM()
    fact = FactChecker(llm=llm, demo=False).execute({"research": research})

    assert fact["verdict"] != "PASS_WITH_SOURCES"
    assert fact["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert fact["source_review_required"] is True
    assert fact["insufficient_evidence"] is True

    accounting = fact["claim_accounting"]
    assert accounting["research_claim_count"] == 2
    assert accounting["eligible_factual_claim_count"] == 0
    assert accounting["unresolved_count"] == 2
    assert accounting["claims_assessed_count"] == 0
    assert accounting["claims_verified_count"] == 0
    assert accounting["claims_rejected_count"] == 0

    assert fact["claim_count"] == 2
    assert fact["claims_assessed_count"] == 0
    assert fact["claims_unresolved_count"] == 2

    # Unresolved claims are reported, never silently discarded.
    assert accounting["unresolved_claims_not_assessed"] == [
        CLAIM_VACUUM, CLAIM_COMPOUND
    ]
    joined = " ".join(fact["issues"]).lower()
    assert "zero factual claims were assessed" in joined
    assert "unresolved research claims were reported" in joined

    # Unresolved questions stay separate from factual claims.
    assert fact["unresolved_research_questions"] == [
        "Which plasma wave modes are audible after sonification?"
    ]
    assert fact["claim_assessments"] == []


def test_fact_checker_never_passes_with_zero_assessed_claims():
    research = {
        "research_question": TOPIC,
        "key_claims": [],
        "scholarly_sources": [{
            "source_id": "doi:10.9999/test-space-acoustics",
            "title": RELEVANT[0][1],
            "doi": RELEVANT[0][0],
            "abstract": RELEVANT[0][2],
            "identity_verification_status": "IDENTITY_VERIFIED",
        }],
        "source_status": "verified",
        "candidate_coverage": [],
        "source_verification_reports": [],
    }

    fact = FactChecker(llm=None, demo=False).execute({"research": research})

    assert fact["verdict"] != "PASS_WITH_SOURCES"
    assert fact["insufficient_evidence"] is True
    assert fact["claims_assessed_count"] == 0
    assert any(
        "zero assessed factual claims" in issue.lower()
        or "no usable scientific claims" in issue.lower()
        for issue in fact["issues"]
    )


def test_fact_checker_accounting_counts_verified_and_rejected_claims():
    research = {
        "research_question": TOPIC,
        "key_claims": [
            {
                "claim": CLAIM_VACUUM,
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.9999/test-space-acoustics"],
            },
            {
                "claim": "Space is silent because gravity absorbs sound.",
                "research_classification": "CONTEXTUAL",
                "evidence_source_ids": [],
            },
        ],
        "scholarly_sources": [{
            "source_id": "doi:10.9999/test-space-acoustics",
            "title": RELEVANT[0][1],
            "doi": RELEVANT[0][0],
            "abstract": RELEVANT[0][2],
            "identity_verification_status": "IDENTITY_VERIFIED",
        }],
        "source_status": "verified",
        "candidate_coverage": [{
            "claim_id": "claim_001",
            "claim": CLAIM_VACUUM,
            "candidate_coverage_status": "COVERED",
            "relevant_source_ids": ["doi:10.9999/test-space-acoustics"],
        }],
        "source_verification_reports": [{
            "source_id": "doi:10.9999/test-space-acoustics",
            "identity_verification": {"status": "IDENTITY_VERIFIED"},
        }],
    }

    class AssessingLLM:
        def chat_json(self, prompt, payload):
            if prompt == FactChecker.EVIDENCE_PROMPT:
                return json.dumps({"evidence_assessments": [{
                    "claim": CLAIM_VACUUM,
                    "source_id": "doi:10.9999/test-space-acoustics",
                    "classification": "SUPPORTS",
                    "quote": "particle density is far too low for sound",
                    "reason": "Direct statement of the mechanism.",
                }]})
            return json.dumps({
                "claim_assessments": [
                    {
                        "claim": CLAIM_VACUUM,
                        "assessment": "ACCURATE",
                        "reason": "Matches the source.",
                        "safe_wording": "",
                    },
                    {
                        "claim": (
                            "Space is silent because gravity absorbs sound."
                        ),
                        "assessment": "INACCURATE",
                        "reason": "Gravity does not absorb sound.",
                        "safe_wording": "",
                    },
                ],
                "issues": [],
                "claims_that_must_not_be_used": [],
                "safe_wording": [],
            })

    fact = FactChecker(llm=AssessingLLM(), demo=False).execute(
        {"research": research}
    )

    accounting = fact["claim_accounting"]
    assert accounting["claims_assessed_count"] == 2
    assert accounting["claims_verified_count"] == 1
    assert accounting["claims_rejected_count"] == 1
    assert accounting["insufficient_evidence"] is False
    assert fact["claims_assessed_count"] == 2
    assert fact["claims_verified_count"] == 1
    assert fact["claims_rejected_count"] == 1
    # An INACCURATE claim can never yield a PASS verdict.
    assert fact["verdict"] == "NEEDS_REVISION"


# ------------------------------------------------------- handoff validation


def test_validator_blocks_research_with_zero_relevant_sources():
    report = HandoffValidator().validate(
        "research",
        TOPIC,
        {},
        {
            "research_question": TOPIC,
            "key_claims": [{"claim": CLAIM_VACUUM}],
            "source_status": "candidate_not_checked",
            "scholarly_search_status": "NO_RELEVANT_SOURCES",
            "relevant_source_count": 0,
            "scholarly_sources": [],
        },
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "zero relevant sources" in issue.lower()
        or "no usable sources" in issue.lower()
        for issue in report["issues"]
    )
    assert report["source_verification"]["evidence_verification"] == (
        "NOT_ESTABLISHED"
    )
    assert report["source_verification"]["relevant_source_count"] == 0


def test_validator_blocks_research_when_retrieval_failed():
    report = HandoffValidator().validate(
        "research",
        TOPIC,
        {},
        {
            "research_question": TOPIC,
            "key_claims": [{"claim": CLAIM_VACUUM}],
            "source_status": "candidate_not_checked",
            "scholarly_search_status": "FAILED",
            "relevant_source_count": 0,
        },
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "SCHOLARLY_SEARCH_STATUS=FAILED" in issue.upper()
        for issue in report["issues"]
    )


def test_validator_research_warning_states_verification_explicitly():
    report = HandoffValidator().validate(
        "research",
        TOPIC,
        {},
        {
            "research_question": TOPIC,
            "key_claims": [{"claim": CLAIM_VACUUM}],
            "source_status": "candidate_not_checked",
            "scholarly_search_status": "COMPLETED",
            "relevant_source_count": 2,
        },
    )

    # Unverified sources remain a warning (not a hard block), but the
    # report must say plainly that no evidence was verified.
    assert report["status"] == "WARNING"
    verification = report["source_verification"]
    assert verification["evidence_verification"] == "NOT_ESTABLISHED"
    assert verification["source_status"] == "candidate_not_checked"
    assert verification["scholarly_search_status"] == "COMPLETED"
    assert "never establish" in verification["note"]


def test_validator_blocks_vacuous_pass_with_sources():
    report = HandoffValidator().validate(
        "fact_check",
        TOPIC,
        {"research": {"key_claims": [{"claim": CLAIM_VACUUM}]}},
        {
            "verdict": "PASS_WITH_SOURCES",
            "claim_assessments": [],
            "evidence_assessments": [],
            "issues": [],
            "safe_wording": [],
            "claims_that_must_not_be_used": [],
            "source_review_required": False,
        },
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "zero assessed factual claims" in issue.lower()
        for issue in report["issues"]
    )


def test_validator_accepts_pass_with_sources_that_assessed_claims():
    report = HandoffValidator().validate(
        "fact_check",
        TOPIC,
        {"research": {"key_claims": [{"claim": CLAIM_VACUUM}]}},
        {
            "verdict": "PASS_WITH_SOURCES",
            "claim_assessments": [{
                "claim": CLAIM_VACUUM,
                "assessment": "ACCURATE",
                "reason": "Supported.",
                "safe_wording": "",
            }],
            "evidence_assessments": [{
                "claim": CLAIM_VACUUM,
                "source_id": "doi:10.9999/test-space-acoustics",
                "classification": "SUPPORTS",
            }],
            "claim_accounting": {"claims_assessed_count": 1},
            "claims_assessed_count": 1,
            "issues": [],
            "safe_wording": [],
            "claims_that_must_not_be_used": [],
            "source_review_required": False,
        },
    )

    assert report["status"] == "PASS"


# ------------------------------------------------------- script gate


def test_scriptwriter_refuses_unsupported_narration_after_bad_retrieval():
    """End-to-end shape of the production failure: refuse, never invent."""
    result, _engine, _llm = run(engine=SpaceEngine(include_relevant=False))

    assert set(classifications(result).values()) == {"UNRESOLVED"}

    with pytest.raises(ScriptSchemaError) as excinfo:
        _ensure_usable_evidence({"research": result})

    assert "Insufficient verified evidence" in str(excinfo.value)


def test_scriptwriter_accepts_research_with_genuine_source_support():
    result, _engine, _llm = run(engine=SpaceEngine())

    assert classifications(result)[CLAIM_VACUUM] == "EVIDENCE_BACKED"
    # Must not raise: usable evidence-backed material exists.
    _ensure_usable_evidence({"research": result})


def test_job_fails_at_the_research_stage_not_at_the_scriptwriter(tmp_path):
    """Pipeline-level replay: block where the problem actually is."""
    import logging

    from core.director import StudioDirector

    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    director = StudioDirector(tmp_path, {"database": {"enabled": False}})

    researcher = Researcher(
        llm=FakeLLM(),
        demo=False,
        research_engine=SpaceEngine(include_relevant=False),
        source_verifier=FakeVerifier(),
        full_text_retriever=FakeRetriever(),
    )

    output, report = director._execute_validated_agent(
        stage="research",
        agent_obj=researcher,
        payload={"topic": TOPIC, "idea": {"topic": TOPIC}},
        topic=TOPIC,
        demo=False,
        validator=HandoffValidator(),
        logger=logging.getLogger("test_research_block"),
    )

    assert report["status"] == "BLOCKED"
    # One bounded revision attempt, still blocked: fail closed.
    assert report["revision_attempts"] == 1
    assert any(
        "zero relevant sources" in issue.lower()
        or "no usable sources" in issue.lower()
        for issue in report["issues"]
    )
    assert report["source_verification"]["evidence_verification"] == (
        "NOT_ESTABLISHED"
    )

    # Nothing usable is handed downstream.
    assert output["scholarly_sources"] == []
    assert output["relevant_source_count"] == 0
    assert set(classifications(output).values()) == {"UNRESOLVED"}
    with pytest.raises(ScriptSchemaError):
        _ensure_usable_evidence({"research": output})


def test_successful_research_to_fact_check_handoff_is_not_blocked():
    result, _engine, _llm = run(engine=SpaceEngine())

    report = HandoffValidator().validate(
        "research", TOPIC, {}, result
    )

    # Sources are candidates, not verified evidence: WARNING, never BLOCKED,
    # and never a silent PASS that reads as verified evidence.
    assert report["status"] == "WARNING"
    assert report["issues"] == []
    assert report["source_verification"]["relevant_source_count"] == len(
        RELEVANT
    )
