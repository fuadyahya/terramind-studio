import hashlib
import logging
import re

from agents.base import BaseAgent
from core.evidence import build_canonical_claims, classify_research_warnings
from integrations.research_engine import ResearchEngine
from integrations.source_verifier import SourceVerifier
from integrations.full_text_retriever import FullTextRetriever
from core.utils import parse_json_response

logger = logging.getLogger(__name__)


class Researcher(BaseAgent):
    role = "Researcher"

    system_prompt = """You are an evidence-first research assistant for educational Shorts.

The user's original topic is immutable. Every research claim must directly
address that topic. Never follow an unrelated premise introduced by another
agent. Visual motifs and metaphors are not scientific causes.

IMPORTANT: The payload may contain research_sources_for_claim_generation.
These are retrieved candidate publications, not automatically verified sources.

Use the supplied titles and abstracts as the primary basis for generating
research claims. Do not generate factual claims first and then search for
papers that merely share keywords.

For every proposed claim:
- ONE claim = ONE proposition. Never join two different studies' findings
  or two independent phenomena in a single claim (no "X and Y influences Z"
  composites). If material supports two separate points, emit two claims.
- State the claim narrowly and faithfully to the supplied research material.
- The claim must address the user's research question. Discard any retrieved
  paper whose abstract is not about this question — fewer relevant claims is
  always better than loosely related claims.
- Include evidence_source_ids using only supplied source_id values.
- Include a short evidence_basis grounded in the supplied abstract.
- Distinguish direct findings from contextual background.
- Do not infer causal relationships that the source does not establish.
- Do not invent a finding, quotation, statistic, author, date, paper, DOI, or URL.
- If no candidate material adequately addresses the question, return no factual
  claims; return research directions as UNRESOLVED instead. Never force a claim
  count.

Assign a provisional research classification:
EVIDENCE_BACKED: the supplied abstract directly reports evidence relevant
to the central proposition.
CONTEXTUAL: the source is relevant background but does not directly establish
the proposition.
UNRESOLVED: no supplied source adequately addresses the proposition.

These are provisional research classifications, not final fact-check verdicts.
A title match or keyword overlap alone is never sufficient for EVIDENCE_BACKED.
If no useful abstracts are supplied, do not invent factual claims. Return
research directions as UNRESOLVED and explain the evidence gap.

Never claim that a source identity or scientific finding has been independently
verified. Source verification and final evidence evaluation are separate stages.

Return JSON:
{
  "research_question": "...",
  "key_claims": [
    {
      "claim": "...",
      "source_name": "...",
      "source_url": null,
      "evidence_source_ids": [],
      "evidence_basis": "...",
      "research_classification": "EVIDENCE_BACKED | CONTEXTUAL | UNRESOLVED",
      "verification_needed": "..."
    }
  ],
  "source_status": "candidate_not_checked",
  "uncertainty_notes": []
}
Return JSON only."""

    SEMANTIC_RELEVANCE_PROMPT = """You are a careful scholarly abstract relevance assessor.

Assess each supplied claim-source pair using ONLY the supplied abstract.
Do not decide whether the claim is true. Do not classify evidence as
supporting or contradicting the claim. Relevance is not proof.

For each pair return:
- relevance_level: HIGH, MEDIUM, or LOW
- relevance_score: integer from 0 to 100
- relevance_reason: concise explanation grounded in the abstract
- abstract_quality: ADEQUATE, LIMITED, or POOR
- evidence_scope: DIRECT, CONTEXTUAL, or NOT_CLEAR
- limitations: list of limitations visible from the abstract

Evaluate the WHOLE claim, not one phrase of it. If the abstract
addresses only part of a compound idea, assign MEDIUM or LOW — never HIGH.
Base relevance_reason strictly on THIS claim and THIS abstract; never on
any other claim or paper.

Definitions:
HIGH: the abstract directly investigates the claim's full proposition or its central mechanism.
MEDIUM: the abstract is meaningfully related but only addresses part or context.
LOW: the abstract is only loosely related or does not address the claim.
ADEQUATE: enough abstract information exists to assess the study's relevance.
LIMITED: abstract is brief, vague, or omits important methodological/context details.
POOR: abstract is too incomplete or unclear for useful assessment.

Do not infer study methods, findings, populations, or conclusions that are
not stated in the abstract. Do not fabricate IDs. Preserve claim_id and
source_id exactly as supplied.

Return JSON only:
{
  "assessments": [
    {
      "claim_id": "claim_001",
      "source_id": "doi:...",
      "relevance_level": "HIGH | MEDIUM | LOW",
      "relevance_score": 0,
      "relevance_reason": "reason",
      "abstract_quality": "ADEQUATE | LIMITED | POOR",
      "evidence_scope": "DIRECT | CONTEXTUAL | NOT_CLEAR",
      "limitations": []
    }
  ]
}
"""

    STOPWORDS = {
        "about", "after", "also", "among", "and", "are", "because",
        "been", "being", "between", "could", "does", "during", "each",
        "from", "have", "into", "its", "main", "more", "most", "other",
        "over", "should", "some", "such", "than", "that", "their",
        "there", "these", "they", "this", "those", "through", "under",
        "using", "very", "what", "when", "where", "which", "while",
        "with", "would", "your", "identify", "examine", "determine",
        "explain", "reliable", "evidence", "research", "claim",
        "factors", "mechanisms", "relevant", "related",
        "the",
    }

    DOI_PREFIXES = (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    )

    def __init__(self, llm=None, demo=False, research_engine=None,
                 source_verifier=None, full_text_retriever=None):
        super().__init__(llm, demo)
        self.research_engine = research_engine or ResearchEngine()
        self.source_verifier = source_verifier or SourceVerifier()
        self.full_text_retriever = (
            full_text_retriever or FullTextRetriever()
        )

    CLAIM_TOKEN_COVERAGE_FLOOR = 0.4

    # "X and influences Y" / "... and affects ...": one claim carrying
    # two independent propositions. One abstract can establish at most
    # one of them, so a compound claim never reaches full support from
    # a single source.
    COMPOUND_CLAIM_PATTERN = re.compile(
        r"\band\s+(?:influence|influences|affect|affects|impact|impacts|"
        r"foster|fosters|drive|drives|shape|shapes|predict|predicts|"
        r"reduce|reduces|increase|increases|correlate|correlates|"
        r"determine|determines|explain|explains|reflect|reflects|"
        r"depend|depends|contribute|contributes|stem|stems|arise|arises|"
        r"result|results|lead|leads|amplif(?:y|ies)|moderate|moderates)\b",
        re.IGNORECASE,
    )

    @classmethod
    def _is_compound_claim(cls, text):
        return bool(cls.COMPOUND_CLAIM_PATTERN.search(str(text or "")))

    @classmethod
    def _split_compound_claim(cls, text):
        """Deterministically split '<clause1> and <verb3s> <rest>' compounds
        into two independently checkable propositions.

        The shared subject is recovered from clause1 only when it is
        unambiguous (a leading noun phrase followed by a known finite verb).
        Returns None when the structure cannot be split safely — the claim
        then stays conservatively CONTEXTUAL and is flagged split_required.
        Never rewrites scientific content; only re-states the two halves.
        """
        text = str(text or "").strip()
        match = cls.COMPOUND_CLAIM_PATTERN.search(text)
        if not match:
            return None

        clause1 = text[: match.start()].strip(" ,;:")
        joined = match.group(0).strip().split()
        verb = joined[-1] if joined else ""
        rest = text[match.end():].strip()
        if not clause1 or not verb or not rest:
            return None

        words = clause1.split()
        subject_end = None
        for index, word in enumerate(words):
            if word.lower().strip(".,;:") in cls.VERB_HINTS:
                subject_end = index
                break
        if subject_end is None or subject_end == 0 or subject_end > 6:
            return None

        subject = " ".join(words[:subject_end])
        proposition2 = f"{subject} {verb} {rest}"
        proposition1 = clause1
        if not proposition1.strip() or proposition1 == proposition2:
            return None
        return [proposition1, proposition2]

    @classmethod
    def _annotate_compound_claims(cls, claims):
        """Flag compound claims and record split propositions (additive).

        The compound claim itself is preserved (conservative CONTEXTUAL
        classification still applies downstream); split_propositions are
        advisory for the revision loop and human review, never promoted
        to EVIDENCE_BACKED automatically.
        """
        records = []
        annotated = []
        for raw in claims:
            item = dict(raw) if isinstance(raw, dict) else {"claim": str(raw or "")}
            claim_text = str(item.get("claim") or "")
            if item.get("compound_claim") or cls._is_compound_claim(claim_text):
                item["compound_claim"] = True
                item["split_required"] = True
                propositions = cls._split_compound_claim(claim_text)
                if propositions:
                    item["split_propositions"] = propositions
                    records.append({
                        "original": claim_text,
                        "propositions": propositions,
                        "status": "SPLIT_SUGGESTED",
                    })
                else:
                    records.append({
                        "original": claim_text,
                        "propositions": [],
                        "status": "CONSERVATIVE_CONTEXTUAL_ONLY",
                        "reason": (
                            "Compound structure is not safely splittable "
                            "without an LLM or human; the claim can never "
                            "reach EVIDENCE_BACKED as a composite."
                        ),
                    })
            annotated.append(item)
        return annotated, records

    # Low-specificity words that frequently appear in interrogative
    # titles ("Why do ... differ around the world?"). Matching only
    # these never qualifies a claim as on-topic — a claim must share
    # at least one domain-bearing term with the question.
    WEAK_QUERY_TERMS = {
        "why", "what", "how", "when", "where", "which",
        "differ", "difference", "different", "differently",
        "world", "around", "global", "globally",
        "people", "human", "humans", "everyone",
        "overall", "common", "generally", "really", "actually",
        "everything", "anything", "something", "things",
        "look", "looks", "looking", "like", "seem", "seems",
        "appear", "appears", "make", "makes", "made",
        "pool", "pools", "shimmer", "shimmering",
    }

    # Broad environment or analogy nouns that often appear as comparisons or
    # settings inside a question about a narrower physical/scientific phenomenon
    # (e.g. "Why Do Desert Mirages Look Like Shimmering Pools of Water?").
    # When a topic ONLY triggers broad nouns (e.g. "Where does water go?" or
    # "Why do deserts exist?"), they remain full primary domain triggers.
    # When a narrower phenomenon trigger ALSO matches (e.g. "mirage", "rainbow",
    # "aurora", "lightning", "volcano"), broad setting/analogy triggers are
    # ranked secondary so hydrology/arid-literature terms do not hijack optics.
    BROAD_SETTING_TRIGGERS = frozenset({
        "water", "desert", "sky", "rain", "ocean", "river", "mountain",
        "forest", "wind", "storm", "sun", "salt", "bird", "roman",
    })

    # ------------------------------------------------------------------
    # Topic-aware retrieval (production fix, job 20261121T033422Z).
    #
    # "Why Is Space Silent?" retrieved eight off-topic candidates
    # (silent reading, library study space, frog acoustic ecology, ...)
    # because a single generic token ("silent"/"space") was enough to
    # pass the lexical filter. The lexicon below maps topic trigger
    # tokens to the scientific concepts that genuinely relevant
    # publications use. When a topic yields concepts, a candidate must
    # show conceptual — not merely lexical — relevance to survive.
    # Topics without lexicon coverage keep the old lexical rule (and
    # production runs can expand concepts via the LLM query planner);
    # we never reject for lacking a vocabulary we do not have.
    # ------------------------------------------------------------------
    # Trigger tokens whose concept vocabulary is domain-ambiguous: "sound",
    # "silence", "darkness", "light", and "night" occur in music, reading,
    # architecture, and philosophy papers as readily as in physics. When a
    # topic also triggers a DOMAIN group (for example "space"), a candidate
    # must show at least one domain-group concept hit — phenomenon hits
    # alone cannot qualify it. This is what rejects "silent music" and
    # "frog acoustic ecology" for the question "Why Is Space Silent?".
    PHENOMENON_TRIGGERS = frozenset({
        "silent", "sound", "dark", "light", "night",
        # added with the pillar lexicons: words that carry a real meaning in
        # more than one domain, so they may support relevance but must never
        # be the only reason a candidate is required to match.
        "glow", "color", "colour", "trade", "migrate", "migration", "name",
    })

    # (The concept groups for those ambiguous triggers live in
    # CONCEPT_LEXICON below; PHENOMENON_TRIGGERS only decides their rank.)

    CONCEPT_LEXICON = {
        # Domain group for space topics: deliberately excludes the
        # ambiguous phenomenon words "sound"/"acoustic" so a music or
        # reading paper cannot qualify on them.
        "space": (
            "vacuum", "pressure wave", "plasma",
            "interplanetary", "interstellar", "interplanetary medium",
            "interstellar medium", "propagat", "sonification",
            "magnetosphere", "cosmic", "particle density",
            "space physics", "solar wind", "heliosphere",
            "magnetohydrodynamic", "atmospher", "mean free path",
            "rarefied",
        ),
        "silent": (
            "sound", "acoustic", "vacuum", "silence", "noise",
            "pressure wave", "propagat", "decibel", "hearing",
            "auditory", "sonic",
        ),
        "night": (
            "starlight", "olbers", "cosmolog", "expansion of the universe",
            "interstellar dust", "redshift", "photon", "luminos",
            "darkness", "galax", "astronom",
        ),
        "dark": (
            "starlight", "luminos", "photon", "opacity", "absorption",
            "scattering", "dark energy", "dark matter", "cosmolog",
        ),
        "sky": (
            "atmosphere", "scattering", "starlight", "astronom",
            "celestial", "cloud",
        ),
        "sound": (
            "acoustic", "pressure wave", "vibration", "frequency",
            "medium", "propagat", "decibel", "cochlea", "hearing",
            "sonic",
        ),
        "earthquake": (
            "seismic", "rupture", "fault", "tectonic", "magnitude",
            "hypocenter", "lithosphere", "aftershock", "stress accumulation",
        ),
        "volcano": (
            "magma", "eruption", "tectonic", "subduction", "crater",
            "igneous", "pyroclastic", "lava",
        ),
        "water": (
            "evaporation", "condensation", "precipitation", "hydrolog",
            "water cycle", "groundwater", "watershed", "humidity",
            "runoff", "vapor", "vapour",
        ),
        "rain": (
            "precipitation", "condensation", "cloud", "atmosphere",
            "humidity", "droplet",
        ),
        "ocean": (
            "marine", "sea", "tide", "salinity", "seawater",
            "upwelling", "abyssal", "coastal",
        ),
        "turtle": (
            "reptile", "marine", "navigation", "migration",
            "geomagnetic", "magnetoreception", "nesting", "hatchling",
            "sea turtle",
        ),
        "navigate": (
            "geomagnetic", "magnetoreception", "magnetic field",
            "compass", "migration", "orientation", "celestial cue",
            "wayfinding",
        ),
        "octopus": (
            "cephalopod", "mollusk", "marine", "invertebrate",
            "circulat", "hemocyanin", "heart", "gill", "metabolism",
        ),
        "heart": (
            "cardiovascular", "circulat", "cardiac", "blood",
            "ventricle", "atrium", "hemocyanin", "arter", "pulse",
        ),
        "magnet": (
            "magnetic field", "ferromagnet", "electromagnet",
            "magnetization", "attraction", "repulsion", "geomagnet",
        ),
        "light": (
            "photon", "spectrum", "wavelength", "optic",
            "electromagnetic", "luminos", "reflection", "refraction",
        ),
        "gravity": (
            "gravitation", "mass", "orbit", "relativity", "free fall",
            "acceleration",
        ),
        "moon": (
            "lunar", "orbit", "gravitation", "phase", "regolith",
            "satellite",
        ),
        "ice": (
            "freezing", "crystal", "density", "hydrogen bond",
            "phase change", "glacier",
        ),
        "plant": (
            "photosynthesis", "chlorophyll", "chloroplast",
            "carbon fixation", "stomata", "vascular",
        ),
        "sleep": (
            "circadian", "rem sleep", "melatonin", "brain wave",
            "rest cycle",
        ),
        "brain": (
            "neuron", "synapse", "cerebral", "cognitive", "neurolog",
            "cortex",
        ),
        "dinosaur": (
            "paleontolog", "fossil", "cretaceous", "jurassic",
            "extinction", "asteroid impact", "archosaur",
        ),
        "weather": (
            "atmosphere", "pressure system", "humidity", "meteorolog",
            "convection", "air mass",
        ),
        "star": (
            "stellar", "nuclear fusion", "luminos", "constellation",
            "supernova", "galax",
        ),
        "planet": (
            "orbital", "solar system", "atmosphere", "terrestrial",
            "exoplanet", "gravitation",
        ),

        # ---------------------------------------------------------------
        # Pillar routing: psychology / mind & behaviour
        #
        # These groups exist so a psychology topic is searched with the
        # vocabulary psychology papers actually use, instead of falling back
        # to the generic legacy lexical rule (which lets any paper sharing a
        # topic word qualify). Concepts are mechanisms, structures and
        # methods — never vague words like "mind" or "feelings".
        # ---------------------------------------------------------------
        "dream": (
            "rem sleep", "dreaming", "memory consolidation", "sleep stage",
            "hypnagog", "oneiric", "sleep spindle", "amygdala",
            "prefrontal cortex", "dream recall", "narcolep",
        ),
        "memory": (
            "hippocamp", "encoding", "consolidat", "episodic memory",
            "working memory", "long-term potentiation", "recall",
            "recognition memory", "amnesia", "synaptic plasticity",
            "retrieval cue",
        ),
        "forget": (
            "retrieval failure", "tip-of-the-tongue", "interference",
            "encoding", "forgetting", "memory search", "decay",
            "proactive interference", "retroactive",
        ),
        "fear": (
            "amygdala", "conditioned fear", "extinction", "threat",
            "anxiety", "startle", "fight-or-flight", "sympathetic",
            "phobia", "aversive",
        ),
        "emotion": (
            "affect", "valence", "arousal", "amygdala", "insula",
            "emotional regulation", "facial expression", "mood", "limbic",
        ),
        "attention": (
            "selective attention", "inattentional blindness", "distractib",
            "executive control", "visual search", "attentional blink",
            "sustained attention", "working memory",
        ),
        "habit": (
            "reinforcement learning", "basal ganglia", "cue", "routine",
            "reward", "compulsion", "automaticity", "dopamine",
        ),
        "bias": (
            "cognitive bias", "heurist", "judgment", "decision-making",
            "anchoring", "confirmation bias", "prospect theory",
            "implicit association",
        ),
        "stress": (
            "cortisol", "hypothalamic", "hpa axis", "allostatic",
            "glucocorticoid", "chronic stress", "perceived stress",
            "burnout",
        ),
        "learn": (
            "acquisition", "practice", "reinforcement", "synaptic plasticity",
            "spaced repetition", "skill learning", "transfer of learning",
            "conditioning",
        ),
        "learning": (
            "acquisition", "practice", "reinforcement", "synaptic plasticity",
            "spaced repetition", "skill learning", "transfer of learning",
            "conditioning",
        ),
        "lonely": (
            "social isolation", "perceived isolation", "social support",
            "attachment", "belonging", "depression", "social pain",
        ),
        "loneliness": (
            "social isolation", "perceived isolation", "social support",
            "attachment", "belonging", "depression", "social pain",
        ),
        "motivation": (
            "incentive", "goal-directed", "self-determination", "dopamine",
            "reward prediction", "intrinsic motivation", "self-efficacy",
        ),
        "psychology": (
            "cognition", "behavioral", "experiment", "participant",
            "psychometric", "self-report", "cognitive task",
        ),

        # ---------------------------------------------------------------
        # Pillar routing: history / civilization
        # ---------------------------------------------------------------
        "empire": (
            "imperial", "dynasty", "conquest", "tributary", "bureaucracy",
            "sovereignty", "ottoman", "mongol", "colonial",
        ),
        "history": (
            "archaeolog", "manuscript", "chronicle", "antiquity", "medieval",
            "primary source", "historiograph", "artifact", "epoch",
        ),
        "historical": (
            "archaeolog", "manuscript", "chronicle", "antiquity", "medieval",
            "primary source", "historiograph", "artifact", "epoch",
        ),
        "civilization": (
            "urbanization", "irrigation", "bronze age", "iron age",
            "settlement", "agriculture", "writing system", "mesopotam",
            "monument",
        ),
        "silk": (
            "silk road", "caravan", "sericulture", "central asia",
            "trade route", "sogdian", "samarkand", "buddhism",
        ),
        "printing": (
            "movable type", "typograph", "gutenberg", "manuscript",
            "book production", "print run", "literacy", "engraving",
            "publishing",
        ),
        "roman": (
            "roman empire", "republic", "legion", "latin", "aqueduct",
            "senate", "pax romana", "byzantine",
        ),
        "concrete": (
            "pozzolana", "volcanic ash", "hydraulic concrete", "tobermorite",
            "lime mortar", "calcium silicate hydrate", "opus caementicium", "durability",
        ),
        "mortar": (
            "pozzolana", "volcanic ash", "lime", "tobermorite",
            "hydraulic binder", "durability", "aggregate",
        ),
        "pozzolana": (
            "volcanic ash", "tobermorite", "hydraulic concrete", "lime",
            "roman concrete", "seawater", "durability",
        ),
        "dynasty": (
            "imperial", "succession", "court", "emperor", "lineage",
            "reign", "mandate",
        ),
        "archaeology": (
            "excavation", "stratigraph", "artifact", "radiocarbon",
            "settlement", "pottery", "site survey",
        ),
        "colonial": (
            "colony", "imperialism", "settlement", "indigenous",
            "extraction", "empire", "occupation",
        ),

        # ---------------------------------------------------------------
        # Pillar routing: technology / engineering
        # ---------------------------------------------------------------
        "smartphone": (
            "mobile device", "battery", "thermal", "processor",
            "semiconductor", "operating system", "wireless", "screen",
            "heat dissipation",
        ),
        "overheat": (
            "thermal", "heat dissipation", "thermal runaway", "cooling",
            "temperature rise", "thermal management", "conductivity",
            "heat sink",
        ),
        "battery": (
            "lithium-ion", "electrode", "electrolyte", "cathode", "anode",
            "energy density", "charge cycle", "solid-state", "degradation",
        ),
        "encryption": (
            "cryptograph", "cipher", "public key", "hash", "cryptanalys",
            "aes", "rsa", "post-quantum", "secure channel",
        ),
        "algorithm": (
            "computational complexity", "optimization", "data structure",
            "heuristic", "graph", "sorting", "approximation",
            "machine learning",
        ),
        "internet": (
            "network protocol", "packet", "routing", "latency",
            "infrastructure", "dns", "bandwidth", "tcp",
        ),
        "computer": (
            "processor", "semiconductor", "transistor", "memory hierarchy",
            "compil", "operating system", "integrated circuit",
        ),
        "robot": (
            "actuator", "control system", "sensor fusion", "kinematics",
            "automation", "manipulator", "embodied",
        ),
        "solar": (
            "photovoltaic", "solar cell", "semiconductor", "irradiance",
            "conversion efficiency", "thin film", "perovskite",
            "solar system", "solar wind",
        ),
        "engine": (
            "combustion", "thermodynamic cycle", "torque", "emission",
            "turbine", "cylinder", "efficiency",
        ),
        "semiconductor": (
            "transistor", "band gap", "doping", "wafer", "integrated circuit",
            "charge carrier", "lithography",
        ),
        "vaccine": (
            "immunization", "antigen", "antibody", "clinical trial",
            "efficacy", "adjuvant", "herd immunity",
        ),

        # ---------------------------------------------------------------
        # Pillar routing: observed phenomena + earth/life science
        # ---------------------------------------------------------------
        "aurora": (
            "magnetosphere", "solar wind", "ionosphere", "geomagnetic",
            "charged particle", "emission line", "polar", "substorm",
        ),
        "lightning": (
            "thunderstorm", "charge separation", "electrostatic", "leader",
            "return stroke", "atmospheric electricity", "ionization",
        ),
        "mirage": (
            "refraction", "atmospheric refraction", "temperature gradient",
            "inferior mirage", "atmospheric optics", "refractive index",
            "heat haze", "optics", "superior mirage", "light ray",
        ),
        "firefly": (
            "bioluminescence", "luciferase", "luciferin", "flash",
            "mating signal", "coleoptera", "photocyte",
        ),
        "bioluminescence": (
            "luciferase", "luciferin", "photocyte", "chemiluminescence",
            "marine organism", "symbiosis",
        ),
        "rainbow": (
            "refraction", "dispersion", "droplet", "spectrum",
            "angular radius", "internal reflection",
        ),
        "tide": (
            "gravitation", "lunar", "tidal force", "coastal", "spring tide",
            "tidal range", "estuary",
        ),
        "storm": (
            "thunderstorm", "cumulonimbus", "cyclogenesis", "wind shear",
            "low pressure", "convection", "precipitation",
        ),
        "wind": (
            "atmospheric circulation", "pressure gradient", "hadley cell",
            "jet stream", "coriolis", "wind shear", "monsoon",
        ),
        "salt": (
            "salinity", "sodium chloride", "evaporation", "dissolved ion",
            "brine", "mineral", "solubility", "seawater",
        ),
        "smell": (
            "olfactory", "odorant", "receptor", "chemoreception", "aroma",
            "olfactory bulb",
        ),
        "taste": (
            "gustatory", "taste receptor", "umami", "flavour",
            "chemoreception", "taste bud",
        ),
        "pain": (
            "nociceptor", "analgesi", "neuropathic", "dorsal horn",
            "opioid", "chronic pain",
        ),
        "aging": (
            "senescence", "telomere", "oxidative stress", "longevity",
            "cellular aging", "lifespan",
        ),
        "ageing": (
            "senescence", "telomere", "oxidative stress", "longevity",
            "cellular aging", "lifespan",
        ),
        "muscle": (
            "sarcomere", "contraction", "actin", "myosin", "motor unit",
            "atp",
        ),
        "virus": (
            "viral", "pathogen", "replication", "capsid", "host cell",
            "infection", "immune response",
        ),
        "gene": (
            "dna", "chromosome", "expression", "mutation", "heredity",
            "genome", "transcription", "allele",
        ),
        "climate": (
            "greenhouse gas", "radiative forcing", "carbon cycle",
            "temperature anomaly", "ice core", "warming", "model projection",
        ),
        "sun": (
            "photosphere", "corona", "solar wind", "nuclear fusion",
            "sunspot", "irradiance", "heliosphere",
        ),
        "bird": (
            "ornitholog", "feather", "flight", "migration", "song",
            "nesting", "beak", "passerine",
        ),
        "glacier": (
            "glaciolog", "ice core", "moraine", "ablation", "permafrost",
            "sea level", "accumulation",
        ),
        "river": (
            "fluvial", "sediment", "discharge", "catchment", "erosion",
            "delta", "tributary",
        ),
        "mountain": (
            "orogeny", "tectonic", "elevation", "alpine", "erosion",
            "crustal",
        ),
        "desert": (
            "arid", "precipitation", "dune", "evaporation", "xerophyte",
            "oasis",
        ),
        "forest": (
            "canopy", "biodiversity", "photosynthesis",
            "carbon sequestration", "understory", "deforestation",
        ),
        "coral": (
            "reef", "symbiosis", "zooxanthellae", "bleaching",
            "calcification", "marine",
        ),

        # ---------------------------------------------------------------
        # Ambiguous words (see PHENOMENON_TRIGGERS): they may support
        # relevance but are ranked last and never make a domain concept
        # mandatory on their own.
        # ---------------------------------------------------------------

        "glow": (
            "bioluminescence", "fluorescence", "phosphorescence",
            "chemiluminescence", "luminescen", "light emission",
        ),
        "color": (
            "wavelength", "spectrum", "pigment", "reflectance", "cone cell",
            "chromatic", "perception",
        ),
        "colour": (
            "wavelength", "spectrum", "pigment", "reflectance", "cone cell",
            "chromatic", "perception",
        ),
        "trade": (
            "merchant", "caravan", "commerce", "exchange network",
            "currency", "port city", "maritime trade",
        ),
        "migrate": (
            "seasonal movement", "range shift", "dispersal", "navigation",
            "geomagnetic", "diaspora", "population movement", "nomadic",
        ),
        "migration": (
            "seasonal movement", "range shift", "dispersal", "navigation",
            "geomagnetic", "diaspora", "population movement", "nomadic",
        ),
        "name": (
            "proper name", "name recall", "tip-of-the-tongue",
            "lexical retrieval", "semantic memory", "nomenclature",
        ),
    }

    # Retrieval bounds: bounded query expansion/retry, never unbounded.
    MAX_SEARCH_ROUNDS = 3
    MAX_QUERIES_PER_ROUND = 3
    PER_QUERY_LIMIT = 5

    INTERROGATIVE_LEAD_RE = re.compile(
        r"^(?:why|what|how|when|where|which|who|whom|whose|is|are|was|"
        r"were|do|does|did|can|could|will|would|should)\b[\s,:-]*",
        re.IGNORECASE,
    )

    QUERY_PLANNER_PROMPT = """You are a scholarly search strategist for an evidence-first research pipeline.

A first retrieval round returned only off-topic candidates for the research
question. Propose better search material so genuinely relevant scientific
publications can be found.

Rules:
- Derive queries and concepts from established scientific knowledge about
  the question's domain. Never invent paper titles, authors, DOIs, findings,
  or quotations.
- search_queries: at most 3 short keyword phrases (max 12 words each),
  suitable for OpenAlex/Crossref full-text search. No punctuation-only noise.
- concept_terms: at most 24 single words or short phrases that genuinely
  relevant publications would use in their titles or abstracts (mechanisms,
  phenomena, methods, domain vocabulary).
- Do not repeat the rejected titles' vocabulary unless it is a real domain
  concept for THIS question.

Return JSON only:
{
  "search_queries": ["..."],
  "concept_terms": ["..."]
}"""

    # Common finite verbs used to locate the subject of a clause when a
    # compound claim is split into independently checkable propositions.
    VERB_HINTS = frozenset({
        "is", "are", "was", "were", "has", "have", "had", "does", "do",
        "warms", "heats", "cools", "makes", "make", "creates", "create",
        "drives", "drive", "causes", "cause", "leads", "lead", "allows",
        "allow", "prevents", "prevent", "keeps", "keep", "moves", "move",
        "changes", "change", "alters", "alter", "shapes", "shape",
        "produces", "produce", "generates", "generate", "reduces",
        "reduce", "increases", "increase", "affects", "affect",
        "influences", "influence", "fosters", "foster", "promotes",
        "promote", "enables", "enable", "limits", "limit", "supports",
        "support", "explains", "explain", "determines", "determine",
        "depends", "depend", "contributes", "contribute", "results",
        "result", "emerges", "emerge", "varies", "vary", "differs",
        "differ", "builds", "build", "forms", "form", "releases",
        "release", "absorbs", "absorb", "reflects", "reflect",
        "carries", "carry", "holds", "hold", "requires", "require",
    })

    @staticmethod
    def _stem(token):
        """Very light English stemming for topical gating.

        Deliberately conservative and self-consistent: the same rule is
        applied to both sides of an overlap check. Not a linguistic
        lemma — just enough to bridge plurals and possessives.
        """
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        return token

    @classmethod
    def _topic_tokens(cls, text):
        return {cls._stem(word) for word in cls._tokens(text)}

    @classmethod
    def _claim_token_coverage(cls, claim, source_text):
        """Fraction of the claim's content terms present in the source."""
        claim_tokens = cls._topic_tokens(claim)
        if not claim_tokens:
            return 0.0
        source_tokens = cls._topic_tokens(source_text)
        return round(len(claim_tokens & source_tokens) / len(claim_tokens), 4)

    @classmethod
    def _filter_claims(cls, claims, topic_tokens):
        """Drop claims with no lexical overlap with the research question.

        Lexical absence is treated as off-topic ONLY when there is zero
        overlap — we never keep an unrelated claim just because retrieval
        returned one, and we never drop an on-topic claim for weak overlap.
        Identical claims are deduplicated (first occurrence wins).
        """
        if not isinstance(claims, list):
            claims = []

        kept = []
        dropped = []
        seen = set()

        for raw in claims:
            if isinstance(raw, dict):
                item = dict(raw)
                claim = str(item.get("claim") or "").strip()
            elif isinstance(raw, str):
                claim = raw.strip()
                item = {"claim": claim}
            else:
                continue

            if not claim:
                continue

            key = " ".join(claim.lower().split())
            if key in seen:
                dropped.append({
                    "claim": claim,
                    "reason": "Duplicate claim text; kept the first occurrence.",
                })
                continue
            seen.add(key)

            claim_tokens = cls._topic_tokens(claim)
            matched = claim_tokens & topic_tokens if topic_tokens else set()
            strong = matched - cls.WEAK_QUERY_TERMS
            if topic_tokens and not strong:
                dropped.append({
                    "claim": claim,
                    "reason": (
                        "Claim shares no domain-bearing terms with the "
                        "research question (matched only generic words); "
                        "excluded as off-topic."
                        if matched else
                        "Claim shares no content terms with the research "
                        "question or user topic; excluded as off-topic."
                    ),
                })
                continue

            item["claim"] = claim
            if cls._is_compound_claim(claim):
                item["compound_claim"] = True
            kept.append(item)

        return kept, dropped

    @classmethod
    def _filter_candidates(cls, candidate_sources, topic_tokens):
        """Reject retrieved candidates with zero topical overlap.

        Retrieval returns loosely related papers (e.g. management-forecast
        studies for a language-diversity question). Candidates whose
        title+abstract share no content terms with the research question
        are excluded before claim generation and before evidence mapping.
        """
        kept = []
        dropped = []

        for source in candidate_sources:
            if not isinstance(source, dict):
                continue
            source_text = " ".join([
                str(source.get("title") or ""),
                str(source.get("abstract") or ""),
            ])
            matched = (
                cls._topic_tokens(source_text) & topic_tokens
                if topic_tokens else set()
            )
            if topic_tokens and not (matched - cls.WEAK_QUERY_TERMS):
                dropped.append({
                    "source_id": source.get("source_id"),
                    "title": str(source.get("title") or "").strip(),
                    "reason": (
                        "Candidate shares no domain-bearing terms with "
                        "the research question; excluded before claim "
                        "generation."
                        if matched else
                        "Candidate shares no content terms with the "
                        "research question; excluded before claim "
                        "generation."
                    ),
                })
                continue
            kept.append(source)

        return kept, dropped

    # ------------------------------------------------------------------
    # Topic-aware retrieval: query planning, semantic relevance scoring,
    # and bounded multi-round expansion.
    # ------------------------------------------------------------------

    @classmethod
    def _query_core(cls, query):
        """Strip interrogative/auxiliary leads: 'Why Is Space Silent?' -> 'Space Silent'."""
        core = str(query or "").strip().rstrip("?!.")
        previous = None
        while previous != core:
            previous = core
            core = cls.INTERROGATIVE_LEAD_RE.sub("", core).strip()
        return core or str(query or "").strip()

    @classmethod
    def _concept_groups_for(cls, topic_tokens):
        """Triggered concept groups, keyed by the topic token that fired them.

        Ordered specific-domain-first, then broad-setting triggers, then
        ambiguous phenomenon triggers so query planning leads with the
        topic's actual scientific mechanism rather than a metaphor or setting
        noun (e.g. 'mirage' leads over 'water'/'desert' in 'Why Do Desert
        Mirages Look Like Shimmering Pools of Water?').
        """
        specific_domain = {}
        broad_domain = {}
        phenomenon = {}
        for trigger, concepts in cls.CONCEPT_LEXICON.items():
            if cls._stem(trigger) not in topic_tokens:
                continue
            if trigger in cls.PHENOMENON_TRIGGERS:
                phenomenon[trigger] = tuple(concepts)
            elif trigger in cls.BROAD_SETTING_TRIGGERS:
                broad_domain[trigger] = tuple(concepts)
            else:
                specific_domain[trigger] = tuple(concepts)
        groups = {}
        groups.update(specific_domain)
        groups.update(broad_domain)
        groups.update(phenomenon)
        return groups

    @classmethod
    def _concept_terms_for(cls, topic_tokens):
        """Deterministic domain concepts triggered by the topic's tokens."""
        terms = []
        for concepts in cls._concept_groups_for(topic_tokens).values():
            for concept in concepts:
                if concept not in terms:
                    terms.append(concept)
        return terms

    def _build_topic_profile(self, query):
        """Topic tokens + deterministic concept vocabulary.

        The LLM query planner is deliberately NOT called here: it runs
        only as a bounded later-round expansion when the deterministic
        retrieval batch proves irrelevant (keeps the first claim-generation
        LLM call the first call overall, and saves tokens when round 1
        already succeeds).
        """
        topic_tokens = self._topic_tokens(query) if query else set()
        groups = self._concept_groups_for(topic_tokens)
        concepts = self._concept_terms_for(topic_tokens)

        has_specific_domain = any(
            trigger not in self.PHENOMENON_TRIGGERS
            and trigger not in self.BROAD_SETTING_TRIGGERS
            for trigger in groups
        )

        domain_terms = []
        phenomenon_terms = []
        primary_triggers = []
        for trigger, trigger_concepts in groups.items():
            if trigger in self.PHENOMENON_TRIGGERS:
                bucket = phenomenon_terms
            elif has_specific_domain and trigger in self.BROAD_SETTING_TRIGGERS:
                # Broad setting/analogy nouns (e.g. 'water'/'desert' in a
                # mirage question) remain secondary context rather than
                # letting unrelated hydrology/arid humanities papers pass as
                # domain-relevant!
                bucket = phenomenon_terms
            else:
                bucket = domain_terms
                primary_triggers.append(trigger)
            for concept in trigger_concepts:
                if concept not in bucket:
                    bucket.append(concept)

        return {
            "query": str(query or ""),
            "query_core": self._query_core(query),
            "topic_tokens": topic_tokens,
            "primary_triggers": primary_triggers,
            "concept_terms": list(concepts),
            "concept_groups": {
                trigger: list(trigger_concepts)
                for trigger, trigger_concepts in groups.items()
            },
            "domain_concept_terms": domain_terms,
            "phenomenon_concept_terms": phenomenon_terms,
            # When the topic has a real domain vocabulary, phenomenon-only
            # matches (music, reading, architecture, literary criticism)
            # must not qualify.
            "requires_domain_concept": bool(domain_terms),
            "planner_status": (
                "DETERMINISTIC_LEXICON" if concepts
                else "DETERMINISTIC_NO_LEXICON"
            ),
            "planner_notes": [],
        }

    def _deterministic_queries(self, query, profile):
        """Ordered, deduplicated query plan (no network, no fabrication)."""
        core = profile.get("query_core") or self._query_core(query)
        queries = [str(query).strip()]
        domain_concepts = list(profile.get("domain_concept_terms") or [])
        concepts = domain_concepts or list(profile.get("concept_terms") or [])
        primary_triggers = list(profile.get("primary_triggers") or [])

        # Crisp scholarly mechanism query early in Round 1 so conversational
        # titles ("Why Do Desert Mirages Look Like Shimmering Pools of Water?")
        # immediately surface physics/domain literature instead of humanities
        # papers sharing metaphorical words.
        if primary_triggers and domain_concepts:
            lead = " ".join(primary_triggers[:2])
            queries.append(f"{lead} {domain_concepts[0]} {domain_concepts[1] if len(domain_concepts) > 1 else ''}".strip())
        if len(domain_concepts) >= 2:
            queries.append(f"{domain_concepts[0]} {domain_concepts[1]}".strip())

        if core and core.casefold() != str(query).strip().casefold():
            queries.append(core)
        for concept in concepts[:6]:
            queries.append(f"{core} {concept}".strip())
        for index in range(0, min(len(concepts) - 1, 6), 2):
            queries.append(f"{concepts[index]} {concepts[index + 1]}")
        ordered = []
        seen = set()
        for item in queries:
            item = " ".join(str(item).split())
            if item and item.casefold() not in seen:
                seen.add(item.casefold())
                ordered.append(item)
        return ordered

    def _plan_llm_expansion(self, profile, rejected_titles, rejected_texts=()):
        """Bounded LLM replanning; defensively parsed, never trusted blindly.

        Two hard guards keep this from laundering contamination back in:
        proposed queries are length-capped and de-duplicated, and a proposed
        concept term is discarded when its vocabulary comes from the
        rejected candidates themselves (a term that only appears in
        off-topic papers is not a domain concept for this question).
        """
        if self.llm is None:
            return []
        try:
            if hasattr(self.llm, "set_agent_context"):
                self.llm.set_agent_context(self.role)
            raw = self.llm.chat_json(self.QUERY_PLANNER_PROMPT, {
                "research_question": profile.get("query"),
                "known_concept_terms": list(profile.get("concept_terms") or []),
                "rejected_candidate_titles": [
                    str(title) for title in rejected_titles[:10] if title
                ],
            })
            parsed = parse_json_response(raw)
            if not isinstance(parsed, dict):
                parsed = {}
            raw_queries = parsed.get("search_queries")
            queries = []
            if isinstance(raw_queries, list):
                for item in raw_queries:
                    text = " ".join(str(item or "").split())
                    if text and len(text.split()) <= 14:
                        queries.append(text)
            queries = queries[: self.MAX_QUERIES_PER_ROUND]

            # Vocabulary that only exists in the rejected (off-topic)
            # candidates cannot become a qualifying domain concept.
            rejected_tokens = set()
            for chunk in list(rejected_texts)[:20]:
                rejected_tokens |= self._topic_tokens(chunk)

            raw_concepts = parsed.get("concept_terms")
            new_concepts = []
            discarded_concepts = []
            if isinstance(raw_concepts, list):
                existing = set(profile.get("concept_terms") or [])
                for item in raw_concepts:
                    term = " ".join(str(item or "").lower().split())
                    if not term or term in existing or len(new_concepts) >= 24:
                        continue
                    term_tokens = self._topic_tokens(term)
                    if term_tokens and term_tokens <= rejected_tokens:
                        discarded_concepts.append(term)
                        continue
                    new_concepts.append(term)
                    existing.add(term)

            if new_concepts:
                profile.setdefault("concept_terms", []).extend(new_concepts)
                # Route planner vocabulary into the bucket that can actually
                # qualify a candidate for this topic, otherwise expansion
                # would be inert for domain-gated topics.
                bucket = (
                    "domain_concept_terms"
                    if profile.get("requires_domain_concept")
                    else "phenomenon_concept_terms"
                )
                profile.setdefault(bucket, []).extend(new_concepts)

            profile["planner_status"] = (
                "LLM_EXPANSION" if (queries or new_concepts)
                else "LLM_EXPANSION_UNUSABLE"
            )
            profile.setdefault("planner_notes", []).append(
                f"LLM planner returned {len(queries)} quer(y/ies) and "
                f"{len(new_concepts)} new concept term(s)"
                + (
                    f"; discarded {len(discarded_concepts)} proposed term(s) "
                    "as off-topic vocabulary: "
                    + ", ".join(discarded_concepts[:6])
                    if discarded_concepts else ""
                )
                + "."
            )
            return queries
        except Exception as exc:
            profile["planner_status"] = "LLM_EXPANSION_FAILED"
            profile.setdefault("planner_notes", []).append(
                f"LLM query planner failed ({str(exc)[:200]}); "
                "continuing with deterministic expansion only."
            )
            return []

    @classmethod
    def _concept_hit_list(cls, text, concept_terms, tokens=None):
        """Distinct concept terms present in *text* (phrases: substring;
        single words: stemmed word-start match)."""
        normalized = " ".join(str(text or "").lower().split())
        token_set = cls._topic_tokens(text) if tokens is None else tokens
        hits = []
        for term in concept_terms:
            concept = " ".join(str(term or "").lower().split())
            if not concept:
                continue
            if " " in concept:
                if concept in normalized:
                    hits.append(concept)
                continue
            stem = cls._stem(concept)
            if len(stem) < 4:
                if stem in token_set:
                    hits.append(concept)
                continue
            if any(token.startswith(stem) for token in token_set):
                hits.append(concept)
        return sorted(set(hits))

    @classmethod
    def _score_candidate_relevance(cls, source, profile):
        """Semantic relevance of a candidate BEFORE evidence assessment.

        Three regimes:

        1. No concept vocabulary for this topic (lexicon miss and no LLM
           expansion): fall back to the legacy lexical rule, so an unknown
           domain is never rejected for lacking words we do not have.
        2. The topic triggers a DOMAIN group (for example "space",
           "earthquake", "ocean"): the candidate must show at least one
           domain concept hit, or at least three distinct domain-bearing
           topic terms. Phenomenon-only matches ("sound", "silence",
           "darkness") never qualify on their own — that is what rejects
           silent-reading, silent-music, library-study-space, and frog
           acoustic-ecology papers for "Why Is Space Silent?".
        3. Only ambiguous PHENOMENON groups triggered: require two distinct
           concept hits, or one concept hit plus topic coherence, or two
           distinct domain-bearing topic terms.
        """
        text = " ".join([
            str(source.get("title") or ""),
            str(source.get("abstract") or ""),
        ])
        tokens = cls._topic_tokens(text)
        topic_tokens = profile.get("topic_tokens") or set()
        strong = sorted((tokens & topic_tokens) - cls.WEAK_QUERY_TERMS)
        concept_terms = list(profile.get("concept_terms") or [])
        domain_terms = list(profile.get("domain_concept_terms") or [])
        phenomenon_terms = list(
            profile.get("phenomenon_concept_terms") or []
        )
        domain_hits = cls._concept_hit_list(text, domain_terms, tokens=tokens)
        phenomenon_hits = cls._concept_hit_list(
            text, phenomenon_terms, tokens=tokens
        )
        concepts = sorted(set(domain_hits) | set(phenomenon_hits))
        count_s = len(strong)

        if not concept_terms:
            relevant = bool(strong)
            rule = "legacy-lexical (no concept vocabulary for this topic)"
        elif profile.get("requires_domain_concept"):
            relevant = bool(domain_hits) or count_s >= 3
            rule = (
                f"domain_concept_hits={len(domain_hits)} "
                f"{domain_hits}, phenomenon_concept_hits="
                f"{len(phenomenon_hits)} {phenomenon_hits}, "
                f"strong_topic_hits={count_s} {strong} (need >=1 domain "
                "concept hit for this topic's domain, or >=3 distinct "
                "domain-bearing topic terms)"
            )
        else:
            count_c = len(concepts)
            relevant = (
                count_c >= 2
                or (count_c >= 1 and count_c + count_s >= 3)
                or count_s >= 2
            )
            rule = (
                f"concept_hits={count_c}, strong_topic_hits={count_s} "
                "(need concept_hits>=2, or concept_hits>=1 with total>=3, "
                "or strong_topic_hits>=2)"
            )
        return {
            "relevant": bool(relevant),
            "concept_hits": concepts,
            "domain_concept_hits": domain_hits,
            "phenomenon_concept_hits": phenomenon_hits,
            "strong_topic_hits": strong,
            "rule": rule,
        }

    @classmethod
    def _filter_candidates_semantic(cls, candidate_sources, profile):
        """Two-stage gate: zero-signal rejection, then semantic relevance.

        A candidate is rejected at the lexical stage only when it carries
        no signal at all — neither a domain-bearing topic term nor any
        concept from the topic's vocabulary. A paper that never repeats the
        topic's own words ("Plasma waves in the solar wind" for "Why Is
        Space Silent?") must still be allowed through when it matches the
        domain concepts; rejecting it would discard exactly the relevant
        literature this pipeline exists to find.
        """
        kept = []
        dropped = []
        topic_tokens = profile.get("topic_tokens") or set()

        for source in candidate_sources:
            if not isinstance(source, dict):
                continue
            text = " ".join([
                str(source.get("title") or ""),
                str(source.get("abstract") or ""),
            ])
            report = cls._score_candidate_relevance(source, profile)
            matched = (
                cls._topic_tokens(text) & topic_tokens
                if topic_tokens else set()
            )
            strong = matched - cls.WEAK_QUERY_TERMS

            if not strong and not report["concept_hits"]:
                dropped.append({
                    "source_id": source.get("source_id"),
                    "title": str(source.get("title") or "").strip(),
                    "reason": (
                        "Candidate shares no domain-bearing terms and no "
                        "concept vocabulary with the research question; "
                        "excluded before claim generation."
                        if matched else
                        "Candidate shares no content terms with the "
                        "research question; excluded before claim "
                        "generation."
                    ),
                    "rejection_stage": "lexical",
                    "relevance_report": report,
                    "title_and_abstract_excerpt": text[:300],
                })
                continue

            if not report["relevant"]:
                dropped.append({
                    "source_id": source.get("source_id"),
                    "title": str(source.get("title") or "").strip(),
                    "reason": (
                        "Semantically off-topic despite lexical overlap: no "
                        "conceptual match for this topic's scientific domain "
                        f"({report['rule']}); excluded before claim "
                        "generation."
                    ),
                    "rejection_stage": "semantic",
                    "relevance_report": report,
                    "title_and_abstract_excerpt": text[:300],
                })
                continue

            annotated = dict(source)
            annotated["relevance_report"] = report
            kept.append(annotated)

        return kept, dropped

    def _retrieve_relevant(self, query, profile):
        """Bounded multi-query, multi-round retrieval with semantic filtering.

        Round 1 uses the deterministic query plan. Later rounds add LLM
        planner queries (when an LLM is configured) and the remaining
        plan. Every search result keeps provider metadata and provenance
        (retrieved_for_queries). Nothing is fabricated: when no candidate
        survives the relevance filter the honest status is
        NO_RELEVANT_SOURCES; when no search succeeded at all it is FAILED.
        """
        plan = self._deterministic_queries(query, profile)
        relevant: list = []
        dropped: list = []
        seen_ids: set = set()
        provenance: dict = {}
        rounds: list = []
        queries_used: list = []
        search_errors: list = []
        provider_errors: dict = {}
        successful_searches = 0
        plan_index = 0
        provider_down = False
        status, error = "NO_RELEVANT_SOURCES", None

        for round_no in range(1, self.MAX_SEARCH_ROUNDS + 1):
            used_lower = {item.casefold() for item in queries_used}
            batch: list = []

            if round_no >= 2 and not relevant:
                rejected_titles = [
                    str(item.get("title") or "")
                    for item in dropped if item.get("title")
                ]
                rejected_texts = [
                    " ".join([
                        str(item.get("title") or ""),
                        str(item.get("title_and_abstract_excerpt") or ""),
                    ])
                    for item in dropped
                ]
                for planned in self._plan_llm_expansion(
                    profile, rejected_titles, rejected_texts
                ):
                    if planned.casefold() not in used_lower:
                        batch.append(planned)
                        used_lower.add(planned.casefold())

            while (
                plan_index < len(plan)
                and len(batch) < self.MAX_QUERIES_PER_ROUND
            ):
                candidate_query = plan[plan_index]
                plan_index += 1
                if candidate_query.casefold() not in used_lower:
                    batch.append(candidate_query)
                    used_lower.add(candidate_query.casefold())

            if not batch:
                break

            round_report = {
                "round": round_no,
                "queries": list(batch[: self.MAX_QUERIES_PER_ROUND]),
                "retrieved": 0,
                "relevant_added": 0,
                "rejected": 0,
                "provider_errors": {},
            }

            for current_query in batch[: self.MAX_QUERIES_PER_ROUND]:
                queries_used.append(current_query)
                try:
                    search_result = self.research_engine.search(
                        current_query, limit=self.PER_QUERY_LIMIT,
                    )
                except Exception as exc:
                    search_errors.append({
                        "query": current_query,
                        "error": str(exc),
                    })
                    if successful_searches == 0:
                        # Both providers are down for this query and the
                        # engine already exhausted its own retries/backoff.
                        # Fail fast instead of hammering a dead provider
                        # with the rest of the plan.
                        provider_down = True
                        break
                    continue

                successful_searches += 1
                if isinstance(search_result, dict):
                    candidate_errors = search_result.get("provider_errors")
                    if isinstance(candidate_errors, dict):
                        for provider, message in candidate_errors.items():
                            provider_errors.setdefault(provider, str(message))
                            round_report["provider_errors"].setdefault(
                                provider, str(message))

                fresh = []
                for source in self._prepare_sources(search_result):
                    source_id = str(source.get("source_id") or "")
                    if not source_id:
                        continue
                    # Provenance is cumulative: record every query that
                    # surfaced this source, even when it was already seen.
                    seen_for = provenance.setdefault(source_id, [])
                    if current_query not in seen_for:
                        seen_for.append(current_query)
                    if source_id in seen_ids:
                        continue
                    seen_ids.add(source_id)
                    fresh.append(source)
                round_report["retrieved"] += len(fresh)

                kept, rejected = self._filter_candidates_semantic(
                    fresh, profile)
                relevant.extend(kept)
                dropped.extend(rejected)
                round_report["relevant_added"] += len(kept)
                round_report["rejected"] += len(rejected)

                if relevant:
                    break  # bounded: stop as soon as evidence exists

            rounds.append(round_report)
            if relevant or provider_down:
                break

        # Traceable provenance: which query actually surfaced each source.
        for source in relevant:
            source["retrieved_for_queries"] = list(
                provenance.get(str(source.get("source_id") or ""), [])
            )

        if relevant:
            status = "COMPLETED"
        elif provider_down or (successful_searches == 0 and search_errors):
            status = "FAILED"
            error = (
                "Initial evidence-first literature search failed: "
                + "; ".join(
                    f"{item['query']}: {item['error']}"
                    for item in search_errors[:3]
                )
            )

        return relevant, dropped, {
            "status": status,
            "error": error,
            "rounds": rounds,
            "queries_used": queries_used,
            "provider_errors": provider_errors,
            "search_errors": search_errors,
            "planner_status": profile.get("planner_status"),
            "planner_notes": list(profile.get("planner_notes") or []),
            "concept_terms": list(profile.get("concept_terms") or []),
        }

    @staticmethod
    def _repair_source_references(claims, sources):
        """Guarantee referential integrity of claim -> source pointers.

        - evidence_source_ids are filtered to IDs present in scholarly_sources.
        - primary_source_id is the first classified (direct, then contextual)
          valid source; source_name/source_url are rewritten to that source.
        - Claims without any classified source get an explicit empty
          attribution — never a model-invented DOI or title.
        """
        source_by_id = {
            str(source.get("source_id")): source
            for source in sources
            if isinstance(source, dict) and source.get("source_id")
        }

        repaired = []
        for raw in claims:
            if not isinstance(raw, dict):
                continue
            item = dict(raw)

            ids = item.get("evidence_source_ids")
            if not isinstance(ids, list):
                ids = []
            item["evidence_source_ids"] = [
                str(value) for value in ids if str(value) in source_by_id
            ]

            primary = None
            for key in ("direct_evidence_source_ids", "contextual_evidence_source_ids"):
                values = item.get(key)
                if isinstance(values, list):
                    for value in values:
                        if str(value) in source_by_id:
                            primary = str(value)
                            break
                if primary:
                    break
            if primary is None and item["evidence_source_ids"]:
                primary = item["evidence_source_ids"][0]

            item["primary_source_id"] = primary

            if primary:
                source = source_by_id[primary]
                item["source_name"] = str(source.get("title") or "").strip()
                doi = str(source.get("doi") or "").strip()
                item["source_url"] = (
                    source.get("source_url")
                    or ("https://doi.org/" + doi if doi else None)
                )
            else:
                item["source_name"] = "No verified source — insufficient evidence"
                item["source_url"] = None

            repaired.append(item)

        return repaired

    @classmethod
    def _normalize_doi(cls, value):
        doi = str(value or "").strip().lower()

        for prefix in cls.DOI_PREFIXES:
            if doi.startswith(prefix):
                doi = doi[len(prefix):]
                break

        return doi.rstrip("/")

    @classmethod
    def _source_id(cls, source):
        doi = cls._normalize_doi(source.get("doi"))

        if doi:
            return "doi:" + doi

        identity = "|".join([
            str(source.get("provider") or ""),
            str(source.get("title") or ""),
            str(source.get("landing_page") or ""),
        ])

        digest = hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()[:16]

        return "paper:" + digest

    @classmethod
    def _tokens(cls, value):
        words = re.findall(r"[a-z0-9]+", str(value or "").lower())

        return {
            word for word in words
            if len(word) > 2 and word not in cls.STOPWORDS
        }

    @classmethod
    def _build_evidence_map(cls, claims, sources, top_k=3):
        """Build lexical candidate links, not scientific evidence verdicts."""
        mappings = []

        if not isinstance(claims, list):
            claims = []

        for item in claims:
            if isinstance(item, str):
                claim = item.strip()
            elif isinstance(item, dict):
                claim = str(item.get("claim") or "").strip()
            else:
                continue

            if not claim:
                continue

            claim_tokens = cls._tokens(claim)
            candidates = []

            for source in sources:
                if not isinstance(source, dict):
                    continue

                abstract = str(source.get("abstract") or "").strip()

                # Do not map sources that have no abstract.
                if not abstract:
                    continue

                source_text = " ".join([
                    str(source.get("title") or ""),
                    abstract,
                ])
                source_tokens = cls._tokens(source_text)

                if not claim_tokens or not source_tokens:
                    continue

                matched = claim_tokens.intersection(source_tokens)

                if not matched:
                    continue

                score = len(matched) / len(claim_tokens)

                candidates.append({
                    "source_id": source.get("source_id", ""),
                    "overlap_score": round(score, 4),
                    "matched_terms": sorted(matched),
                    "mapping_status": "CANDIDATE_RELEVANCE_ONLY",
                })

            candidates.sort(
                key=lambda item: (
                    -item["overlap_score"],
                    item["source_id"],
                )
            )

            candidates = candidates[:max(1, int(top_k))]

            mappings.append({
                "claim": claim,
                "candidate_sources": candidates,
                "mapping_status": (
                    "CANDIDATES_FOUND"
                    if candidates
                    else "NO_CANDIDATE_ABSTRACT_MATCH"
                ),
            })

        return mappings

    @classmethod
    def _prepare_sources(cls, search_result):
        combined = []
        seen_dois = set()
        seen_ids = set()

        if not isinstance(search_result, dict):
            return combined

        for provider in ("openalex", "crossref"):
            provider_sources = search_result.get(provider, [])

            if not isinstance(provider_sources, list):
                continue

            for raw_source in provider_sources:
                if not isinstance(raw_source, dict):
                    continue

                source = dict(raw_source)
                doi = cls._normalize_doi(source.get("doi"))

                if doi and doi in seen_dois:
                    continue

                if doi:
                    seen_dois.add(doi)

                source["source_id"] = cls._source_id(source)

                if source["source_id"] in seen_ids:
                    continue

                seen_ids.add(source["source_id"])

                source["source_url"] = (
                    source.get("landing_page")
                    or ("https://doi.org/" + doi if doi else None)
                )

                source["abstract"] = str(
                    source.get("abstract") or ""
                ).strip() or None

                source["abstract_status"] = (
                    "AVAILABLE"
                    if source["abstract"]
                    else "NOT_AVAILABLE"
                )

                source["retrieval_status"] = (
                    source.get("retrieval_status")
                    or "METADATA_RETRIEVED"
                )

                # Retrieval and lexical matching never verify a source.
                source["evidence_status"] = "NOT_YET_CHECKED"

                combined.append(source)

        return combined

    def _assess_candidate_relevance(
        self, claims, sources, evidence_map, topic_profile=None
    ):
        """Assess semantic relevance of lexical candidates; never verify truth.

        ``topic_profile`` (optional) carries the deterministic concept
        vocabulary for the topic. When present, a candidate whose text shows
        no domain-concept match can never be rated HIGH: generic keyword
        overlap alone is not conceptual relevance.
        """
        profile = topic_profile if isinstance(topic_profile, dict) else {}
        concept_terms = list(profile.get("concept_terms") or [])

        source_by_id = {
            str(source.get("source_id")): source
            for source in sources
            if isinstance(source, dict) and source.get("source_id")
        }

        claim_records = []
        pair_records = []

        for index, mapping in enumerate(evidence_map, start=1):
            claim_id = f"claim_{index:03d}"
            claim = str(mapping.get("claim") or "").strip()
            candidates = mapping.get("candidate_sources", [])

            claim_records.append({
                "claim_id": claim_id,
                "claim": claim,
                "candidate_source_ids": [
                    str(item.get("source_id"))
                    for item in candidates
                    if isinstance(item, dict) and item.get("source_id")
                ]
            })

            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                source_id = str(candidate.get("source_id") or "")
                source = source_by_id.get(source_id)
                if not source:
                    continue

                abstract = str(source.get("abstract") or "").strip()
                if not abstract:
                    continue

                source_title = str(source.get("title") or "")
                relevance_report = source.get("relevance_report")
                if not isinstance(relevance_report, dict):
                    relevance_report = (
                        self._score_candidate_relevance(source, profile)
                        if profile else {}
                    )
                pair_records.append({
                    "claim_id": claim_id,
                    "claim": claim,
                    "source_id": source_id,
                    "source_title": source_title,
                    "abstract": abstract[:1000],
                    "concept_hits": list(
                        relevance_report.get("concept_hits") or []
                    ),
                    "domain_concept_hits": list(
                        relevance_report.get("domain_concept_hits") or []
                    ),
                    "strong_topic_hits": list(
                        relevance_report.get("strong_topic_hits") or []
                    ),
                    "claim_token_coverage": self._claim_token_coverage(
                        claim, " ".join([source_title, abstract])
                    ),
                })

        if not pair_records:
            coverage = []
            for item in claim_records:
                coverage.append({
                    **item,
                    "candidate_coverage_status": "NOT_COVERED",
                    "relevant_source_ids": [],
                    "assessed_source_count": 0
                })
            return [], coverage, "NO_SEMANTIC_CANDIDATES"

        if self.llm is None:
            assessments = []
            assessment_status = "NOT_ASSESSED"
        else:
            try:
                if hasattr(self.llm, "set_agent_context"):
                    self.llm.set_agent_context(self.role)

                raw = self.llm.chat_json(
                    self.SEMANTIC_RELEVANCE_PROMPT,
                    {
                        "candidate_pairs": pair_records,
                        "topic_concept_vocabulary": concept_terms,
                        "relevance_rule": (
                            "A candidate that shares only generic topic "
                            "words (for example 'silent' or 'space') with no "
                            "domain-concept match must be rated LOW, not "
                            "HIGH. Conceptual relevance is required for HIGH."
                            if concept_terms else
                            "Rate relevance from the abstract's actual "
                            "subject matter, never from keyword overlap."
                        ),
                    }
                )
                parsed = parse_json_response(raw)
                raw_assessments = parsed.get("assessments", [])

                allowed_pairs = {
                    (item["claim_id"], item["source_id"])
                    for item in pair_records
                }
                coverage_by_pair = {
                    (item["claim_id"], item["source_id"]):
                        item.get("claim_token_coverage", 0.0)
                    for item in pair_records
                }
                # Which hits can qualify a HIGH rating for THIS topic: a
                # domain-gated topic requires a domain concept, otherwise
                # any concept from the topic's vocabulary counts.
                qualifying_key = (
                    "domain_concept_hits"
                    if profile.get("requires_domain_concept")
                    else "concept_hits"
                )
                qualifying_label = (
                    "domain-concept match"
                    if profile.get("requires_domain_concept")
                    else "concept-vocabulary match"
                )
                concept_hits_by_pair = {
                    (item["claim_id"], item["source_id"]):
                        len(item.get(qualifying_key) or [])
                    for item in pair_records
                }

                normalized = {}

                for item in raw_assessments:
                    if not isinstance(item, dict):
                        continue

                    claim_id = str(item.get("claim_id") or "")
                    source_id = str(item.get("source_id") or "")
                    pair = (claim_id, source_id)

                    if pair not in allowed_pairs:
                        continue

                    level = str(
                        item.get("relevance_level") or ""
                    ).upper().strip()
                    quality = str(
                        item.get("abstract_quality") or ""
                    ).upper().strip()
                    scope = str(
                        item.get("evidence_scope") or ""
                    ).upper().strip()

                    if level not in {"HIGH", "MEDIUM", "LOW"}:
                        continue
                    raw_level = level
                    claim_token_coverage = coverage_by_pair.get(
                        (claim_id, source_id), 0.0
                    )
                    capped = False
                    cap_reasons = []
                    if (
                        level == "HIGH"
                        and claim_token_coverage < self.CLAIM_TOKEN_COVERAGE_FLOOR
                    ):
                        # Semantic judgment says HIGH, but the abstract
                        # grounds fewer than 40% of the claim's content
                        # terms. A HIGH rating cannot survive a partial
                        # match — cap it at MEDIUM and record why.
                        level = "MEDIUM"
                        capped = True
                        cap_reasons.append(
                            "Capped from HIGH to MEDIUM: the abstract "
                            f"covers only {claim_token_coverage:.0%} of the "
                            "claim's content terms (floor "
                            f"{self.CLAIM_TOKEN_COVERAGE_FLOOR:.0%})."
                        )
                    if (
                        level == "HIGH"
                        and concept_terms
                        and not concept_hits_by_pair.get((claim_id, source_id))
                    ):
                        # Generic keyword overlap is not conceptual
                        # relevance: no domain-concept term from the topic
                        # vocabulary occurs in this candidate's text, so it
                        # can never be COVERED / EVIDENCE_BACKED.
                        level = "MEDIUM"
                        capped = True
                        cap_reasons.append(
                            "Capped from HIGH to MEDIUM: the candidate shows "
                            f"no {qualifying_label} for this topic; only "
                            "generic keyword overlap was found."
                        )
                    if quality not in {"ADEQUATE", "LIMITED", "POOR"}:
                        quality = "NOT_ASSESSED"
                    if scope not in {"DIRECT", "CONTEXTUAL", "NOT_CLEAR"}:
                        scope = "NOT_CLEAR"

                    try:
                        score = int(item.get("relevance_score", 0))
                    except (TypeError, ValueError):
                        score = 0
                    score = max(0, min(100, score))

                    limitations = item.get("limitations", [])
                    if not isinstance(limitations, list):
                        limitations = []
                    limitations = [
                        str(value) for value in limitations if value
                    ]
                    limitations.extend(cap_reasons)

                    normalized[pair] = {
                        "claim_id": claim_id,
                        "source_id": source_id,
                        "source_title": source_by_id[source_id].get("title", ""),
                        "relevance_level": level,
                        "raw_relevance_level": raw_level,
                        "claim_token_coverage": claim_token_coverage,
                        "relevance_score": score,
                        "relevance_reason": str(
                            item.get("relevance_reason") or ""
                        ),
                        "abstract_quality": quality,
                        "evidence_scope": scope,
                        "limitations": limitations,
                        "concept_hit_count": concept_hits_by_pair.get(
                            (claim_id, source_id), 0
                        ),
                        "capped_from_high": capped,
                        "assessment_status": "ASSESSED"
                    }

                assessments = []
                for pair in sorted(allowed_pairs):
                    if pair in normalized:
                        assessments.append(normalized[pair])
                    else:
                        coverage = coverage_by_pair.get((pair[0], pair[1]), 0.0)
                        assessments.append({
                            "claim_id": pair[0],
                            "source_id": pair[1],
                            "source_title": source_by_id[pair[1]].get("title", ""),
                            "relevance_level": "NOT_ASSESSED",
                            "raw_relevance_level": None,
                            "claim_token_coverage": coverage,
                            "relevance_score": None,
                            "relevance_reason": "No valid assessment returned for this pair.",
                            "abstract_quality": "NOT_ASSESSED",
                            "evidence_scope": "NOT_CLEAR",
                            "limitations": [],
                            "assessment_status": "NOT_ASSESSED"
                        })

                assessment_status = (
                    "COMPLETED"
                    if any(x["assessment_status"] == "ASSESSED" for x in assessments)
                    else "INVALID_RESPONSE"
                )

            except Exception as exc:
                assessments = [{
                    "claim_id": pair["claim_id"],
                    "source_id": pair["source_id"],
                    "source_title": pair["source_title"],
                    "relevance_level": "NOT_ASSESSED",
                    "raw_relevance_level": None,
                    "claim_token_coverage": pair.get("claim_token_coverage", 0.0),
                    "relevance_score": None,
                    "relevance_reason": "Semantic assessment failed; human review is required.",
                    "abstract_quality": "NOT_ASSESSED",
                    "evidence_scope": "NOT_CLEAR",
                    "limitations": [str(exc)[:300]],
                    "assessment_status": "NOT_ASSESSED"
                } for pair in pair_records]
                assessment_status = "FAILED"

        by_claim = {}
        for assessment in assessments:
            by_claim.setdefault(assessment["claim_id"], []).append(assessment)

        coverage = []
        for record in claim_records:
            items = by_claim.get(record["claim_id"], [])
            assessed = [
                item for item in items
                if item["assessment_status"] == "ASSESSED"
            ]

            def meets_covered_triple(item):
                return (
                    item["relevance_level"] == "HIGH"
                    and item.get("evidence_scope") == "DIRECT"
                    and item.get("abstract_quality") == "ADEQUATE"
                )

            fully_covering = [
                item for item in assessed if meets_covered_triple(item)
            ]
            levels = {item["relevance_level"] for item in assessed}
            is_compound = self._is_compound_claim(record.get("claim"))

            if not items:
                status = (
                    "NOT_ASSESSED"
                    if assessment_status in {
                        "NOT_ASSESSED", "FAILED", "INVALID_RESPONSE"
                    }
                    else "NOT_COVERED"
                )
            elif not assessed:
                status = "NOT_ASSESSED"
            elif fully_covering and not is_compound:
                # COVERED requires the FULL triple: HIGH relevance on the
                # claim as a whole, DIRECT scope, ADEQUATE abstract —
                # and the same lexical floor applied to HIGH ratings.
                # Compound claims are capped at PARTIALLY_COVERED: one
                # source cannot establish both propositions.
                status = "COVERED"
            elif fully_covering or "MEDIUM" in levels or "HIGH" in levels:
                status = "PARTIALLY_COVERED"
            else:
                status = "NOT_COVERED"

            coverage.append({
                **record,
                "compound_claim": bool(is_compound),
                "candidate_coverage_status": status,
                "relevant_source_ids": [
                    item["source_id"] for item in fully_covering
                ],
                "assessed_source_count": len(assessed)
            })

        return assessments, coverage, assessment_status


    @staticmethod
    def _apply_claim_classifications(claims, coverage, assessments):
        """Attach provisional evidence classes; never verify source identity."""
        coverage_by_claim = {
            str(item.get("claim") or "").strip(): item
            for item in coverage
            if isinstance(item, dict)
        }
        assessments_by_claim = {}
        for item in assessments:
            if isinstance(item, dict):
                assessments_by_claim.setdefault(
                    str(item.get("claim_id") or ""), []
                ).append(item)

        normalized_claims = []
        unresolved_questions = []

        for raw in claims if isinstance(claims, list) else []:
            if isinstance(raw, dict):
                item = dict(raw)
                claim = str(item.get("claim") or "").strip()
            else:
                claim = str(raw or "").strip()
                item = {"claim": claim}

            if not claim:
                continue

            cov = coverage_by_claim.get(claim, {})
            claim_id = str(cov.get("claim_id") or "")
            pairs = assessments_by_claim.get(claim_id, [])

            direct_ids = []
            contextual_ids = []

            for pair in pairs:
                if pair.get("assessment_status") != "ASSESSED":
                    continue
                source_id = str(pair.get("source_id") or "").strip()
                if not source_id:
                    continue

                level = pair.get("relevance_level")
                scope = pair.get("evidence_scope")
                quality = pair.get("abstract_quality")

                if level == "HIGH" and scope == "DIRECT" and quality == "ADEQUATE":
                    direct_ids.append(source_id)
                elif (
                    level in {"HIGH", "MEDIUM"}
                    and (
                        scope == "CONTEXTUAL"
                        or level == "MEDIUM"
                        or quality == "LIMITED"
                    )
                ):
                    contextual_ids.append(source_id)

            direct_ids = sorted(set(direct_ids))
            contextual_ids = sorted(set(contextual_ids))

            is_compound = bool(item.get("compound_claim"))

            if is_compound:
                # One source cannot establish two independent
                # propositions. Direct hits become contextual until the
                # claim is split; never EVIDENCE_BACKED as a composite.
                direct_ids = []
                assessed_ids = {
                    str(pair.get("source_id") or "")
                    for pair in pairs
                    if isinstance(pair, dict)
                    and pair.get("assessment_status") == "ASSESSED"
                    and pair.get("source_id")
                }
                contextual_ids = sorted(
                    set(contextual_ids) | assessed_ids
                )

            if direct_ids:
                classification = "EVIDENCE_BACKED"
                basis = "HIGH relevance, DIRECT scope, ADEQUATE abstract; provisional."
            elif is_compound and contextual_ids:
                classification = "CONTEXTUAL"
                basis = (
                    "Compound claim: a single source cannot establish "
                    "both propositions; split the claim for full support."
                )
            elif contextual_ids:
                classification = "CONTEXTUAL"
                basis = "Related or indirect candidate evidence; cautious wording required."
            else:
                classification = "UNRESOLVED"
                basis = "No adequate direct or contextual candidate evidence assessed."

            item.update({
                "research_classification": classification,
                "direct_evidence_source_ids": direct_ids,
                "contextual_evidence_source_ids": contextual_ids,
                "evidence_source_ids": sorted(set(direct_ids + contextual_ids)),
                "evidence_basis": basis,
                "evidence_status": "PROVISIONAL_NOT_VERIFIED",
            })
            normalized_claims.append(item)

            if classification == "UNRESOLVED":
                unresolved_questions.append(
                    "What reliable evidence, if any, supports or explains: "
                    + claim.rstrip(".?!")
                    + "?"
                )

            if isinstance(cov, dict):
                cov["research_classification"] = classification
                cov["direct_evidence_source_ids"] = direct_ids
                cov["contextual_evidence_source_ids"] = contextual_ids

        return normalized_claims, unresolved_questions

    def execute(self, payload):
        if self.demo:
            return self.demo_response(payload)

        idea = payload.get("idea", {})
        if not isinstance(idea, dict):
            idea = {}

        # Lock retrieval to the user's original topic.
        original_topic = (
            payload.get("topic")
            or idea.get("topic")
            or idea.get("working_title")
        )
        query = str(original_topic or "").strip()

        # Retrieve literature BEFORE asking the LLM to formulate claims.
        # Topic-aware multi-query retrieval with semantic relevance
        # filtering and bounded expansion rounds (production fix for job
        # 20261121T033422Z "Why Is Space Silent?": generic keyword-only
        # retrieval returned eight off-topic candidates, every claim ended
        # UNRESOLVED, and the script stage failed closed).
        topic_tokens = self._topic_tokens(query) if query else set()
        profile = self._build_topic_profile(query)
        candidate_sources = []
        dropped_candidates = []
        retrieval = {
            "status": "NOT_RUN",
            "error": None,
            "rounds": [],
            "queries_used": [],
            "provider_errors": {},
            "search_errors": [],
            "planner_status": profile.get("planner_status"),
            "planner_notes": [],
            "concept_terms": list(profile.get("concept_terms") or []),
        }

        if query:
            candidate_sources, dropped_candidates, retrieval = (
                self._retrieve_relevant(query, profile)
            )

        provider_errors = dict(retrieval.get("provider_errors") or {})
        generation_payload = dict(payload)
        generation_payload["research_sources_for_claim_generation"] = [
            {
                "source_id": source.get("source_id"),
                "title": source.get("title"),
                "doi": source.get("doi"),
                "publication_year": source.get("publication_year"),
                "journal": source.get("journal"),
                "abstract": str(source.get("abstract") or "")[:1400],
                "abstract_status": source.get("abstract_status"),
                "source_material_status": "CANDIDATE_ONLY",
            }
            for source in candidate_sources
            if source.get("abstract")
        ]
        generation_payload["research_evidence_policy"] = (
            "Generate claims only after examining supplied candidate abstracts. "
            "Separate direct evidence, contextual information, and unresolved "
            "questions. Do not treat metadata or keyword overlap as proof."
        )

        result = super().execute(generation_payload)

        if not isinstance(result, dict):
            result = {}
        if not result.get("key_claims") and isinstance(result.get("claims"), list):
            result["key_claims"] = list(result["claims"])
        if not result.get("key_claims"):
            # Deterministic abstract-sentence extraction when a small fallback LLM
            # (e.g. Ollama 3B after cloud 429) omits key_claims despite retrieved abstracts.
            extracted: list[dict[str, Any]] = []
            for src in candidate_sources:
                abs_text = str(src.get("abstract") or "").strip()
                if len(abs_text) < 40:
                    continue
                sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", abs_text) if len(s.strip()) >= 35]
                for sent in sents[:2]:
                    extracted.append({
                        "claim": sent[:260],
                        "claim_type": "DIRECT_EVIDENCE",
                        "source_id": src.get("source_id") or "",
                        "source_name": src.get("title") or src.get("journal") or "Scholarly Source",
                        "source_url": src.get("url") or "",
                        "confidence": "medium",
                    })
                    if len(extracted) >= 5:
                        break
                if len(extracted) >= 5:
                    break
            if extracted:
                result["key_claims"] = extracted

        if query:
            result["research_question"] = query

        result["scholarly_sources"] = []
        result["source_verification_reports"] = []
        result["evidence_map"] = []
        result["semantic_relevance_assessments"] = []
        result["candidate_coverage"] = []
        result["semantic_assessment_status"] = "NOT_RUN"
        result["scholarly_search_status"] = "NOT_RUN"
        result["dropped_candidates"] = list(dropped_candidates)
        result["dropped_claims"] = []
        result["split_claims"] = []
        result["search_queries_used"] = list(retrieval.get("queries_used") or [])
        result["retrieval_rounds"] = list(retrieval.get("rounds") or [])
        result["relevant_source_count"] = len(candidate_sources)
        result["source_verification_summary"] = None
        result["topic_profile"] = {
            "query_core": profile.get("query_core"),
            "topic_tokens": sorted(profile.get("topic_tokens") or []),
            "concept_terms": list(retrieval.get("concept_terms") or []),
            "planner_status": retrieval.get("planner_status"),
            "planner_notes": list(retrieval.get("planner_notes") or []),
        }

        if not query:
            result["scholarly_search_status"] = "NO_QUERY"
            result["source_status"] = "candidate_not_checked"
            result.setdefault("uncertainty_notes", []).append(
                "No research query was available."
            )
            return result

        # Deterministic claim gate: drop off-topic claims BEFORE evidence
        # mapping so contaminated retrieval cannot leak into the output.
        filtered_claims, dropped_claims = self._filter_claims(
            result.get("key_claims", []), topic_tokens
        )
        # Compound claims: record independently checkable propositions
        # (advisory) and keep the conservative CONTEXTUAL cap downstream.
        filtered_claims, split_records = self._annotate_compound_claims(
            filtered_claims
        )
        result["key_claims"] = filtered_claims
        result["dropped_claims"] = dropped_claims
        result["split_claims"] = split_records

        try:
            if retrieval.get("status") == "FAILED":
                raise RuntimeError(
                    retrieval.get("error")
                    or "Initial evidence-first literature search failed."
                )

            # Reuse the exact (already topically filtered) candidates
            # used during claim generation.
            sources = list(candidate_sources)

            verification_reports = []
            for source in sources:
                try:
                    report = self.source_verifier.verify_source(source)
                except Exception as exc:
                    report = {
                        "source_id": source.get("source_id"),
                        "doi_verification": {
                            "doi": source.get("doi"),
                            "status": "VERIFICATION_ERROR",
                            "metadata": None,
                            "error": str(exc),
                        },
                        "identity_verification": {
                            "status": "IDENTITY_UNVERIFIED",
                            "metadata_comparison": None,
                        },
                        "landing_page_check": {
                            "status": "UNKNOWN",
                            "http_status": None,
                            "error": str(exc),
                        },
                        "evidence_status": "NOT_YET_CHECKED",
                        "source_status": "candidate_not_checked",
                        "limitations": [
                            "Identity verification failed; human review is required."
                        ],
                    }

                identity = report.get("identity_verification", {})
                identity_status = (
                    identity.get("status")
                    if isinstance(identity, dict)
                    else "IDENTITY_UNVERIFIED"
                )
                source["identity_verification_status"] = (
                    identity_status or "IDENTITY_UNVERIFIED"
                )
                verification_reports.append(report)

            # Explicit verification state: identity/metadata reachability
            # is NEVER evidence verification (production requirement).
            identity_counts: dict = {}
            for source in sources:
                key = str(
                    source.get("identity_verification_status")
                    or "IDENTITY_UNVERIFIED"
                )
                identity_counts[key] = identity_counts.get(key, 0) + 1
            result["source_verification_summary"] = {
                "source_count": len(sources),
                "identity_status_counts": identity_counts,
                "evidence_verification": "NOT_ESTABLISHED",
                "note": (
                    "DOI metadata or landing-page reachability never marks "
                    "a source as evidence-verified; claim-level evidence "
                    "remains PROVISIONAL_NOT_VERIFIED until fact-check and "
                    "human review."
                ),
            }

            # Retrieve legal OA full text once per deduplicated source, bounded
            # to the highest-relevance candidates with abstracts so multi-minute
            # PDF downloads of marginal papers do not stall the pipeline.
            def _ft_priority(src):
                rep = src.get("relevance_report") or {}
                has_abs = 1 if str(src.get("abstract") or "").strip() else 0
                d_hits = len(rep.get("domain_concept_hits") or [])
                s_hits = len(rep.get("strong_topic_hits") or [])
                return (has_abs, d_hits, s_hits)

            ranked_for_ft = sorted(
                range(len(sources)),
                key=lambda idx: _ft_priority(sources[idx]),
                reverse=True,
            )
            ft_eligible_indices = set(ranked_for_ft[:4])

            for idx_src, source in enumerate(sources):
                if idx_src not in ft_eligible_indices:
                    source["full_text_retrieval_status"] = "SKIPPED_LOW_PRIORITY"
                    source["full_text_download_status"] = "NOT_ATTEMPTED"
                    source["text_extraction_status"] = "NOT_ATTEMPTED"
                    source["full_text"] = None
                    source["full_text_length"] = 0
                    source["retrieved_pdf_url"] = None
                    continue
                try:
                    text_retrieval = self.full_text_retriever.retrieve(source)
                    if not isinstance(text_retrieval, dict):
                        text_retrieval = {}
                except Exception:
                    text_retrieval = {
                        "retrieval_status": "FULL_TEXT_UNAVAILABLE",
                        "download_status": "RETRIEVAL_ERROR",
                        "text_extraction_status": "NOT_ATTEMPTED",
                        "full_text": None,
                        "full_text_length": 0,
                        "retrieved_url": None,
                    }

                full_text = text_retrieval.get("full_text")
                if not isinstance(full_text, str) or not full_text.strip():
                    full_text = None

                source["full_text_retrieval_status"] = (
                    text_retrieval.get("retrieval_status")
                    or "FULL_TEXT_UNAVAILABLE"
                )
                source["full_text_download_status"] = (
                    text_retrieval.get("download_status")
                    or "NOT_ATTEMPTED"
                )
                source["text_extraction_status"] = (
                    text_retrieval.get("text_extraction_status")
                    or "NOT_ATTEMPTED"
                )
                source["full_text"] = full_text
                source["full_text_length"] = len(full_text or "")
                source["retrieved_pdf_url"] = text_retrieval.get("retrieved_url")

            result["scholarly_sources"] = sources
            result["source_verification_reports"] = verification_reports
            result["evidence_map"] = self._build_evidence_map(
                result.get("key_claims", []),
                sources,
            )
            (
                result["semantic_relevance_assessments"],
                result["candidate_coverage"],
                result["semantic_assessment_status"]
            ) = self._assess_candidate_relevance(
                result.get("key_claims", []),
                sources,
                result["evidence_map"],
                profile
            )
            # Honest status: a search that returned nothing relevant is not
            # a completed evidence search.
            result["scholarly_search_status"] = (
                "COMPLETED" if sources else "NO_RELEVANT_SOURCES"
            )

        except Exception as exc:
            logger.warning(
                "Researcher scholarly pipeline failed for query=%r: %s",
                query,
                exc,
            )
            retrieval_status = str(retrieval.get("status") or "")
            if retrieval_status == "COMPLETED" and candidate_sources:
                # Search succeeded; a later stage (verification, full text,
                # or assessment) failed.
                result["scholarly_search_status"] = "COMPLETED"
            elif retrieval_status == "FAILED":
                result["scholarly_search_status"] = "FAILED"
            else:
                result["scholarly_search_status"] = "NO_RELEVANT_SOURCES"
            result["scholarly_search_error"] = str(exc)
            result.setdefault("uncertainty_notes", []).append(
                f"Evidence-first literature pipeline failed: {str(exc)[:500]}"
            )

        (
            result["key_claims"],
            result["unresolved_research_questions"],
        ) = self._apply_claim_classifications(
            result.get("key_claims", []),
            result.get("candidate_coverage", []),
            result.get("semantic_relevance_assessments", []),
        )

        # Referential integrity: claims may only point at sources that
        # actually exist in this run; source_name/source_url are
        # rewritten from the mapped source (never a model-invented DOI).
        result["key_claims"] = self._repair_source_references(
            result.get("key_claims", []),
            result.get("scholarly_sources", []),
        )

        result["source_status"] = "candidate_not_checked"
        result["research_provider_errors"] = provider_errors

        notes = result.get("uncertainty_notes")
        if not isinstance(notes, list):
            notes = []

        if result.get("dropped_candidates"):
            notes.append(
                f"{len(result['dropped_candidates'])} retrieved candidate(s) "
                "were excluded as unrelated to the research question."
            )
        if result.get("dropped_claims"):
            notes.append(
                f"{len(result['dropped_claims'])} generated claim(s) were "
                "excluded as off-topic or duplicates."
            )
        if dropped_claims:
            notes.append(
                "Off-topic claims excluded: "
                + "; ".join(
                    str(item.get("claim", ""))[:120]
                    for item in dropped_claims[:5]
                )
            )

        search_status = str(result.get("scholarly_search_status") or "")
        if search_status == "NO_RELEVANT_SOURCES":
            notes.append(
                "No relevant sources survived semantic relevance filtering: "
                f"{len(result.get('dropped_candidates') or [])} candidate(s) "
                "were retrieved and rejected as off-topic, so no claim can be "
                "evidence-backed in this run. Every claim is UNRESOLVED and "
                "the research stage must not be reported as successful."
            )
        elif search_status == "FAILED":
            notes.append(
                "Literature retrieval failed for every configured provider; "
                "no sources were assessed and no evidence was established."
            )
        if provider_errors:
            notes.append(
                "Partial provider failure: "
                + "; ".join(
                    f"{provider}: {str(message)[:160]}"
                    for provider, message in sorted(provider_errors.items())
                )
            )
        if result.get("split_claims"):
            notes.append(
                f"{len(result['split_claims'])} compound claim(s) were flagged "
                "for decomposition into independently verifiable propositions; "
                "a composite claim can never be EVIDENCE_BACKED as a whole."
            )

        notes.append(
            "Retrieved publication metadata and abstracts are candidate "
            "material only. Candidates pass a topic-aware semantic relevance "
            "gate before claim generation, but relevance is not proof of "
            "scientific support. Semantic relevance and candidate coverage "
            "are discovery aids, not evidence verdicts. Full source and "
            "claim-level verification remain necessary."
        )

        result["uncertainty_notes"] = notes
        result["warning_details"] = classify_research_warnings(result)
        result["canonical_claims"] = build_canonical_claims(result)

        return result

    def run_targeted_recovery(
        self,
        payload,
        diagnosis,
        *,
        existing_research=None,
        attempt=2,
        narrowed_angle=None,
    ):
        """Bounded targeted research recovery when initial evidence is insufficient.

        - Preserves original topic immutability and never fabricates sources or claims.
        - Attempt 2: targeted mechanism queries built from primary domain concepts
          + unresolved claim terms, filtering strictly for high-relevance abstracts.
        - Attempt 3: narrows claim generation to the single verifiable core
          mechanism supported by retrieved abstracts, dropping peripheral claims.
        """
        if self.demo:
            return self.demo_response(payload)

        idea = payload.get("idea", {})
        if not isinstance(idea, dict):
            idea = {}

        original_topic = (
            payload.get("topic")
            or idea.get("topic")
            or idea.get("working_title")
        )
        query = str(original_topic or "").strip()
        if not query:
            return self.execute(payload)

        prev = existing_research if isinstance(existing_research, dict) else {}
        profile = self._build_topic_profile(query)
        domain_concepts = list(profile.get("domain_concept_terms") or [])
        primary_triggers = list(profile.get("primary_triggers") or [])

        # Build crisp domain-mechanism queries distinct from already-tried queries
        tried_lower = {
            str(q).strip().casefold()
            for q in (prev.get("search_queries_used") or [])
            if str(q).strip()
        }
        targeted_queries = []
        if primary_triggers and domain_concepts:
            lead = " ".join(primary_triggers[:2])
            for concept in domain_concepts[:5]:
                targeted_queries.append(f"{lead} {concept}")
        for idx in range(0, min(len(domain_concepts) - 1, 6), 2):
            targeted_queries.append(f"{domain_concepts[idx]} {domain_concepts[idx + 1]}")
        if narrowed_angle:
            targeted_queries.insert(0, str(narrowed_angle).strip())
        # Add concise query from affected/unresolved claims if lexicon was empty
        if not targeted_queries:
            for claim_text in (diagnosis.get("affected_claims") or [])[:3]:
                toks = [
                    t for t in sorted(self._topic_tokens(str(claim_text)))
                    if t not in self.WEAK_QUERY_TERMS
                ]
                if toks:
                    targeted_queries.append(" ".join(toks[:5]))

        dedup_queries = []
        seen_q = set(tried_lower)
        for q in targeted_queries:
            cleaned = " ".join(str(q).split())
            if cleaned and cleaned.casefold() not in seen_q:
                seen_q.add(cleaned.casefold())
                dedup_queries.append(cleaned)
        # Allow up to 4 targeted queries in recovery
        dedup_queries = dedup_queries[:4]

        # Preserve any previously retrieved sources that pass the updated domain filter
        prior_sources = [
            dict(s) for s in (prev.get("scholarly_sources") or [])
            if isinstance(s, dict)
        ]
        kept_prior, dropped_prior = self._filter_candidates_semantic(
            prior_sources, profile
        )
        seen_ids = {
            str(s.get("source_id") or "")
            for s in kept_prior
            if s.get("source_id")
        }
        # Never re-ingest previously dropped off-topic candidates
        for d in (prev.get("dropped_candidates") or []):
            if isinstance(d, dict) and d.get("source_id"):
                seen_ids.add(str(d["source_id"]))

        recovered_sources = list(kept_prior)
        dropped_candidates = list(prev.get("dropped_candidates") or []) + list(dropped_prior)
        provider_errors = dict(prev.get("research_provider_errors") or {})
        recovery_queries_used = []
        provenance = {}

        for current_query in dedup_queries:
            recovery_queries_used.append(current_query)
            try:
                search_result = self.research_engine.search(
                    current_query, limit=self.PER_QUERY_LIMIT
                )
            except Exception as exc:
                provider_errors[f"recovery_attempt_{attempt}"] = str(exc)
                continue

            if isinstance(search_result, dict):
                cand_err = search_result.get("provider_errors")
                if isinstance(cand_err, dict):
                    for prov, msg in cand_err.items():
                        provider_errors.setdefault(prov, str(msg))

            fresh = []
            for source in self._prepare_sources(search_result):
                sid = str(source.get("source_id") or "")
                if not sid:
                    continue
                provenance.setdefault(sid, []).append(current_query)
                if sid in seen_ids:
                    continue
                seen_ids.add(sid)
                fresh.append(source)

            kept, rejected = self._filter_candidates_semantic(fresh, profile)
            for s in kept:
                s["retrieved_for_queries"] = list(provenance.get(str(s.get("source_id") or ""), [current_query]))
            recovered_sources.extend(kept)
            dropped_candidates.extend(rejected)
            # Stop early once we have at least 3 high-relevance sources with abstracts
            with_abs = [s for s in recovered_sources if str(s.get("abstract") or "").strip()]
            if len(with_abs) >= 3:
                break

        # Build generation payload strictly grounded in the recovered abstracts
        generation_payload = dict(payload)
        generation_payload["research_sources_for_claim_generation"] = [
            {
                "source_id": source.get("source_id"),
                "title": source.get("title"),
                "doi": source.get("doi"),
                "publication_year": source.get("publication_year"),
                "journal": source.get("journal"),
                "abstract": str(source.get("abstract") or "")[:1400],
                "abstract_status": source.get("abstract_status"),
                "source_material_status": "CANDIDATE_ONLY",
            }
            for source in recovered_sources
            if source.get("abstract")
        ]
        if attempt >= 3:
            generation_payload["research_evidence_policy"] = (
                "TARGETED RECOVERY (SCOPE REFINEMENT): Generate ONLY 2 concise, "
                "atomic factual claims that are directly supported by the supplied "
                "candidate abstracts for the core physical/scientific mechanism of "
                "the topic. Drop all speculative or peripheral subclaims. "
                "Do not invent facts beyond what the abstracts state."
            )
        else:
            generation_payload["research_evidence_policy"] = (
                "TARGETED EVIDENCE RECOVERY: Previous search lacked usable "
                "domain-relevant claims. Generate 2-3 atomic, directly verifiable "
                "claims strictly grounded in the supplied scholarly abstracts "
                "explaining the central mechanism of the topic."
            )
        if narrowed_angle:
            generation_payload["narrowed_focus"] = str(narrowed_angle)

        result = super().execute(generation_payload)
        if not isinstance(result, dict):
            result = {}
        if not result.get("key_claims") and isinstance(result.get("claims"), list):
            result["key_claims"] = list(result["claims"])
        if not result.get("key_claims"):
            # Deterministic abstract-sentence extraction when a small fallback LLM
            # (e.g. Ollama 3B after cloud 429) omits key_claims despite retrieved abstracts.
            extracted: list[dict[str, Any]] = []
            for src in recovered_sources:
                abs_text = str(src.get("abstract") or "").strip()
                if len(abs_text) < 40:
                    continue
                sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", abs_text) if len(s.strip()) >= 35]
                for sent in sents[:2]:
                    extracted.append({
                        "claim": sent[:260],
                        "claim_type": "DIRECT_EVIDENCE",
                        "source_id": src.get("source_id") or "",
                        "source_name": src.get("title") or src.get("journal") or "Scholarly Source",
                        "source_url": src.get("url") or "",
                        "confidence": "medium",
                    })
                    if len(extracted) >= 5:
                        break
                if len(extracted) >= 5:
                    break
            if extracted:
                result["key_claims"] = extracted

        result["research_question"] = query
        result["dropped_candidates"] = dropped_candidates
        result["search_queries_used"] = list(prev.get("search_queries_used") or []) + recovery_queries_used
        result["retrieval_rounds"] = list(prev.get("retrieval_rounds") or []) + [{
            "round": f"recovery_{attempt}",
            "queries": recovery_queries_used,
            "relevant_added": max(0, len(recovered_sources) - len(kept_prior)),
            "total_relevant": len(recovered_sources),
        }]
        result["relevant_source_count"] = len(recovered_sources)
        result["topic_profile"] = {
            "query_core": profile.get("query_core"),
            "topic_tokens": sorted(profile.get("topic_tokens") or []),
            "concept_terms": list(profile.get("concept_terms") or []),
            "domain_concept_terms": list(profile.get("domain_concept_terms") or []),
            "planner_status": f"TARGETED_RECOVERY_ATTEMPT_{attempt}",
            "planner_notes": [f"Triggered by {diagnosis.get('failure_category') or 'INSUFFICIENT_EVIDENCE'}"],
        }

        topic_tokens = self._topic_tokens(query)
        filtered_claims, dropped_claims = self._filter_claims(
            result.get("key_claims", []), topic_tokens
        )
        filtered_claims, split_records = self._annotate_compound_claims(filtered_claims)
        result["key_claims"] = filtered_claims
        result["dropped_claims"] = dropped_claims
        result["split_claims"] = split_records

        # Verify source identities and retrieve OA full text (bounded to top 3)
        verification_reports = []
        for idx_s, source in enumerate(recovered_sources):
            try:
                report = self.source_verifier.verify_source(source)
            except Exception as exc:
                report = {
                    "source_id": source.get("source_id"),
                    "identity_verification": {"status": "IDENTITY_UNVERIFIED"},
                    "limitations": [f"Identity verification failed: {exc}"],
                }
            ident = report.get("identity_verification", {})
            source["identity_verification_status"] = (
                ident.get("status") if isinstance(ident, dict) else "IDENTITY_UNVERIFIED"
            ) or "IDENTITY_UNVERIFIED"
            verification_reports.append(report)

            if idx_s < 3 and str(source.get("abstract") or "").strip():
                try:
                    tr = self.full_text_retriever.retrieve(source) or {}
                except Exception:
                    tr = {}
                ft = tr.get("full_text")
                source["full_text"] = ft if isinstance(ft, str) and ft.strip() else None
                source["full_text_length"] = len(source["full_text"] or "")
                source["full_text_retrieval_status"] = tr.get("retrieval_status") or "FULL_TEXT_UNAVAILABLE"
                source["full_text_download_status"] = tr.get("download_status") or "NOT_ATTEMPTED"
                source["text_extraction_status"] = tr.get("text_extraction_status") or "NOT_ATTEMPTED"
                source["retrieved_pdf_url"] = tr.get("retrieved_url")

        result["scholarly_sources"] = recovered_sources
        result["source_verification_reports"] = verification_reports
        result["evidence_map"] = self._build_evidence_map(result.get("key_claims", []), recovered_sources)
        (
            result["semantic_relevance_assessments"],
            result["candidate_coverage"],
            result["semantic_assessment_status"],
        ) = self._assess_candidate_relevance(
            result.get("key_claims", []),
            recovered_sources,
            result["evidence_map"],
            profile,
        )
        result["scholarly_search_status"] = (
            "COMPLETED" if recovered_sources else "NO_RELEVANT_SOURCES"
        )
        (
            result["key_claims"],
            result["unresolved_research_questions"],
        ) = self._apply_claim_classifications(
            result.get("key_claims", []),
            result.get("candidate_coverage", []),
            result.get("semantic_relevance_assessments", []),
        )
        result["key_claims"] = self._repair_source_references(
            result.get("key_claims", []),
            result.get("scholarly_sources", []),
        )
        result["source_status"] = "candidate_not_checked"
        result["research_provider_errors"] = provider_errors
        result["recovery_metadata"] = {
            "attempt": attempt,
            "narrowed_angle": narrowed_angle,
            "queries_added": recovery_queries_used,
            "sources_after_recovery": len(recovered_sources),
            "trigger_failure_category": diagnosis.get("failure_category"),
        }
        notes = result.get("uncertainty_notes")
        if not isinstance(notes, list):
            notes = []
        notes.append(
            f"Targeted evidence recovery attempt {attempt} executed with "
            f"{len(recovery_queries_used)} domain-focused query(ies); "
            f"{len(recovered_sources)} relevant source(s) retained."
        )
        result["uncertainty_notes"] = notes
        result["warning_details"] = classify_research_warnings(result)
        result["canonical_claims"] = build_canonical_claims(result)
        return result

    def demo_response(self, payload):
        idea = payload.get("idea", {})
        if not isinstance(idea, dict):
            idea = {}

        raw_topic = (
            payload.get("topic")
            or idea.get("topic")
            or idea.get("working_title")
            or idea.get("title")
        )

        topic = str(raw_topic).strip() if raw_topic else ""

        if not topic:
            topic = "Why is space silent?"

        research_question = (
            f"What evidence-based explanations address this topic: {topic}"
        )

        source_name = "Not assigned — requires source research"

        return {
            "research_question": research_question,
            "key_claims": [
                {
                    "claim": (
                        f"Identify the main factors or mechanisms relevant "
                        f"to {topic}, and determine which are supported by "
                        "reliable evidence."
                    ),
                    "source_name": source_name,
                    "source_url": None,
                    "verification_needed": (
                        f"Find reliable sources that explain the main "
                        f"factors or mechanisms related to {topic}."
                    )
                },
                {
                    "claim": (
                        f"Examine the context and contributing conditions "
                        f"that may influence {topic}, without assuming a "
                        "single cause."
                    ),
                    "source_name": source_name,
                    "source_url": None,
                    "verification_needed": (
                        f"Check whether research on {topic} identifies "
                        "multiple contributing factors or important "
                        "contextual limitations."
                    )
                },
                {
                    "claim": (
                        f"Distinguish established findings from hypotheses "
                        f"and unresolved questions concerning {topic}."
                    ),
                    "source_name": source_name,
                    "source_url": None,
                    "verification_needed": (
                        f"Compare authoritative sources and identify "
                        f"uncertainties or disagreements about {topic}."
                    )
                }
            ],
            "source_status": "candidate_not_checked",
            "scholarly_sources": [],
            "evidence_map": [],
            "dropped_candidates": [],
            "dropped_claims": [],
            "scholarly_search_status": "NOT_RUN_DEMO",
            "uncertainty_notes": [
                "Demo mode does not perform live scholarly searches.",
                "The listed items are research directions, not verified "
                "scientific claims.",
                "No source URL or publication metadata is supplied until "
                "a real source has been retrieved and checked."
            ]
        }
