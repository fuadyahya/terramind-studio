"""Topic-aware research routing per content pillar (V2.1 research quality).

Before this, the retrieval lexicon only described physical-science topics: a
psychology, history or technology episode fell back to the generic lexical
rule, so any paper sharing one topic word could qualify as a source. These
tests pin the routing contract that now exists for every configured pillar:

* a pillar topic resolves a deterministic domain vocabulary (no LLM call),
* an on-domain candidate qualifies through that vocabulary,
* an off-domain candidate that merely repeats a topic word is rejected,
* ambiguous words ("glow", "trade", "migrate", "name", "colour") can support
  relevance but never make a domain concept mandatory on their own,
* a topic in a domain we have no vocabulary for still keeps the legacy
  lexical rule — an unknown domain is never rejected for lacking words we
  do not have.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.researcher import Researcher  # noqa: E402

# topic -> content pillar (as core/director.py:_infer_pillar routes it)
PILLAR_TOPICS = {
    "psychology": ["Why Do We Dream?", "Why Do We Forget Names?",
                   "Why Do We Feel Lonely?", "How Do Habits Form?"],
    "history": ["How Did the Silk Road Shape Empires?",
                "How Does the Printing Press Change History?",
                "Why Did the Roman Empire Collapse?"],
    "technology": ["Why Do Smartphones Overheat?", "Why Do Batteries Degrade?",
                   "How Does Encryption Work?"],
    "science": ["How Do Sea Turtles Navigate Oceans?",
                "Why Is the Ocean Saltier Than Rivers?",
                "What Causes Earthquakes?"],
    "phenomena": ["Why Does the Aurora Appear?", "Why Do Fireflies Glow?",
                  "How Does a Mirage Form?", "Why Do We See a Rainbow?"],
}


def _score(topic, title, abstract=""):
    researcher = Researcher(llm=None, demo=False)
    profile = researcher._build_topic_profile(topic)
    report = researcher._score_candidate_relevance(
        {"source_id": "doi:10.9999/test", "title": title, "abstract": abstract},
        profile,
    )
    return profile, report


class PillarRoutingTests(unittest.TestCase):
    def test_every_pillar_topic_resolves_domain_vocabulary(self):
        for pillar, topics in PILLAR_TOPICS.items():
            for topic in topics:
                with self.subTest(pillar=pillar, topic=topic):
                    profile = Researcher(demo=True)._build_topic_profile(topic)
                    self.assertEqual(profile["planner_status"],
                                     "DETERMINISTIC_LEXICON")
                    self.assertTrue(profile["concept_groups"], topic)
                    self.assertTrue(profile["domain_concept_terms"], topic)
                    self.assertTrue(profile["requires_domain_concept"], topic)
                    self.assertTrue(profile["concept_terms"], topic)

    def test_routing_is_deterministic_and_needs_no_llm(self):
        researcher = Researcher(llm=None, demo=False)
        for topic in ("Why Do We Dream?", "How Did the Silk Road Shape Empires?"):
            first = researcher._build_topic_profile(topic)
            second = researcher._build_topic_profile(topic)
            self.assertEqual(first, second)
            self.assertEqual(first["planner_notes"], [])
            self.assertNotEqual(first["planner_status"], "LLM_EXPANSION")

    def test_domain_groups_lead_ambiguous_groups(self):
        profile, _ = _score("Why Do Fireflies Glow?", "irrelevant")
        self.assertEqual(list(profile["concept_groups"]), ["firefly", "glow"])
        self.assertIn("bioluminescence", profile["domain_concept_terms"])
        self.assertIn("luminescen", profile["phenomenon_concept_terms"])


class OnDomainAcceptanceTests(unittest.TestCase):
    CASES = [
        ("Why Do We Dream?",
         "REM sleep, memory consolidation and amygdala activity in dreaming",
         "We review dream recall across sleep stages, including sleep spindle "
         "density and prefrontal cortex deactivation."),
        ("Why Do We Forget Names?",
         "Tip-of-the-tongue states and proper name retrieval failure",
         "Lexical retrieval of semantic memory entries is measured in a "
         "name recall experiment; interference and encoding are manipulated."),
        ("How Did the Silk Road Shape Empires?",
         "Caravan trade and Sogdian merchants along the Silk Road",
         "We examine sericulture, Central Asia trade routes and the diffusion "
         "of Buddhism through Samarkand."),
        ("Why Do Smartphones Overheat?",
         "Thermal management of mobile device battery packs",
         "Heat dissipation, thermal runaway and cooling performance of "
         "lithium-ion cells under processor load are measured."),
        ("Why Does the Aurora Appear?",
         "Solar wind coupling to the magnetosphere and ionospheric emission",
         "Charged particle precipitation during a substorm produces polar "
         "emission lines in the ionosphere."),
        ("How Do Birds Migrate South?",
         "Seasonal navigation and geomagnetic orientation in songbirds",
         "Ornithological tracking of flight routes, nesting sites and "
         "migration timing in passerine species."),
    ]

    def test_on_domain_candidate_qualifies_through_the_pillar_vocabulary(self):
        for topic, title, abstract in self.CASES:
            with self.subTest(topic=topic):
                profile, report = _score(topic, title, abstract)
                self.assertTrue(report["relevant"], report["rule"])
                self.assertTrue(report["domain_concept_hits"], report["rule"])
                self.assertTrue(profile["requires_domain_concept"])


class OffDomainRejectionTests(unittest.TestCase):
    CASES = [
        # repeats a topic word, belongs to another discipline entirely
        ("Why Do We Dream?",
         "Dream symbolism in corporate advertising campaigns",
         "Brand narratives use dream imagery to shape consumer aspiration."),
        ("Why Do We Dream?",
         "Sleeping positions and mattress comfort ratings",
         "A consumer survey of bedding comfort."),
        ("How Did the Silk Road Shape Empires?",
         "Road construction materials for cold climates",
         "Asphalt mixtures are tested for freeze-thaw durability."),
        ("Why Do Smartphones Overheat?",
         "Textile dyeing processes in fast fashion supply chains",
         "Dye uptake and wastewater treatment are compared."),
        ("Why Does the Aurora Appear?",
         "Aurora borealis photography workshops in Iceland",
         "Tourism operators describe camera settings for night tours."),
        ("Why Do We Forget Names?",
         "Naming conventions for cloud infrastructure services",
         "We survey identifier schemes in distributed systems."),
    ]

    def test_off_domain_candidate_is_rejected_despite_a_shared_topic_word(self):
        for topic, title, abstract in self.CASES:
            with self.subTest(topic=topic):
                _, report = _score(topic, title, abstract)
                self.assertFalse(report["relevant"], report["rule"])
                self.assertEqual(report["domain_concept_hits"], [], report["rule"])


class AmbiguousTriggerTests(unittest.TestCase):
    def test_ambiguous_trigger_alone_does_not_require_a_domain_concept(self):
        profile, report = _score("Why Did Trade Grow?",
                                 "Merchant networks and commerce in port cities",
                                 "Exchange networks and currency flows expand.")
        self.assertEqual(list(profile["concept_groups"]), ["trade"])
        self.assertFalse(profile["requires_domain_concept"])
        self.assertTrue(report["relevant"], report["rule"])

    def test_ambiguous_word_supports_but_does_not_gate_a_domain_topic(self):
        # "glow" is ambiguous; "firefly" supplies the domain vocabulary, and a
        # genuine bioluminescence paper still qualifies.
        profile, report = _score("Why Do Fireflies Glow?",
                                 "Luciferase kinetics in bioluminescent beetles",
                                 "Photocyte flashes are produced by "
                                 "chemiluminescence during mating signals.")
        self.assertTrue(profile["requires_domain_concept"])
        self.assertTrue(report["relevant"], report["rule"])
        self.assertTrue(report["domain_concept_hits"])

    def test_migration_routes_animal_topics_to_the_animal_vocabulary(self):
        profile, _ = _score("How Does Migration Work?",
                            "irrelevant", "")
        self.assertEqual(list(profile["concept_groups"]), ["migration"])
        self.assertFalse(profile["requires_domain_concept"])
        # with a domain trigger present, the domain vocabulary becomes required
        profile, _ = _score("How Do Sea Turtles Migrate Across Oceans?",
                            "irrelevant", "")
        self.assertIn("turtle", profile["concept_groups"])
        self.assertTrue(profile["requires_domain_concept"])


class UnknownDomainFallbackTests(unittest.TestCase):
    def test_topic_without_vocabulary_keeps_the_legacy_lexical_rule(self):
        profile, report = _score("Why do languages differ?",
                                 "Language and Management Forecasts Around "
                                 "the World",
                                 "We study language diversity and forecast "
                                 "disclosure.")
        self.assertEqual(profile["concept_terms"], [])
        self.assertEqual(profile["planner_status"], "DETERMINISTIC_NO_LEXICON")
        self.assertFalse(profile["requires_domain_concept"])
        self.assertTrue(report["relevant"])
        self.assertIn("legacy-lexical", report["rule"])

    def test_linguistics_topics_are_left_to_the_llm_expansion_path(self):
        """No "language" trigger on purpose: it would silently change the
        pinned unknown-domain contract."""
        profile = Researcher(demo=True)._build_topic_profile(
            "Why Do Languages Change Over Time?")
        self.assertEqual(profile["planner_status"], "DETERMINISTIC_NO_LEXICON")

    def test_existing_space_topic_behaviour_is_unchanged(self):
        profile, report = _score("Why Is Space Silent?",
                                 "Sound propagation in the interplanetary medium",
                                 "Pressure waves require particle density; the "
                                 "interstellar medium is a near vacuum plasma.")
        self.assertTrue(profile["requires_domain_concept"])
        self.assertTrue(report["relevant"], report["rule"])
        # the classic false positive stays rejected
        _, rejected = _score("Why Is Space Silent?",
                             "Silent reading instruction in primary schools",
                             "A study of quiet classroom practice.")
        self.assertFalse(rejected["relevant"], rejected["rule"])


class LexiconIntegrityTests(unittest.TestCase):
    def test_every_phenomenon_trigger_has_a_concept_group(self):
        missing = sorted(Researcher.PHENOMENON_TRIGGERS
                         - set(Researcher.CONCEPT_LEXICON))
        self.assertEqual(missing, [])

    def test_triggers_are_lowercase_single_words(self):
        for trigger in Researcher.CONCEPT_LEXICON:
            self.assertNotIn(" ", trigger, trigger)
            self.assertEqual(trigger, trigger.lower(), trigger)
            self.assertTrue(Researcher._stem(trigger), trigger)

    def test_every_trigger_fires_for_its_own_topic_word(self):
        """Triggers are compared after stemming on both sides, so a trigger
        must match the singular topic word and (where English allows) the
        plural — otherwise the vocabulary would never be used."""
        researcher = Researcher(demo=True)
        for trigger in Researcher.CONCEPT_LEXICON:
            forms = [trigger] if trigger.endswith("s") else [trigger,
                                                            trigger + "s"]
            for form in forms:
                profile = researcher._build_topic_profile(
                    f"Why Do {form} Matter?")
                self.assertIn(trigger, profile["concept_groups"],
                              f"trigger {trigger!r} did not fire for {form!r}")

    def test_concepts_are_non_empty_domain_vocabulary(self):
        for trigger, concepts in Researcher.CONCEPT_LEXICON.items():
            self.assertTrue(concepts, trigger)
            for concept in concepts:
                self.assertTrue(str(concept).strip(), trigger)
                self.assertEqual(concept, concept.lower(), f"{trigger}:{concept}")
                # no ambiguous filler words that would match any paper
                self.assertNotIn(concept, ("study", "research", "analysis",
                                           "effect", "impact", "system"))

    def test_no_trigger_collides_with_the_pinned_unknown_domain_topic(self):
        tokens = Researcher._topic_tokens("Why do languages differ?")
        fired = {Researcher._stem(trigger) for trigger in
                 Researcher.CONCEPT_LEXICON} & tokens
        self.assertEqual(fired, set())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
