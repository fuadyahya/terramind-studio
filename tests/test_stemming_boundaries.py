"""Regression tests pinning the morphology matcher's boundaries.

The topic-overlap gate matches *word families*, not raw strings and not
semantics. These tests pin both directions:
* true-family pairs that MUST match (so fluent narration is not blocked),
* unrelated pairs that must NOT match (so off-topic narration stays
  blocked), especially around -ment, -tion, -sion, -ly, -ent, -ence,
  and the -ant removal.
"""

from core.handoff_validator import HandoffValidator, _token_variants

SCRIPT_SOURCE = {
    "research": {"key_claims": [{"claim": "Languages diverge through isolation and contact."}]},
    "fact_check": {"claim_assessments": [], "claims_that_must_not_be_used": []},
}


def matches(a, b):
    return bool(_token_variants(a) & _token_variants(b))


def script_status(narration, topic, title="Why Languages Differ"):
    validator = HandoffValidator()
    report = validator.validate(
        stage="script",
        topic=topic,
        source=SCRIPT_SOURCE,
        output={"title": title, "narration": narration},
    )
    return report["status"]


# -------------------------------------------------- families that must match

def test_nominalizations_bridge_to_verbs():
    for verb, noun in [
        ("migrate", "migration"),
        ("educate", "education"),
        ("create", "creation"),
        ("pollute", "pollution"),
        ("communicate", "communication"),
        ("contribute", "contribution"),
        ("operate", "operation"),
        ("celebrate", "celebration"),
        ("stimulate", "stimulation"),
        ("relate", "relation"),
    ]:
        assert matches(verb, noun), f"{verb} should match {noun}"
        assert matches(noun, verb), f"{noun} should match {verb}"


def test_ment_rule_bridges_to_verbs_via_final_e():
    assert matches("argue", "argument")
    assert matches("judge", "judgment")
    assert matches("move", "movement")
    assert matches("improve", "improvement")
    assert matches("achieve", "achievement")
    assert matches("involve", "involvement")


def test_density_and_dense_family():
    assert matches("dense", "density")


def test_ence_ent_families_both_present():
    assert matches("evidence", "evident")
    assert matches("confidence", "confident")
    assert matches("existence", "exist")
    assert matches("presence", "present")


def test_inflections_still_match():
    assert matches("volcano", "volcanoes")
    assert matches("category", "categories")
    assert matches("language", "languages")
    assert matches("run", "running")


# ----------------------------------- unrelated words that must NOT match

def test_important_does_not_match_import():
    # "-ant" used to collapse "important" onto the unrelated "import".
    assert not matches("important", "import")
    assert "import" not in _token_variants("important")


def test_sentence_does_not_match_sent():
    # < sententia vs < mittere: different roots.
    assert not matches("sentence", "sent")
    assert "sent" not in _token_variants("sentence")


def test_station_does_not_match_state():
    # "station" is under the -tion length guard; it must not drift
    # onto "state" through the bridge variants.
    assert not matches("station", "state")
    assert not matches("nation", "state")


def test_tion_does_not_invent_verb_collisions():
    assert not matches("fraction", "create")
    assert not matches("addition", "adult")
    assert not matches("addition", "add")
    assert not matches("distance", "state")
    assert not matches("revolution", "evolution")


def test_ment_does_not_match_short_or_unrelated_stems():
    assert not matches("instrument", "instruct")
    assert not matches("argument", "court")


def test_ly_does_not_match_short_or_unrelated_stems():
    assert not matches("likely", "lake")
    assert not matches("early", "earn")


def test_off_topic_script_stays_blocked_with_new_stems():
    # Stances that must remain BLOCKED: no word-family overlap with the
    # requested topic at all.
    status = script_status(
        "The Roman Empire expanded across three continents and reshaped "
        "law, engineering, and language across Europe.",
        topic="Why is the ocean salty?",
        title="Rome",
    )
    assert status == "BLOCKED"


# ----------------------------------------------- documented family gap

def test_prepare_family_is_a_documented_miss():
    assert not matches("prepare", "preparation")  # known gap, -aration bridge


# --------------------------------- stop words never swallow real content

def test_stop_words_removed_auxiliaries_and_connectives():
    validator = HandoffValidator()
    tokens = validator._topic_tokens(
        "Why did lava before eruption scientists since then record?"
    )
    # "did", "before", "since" are function words and must not be required.
    assert "did" not in tokens
    assert "before" not in tokens
    assert "since" not in tokens


def test_migration_narration_passes_for_migrate_topic():
    # Regression: a narration that talks about "migration" must satisfy
    # a topic whose content word is "migrate".
    status = script_status(
        "Migration has shaped human history for millennia. People move "
        "for work, for safety, and for family, and every wave of movement "
        "changes the cultures it touches.",
        topic="Why do people migrate?",
        title="Why People Migrate",
    )
    assert status == "PASS"
