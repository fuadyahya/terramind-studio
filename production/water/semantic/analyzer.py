"""Domain-independent narrative semantic analyzer (Stage 1).

Extracts structured concepts, entities, actions, spatial/temporal/causal
relationships, concept hierarchy, explanation mode, and confidence from any
narration segment — without restricting to a closed list of topics.
"""
from __future__ import annotations

import re
from typing import Any

from production.water.semantic.contracts import (
    CausalRelation,
    ConceptHierarchy,
    EpisodeSemanticPlan,
    NarrativeSegmentAlignment,
    SemanticConcept,
    SemanticEntity,
)


# Extensible pattern lexicon: (canonical_entity, kind, role, trigger_terms)
_ENTITY_LEXICON: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("urban_building", "structure", "primary", ("building", "buildings", "skyscraper", "tower", "towers", "city", "skyline", "bridge", "arch")),
    ("valley", "location", "environment", ("valley", "basin", "canyon", "plain", "hills", "hillside", "mountain")),
    ("tectonic_fault", "phenomenon", "primary", ("fault", "tectonic", "hypocenter", "epicenter", "plate", "plates", "subduction", "slab", "lithosphere", "crust", "mantle")),
    ("seismic_wave", "phenomenon", "primary", ("p-wave", "s-wave", "p-waves", "s-waves", "seismic", "rayleigh", "surface wave", "compression", "shear", "tremor", "jolt", "shockwave")),
    ("seismograph", "machine", "primary", ("seismograph", "borehole", "sensor", "sensors", "station", "stations", "drum", "monitor")),
    ("early_warning_alert", "machine", "secondary", ("alert", "alerts", "warning", "phone", "smartphone", "broadcast", "detect")),
    ("water_body", "location", "environment", ("ocean", "oceans", "sea", "seas", "river", "rivers", "watershed", "aquifer", "aquifers", "water", "droplet", "droplets", "vapor", "moisture", "rain", "rainfall", "cloud", "clouds", "stream", "streams")),
    ("offshore_platform", "machine", "primary", ("offshore", "platform", "rig", "fpso", "vessel", "subsea", "wellhead", "pipeline", "separator", "turbine")),
    ("drilling_equipment", "machine", "primary", ("drill", "drilling", "drill bit", "borehole", "mud", "pump", "well")),
    ("petroleum_reservoir", "location", "primary", ("reservoir", "anticline", "porous", "sandstone", "caprock", "crude", "oil", "gas", "hydrocarbon", "strata", "rock layer")),
    ("satellite", "celestial_body", "primary", ("satellite", "satellites", "spacecraft", "solar array", "gyroscope", "probe")),
    ("celestial_planet", "celestial_body", "environment", ("earth", "planet", "orbit", "orbital", "gravity", "outer space", "deep space", "vacuum", "sun", "moon", "star")),
    ("acoustic_wave", "phenomenon", "primary", ("sound wave", "anti-phase", "destructive interference", "headphone", "headphones", "noise-canceling", "noise-cancelling", "microphone", "ear canal", "acoustics", "audio wave", "unwanted noise")),
    ("historical_road", "historical_artifact", "primary", ("roman", "rome", "via appia", "aqueduct", "groma", "basalt", "flagstone", "mortar", "pozzolana", "legion", "empire", "chariot", "catapult", "temple", "pyramid", "cathedral", "medieval", "ancient", "silk road", "printing press")),
    ("semiconductor_device", "machine", "primary", ("semiconductor", "transistor", "mosfet", "silicon", "wafer", "microchip", "chip", "circuit", "lattice", "doping", "electron", "gate")),
    ("biological_cell", "organism", "primary", ("leaf", "leaves", "chloroplast", "chlorophyll", "photosynthesis", "sunlight", "glucose", "oxygen", "carbon dioxide", "cell", "membrane", "root", "plant", "neuron", "heart", "blood", "dna", "enzyme")),
    ("structural_bridge", "structure", "primary", ("suspension", "cable", "truss", "tension", "compression", "beam", "span", "deck", "pier")),
    ("volcanic_system", "phenomenon", "primary", ("volcano", "magma", "lava", "caldera", "eruption", "ash", "crater", "vent")),
    ("cognitive_network", "organism", "primary", ("brain", "mind", "working memory", "attention", "prefrontal", "cortex", "distraction", "distractions", "synapse", "synapses", "neural", "cognitive", "perception", "dream", "dreams", "focus", "mental", "sensory")),
    ("optical_phenomenon", "phenomenon", "primary", ("halo", "halos", "solar halo", "mirage", "mirages", "aurora", "prism", "prisms", "ice crystal", "ice crystals", "cirrus", "refract", "refraction", "rainbow", "bioluminescen", "optical")),
    ("story_motif", "historical_artifact", "primary", ("watchmaker", "letter", "parcel", "harbor", "clock", "clockmaker", "lantern", "lamp", "fog", "village", "weaver", "pier", "skiff", "doorstep", "workshop", "porch", "memory")),
)

# Action lexicon: (canonical_action, motion_type, trigger_terms)
_ACTION_LEXICON: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("story_progression", "progressive_reveal", ("deliver", "open", "arrive", "knock", "wait", "whisper", "reveal", "shine", "glow", "reconcil", "remember", "return", "hear")),
    ("cognitive_filtering", "signal_recording", ("filter", "filtering", "focus", "focusing", "suppress", "ignore", "gating", "prioritiz", "hold", "retain", "process", "select", "recall")),
    ("optical_refraction", "wave_propagation", ("refract", "refracting", "bend", "bending", "scatter", "scattering", "disperse", "shimmer", "sparkle")),
    ("buildings_oscillate_laterally", "lateral_oscillation", ("sway", "swaying", "oscillat", "shake", "shaking", "tremor", "rocking", "rock back", "back and forth")),
    ("fault_rupture_slip", "sudden_slip", ("rupture", "snap", "slip", "give way", "fracture")),
    ("wave_propagation", "wave_propagation", ("travel", "race", "propagat", "radiat", "pushing and pulling", "shear", "shearing", "compression", "ripple", "rolling")),
    ("sensor_detection", "signal_recording", ("detect", "record", "measure", "pinpoint", "triangulat", "monitor", "alert", "broadcast")),
    ("evaporation_condensation", "vertical_transport", ("evaporat", "rise", "rising", "ascend", "condens", "precipitat", "fall", "rain", "cycle", "flow", "wind", "winds", "drift", "drifting", "float", "floating", "soak", "cool")),
    ("rotary_drilling", "rotation_and_progression", ("drill", "boring", "penetrat", "extract", "pump", "separat", "refine")),
    ("orbital_motion", "orbital_revolution", ("orbit", "orbiting", "free-fall", "angular momentum", "spin", "spinning", "gravity", "curve")),
    ("historical_construction", "progressive_reveal", ("build", "built", "survey", "carve", "pave", "march", "trade", "construct", "invent", "print", "forge")),
    ("electronic_switching", "particle_motion", ("switch", "conduct", "block", "dope", "doping", "logic", "binary", "charge")),
    ("biological_conversion", "particle_motion", ("absorb", "convert", "photosynthes", "split", "produce", "transport", "breathe", "circulat")),
    ("load_distribution", "deformation", ("carry", "support", "distribute", "tension", "compress", "suspend", "anchor")),
)

_INTENSITY_WORDS = {
    "violent": "violent",
    "violently": "violent",
    "massive": "high",
    "immense": "high",
    "rapid": "high",
    "rapidly": "high",
    "swift": "high",
    "gentle": "low",
    "slowly": "low",
    "quietly": "low",
    "subtle": "low",
}

_CAUSAL_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bbecause\b", "causes"),
    (r"\bcauses?\b|\btriggers?\b|\bleads? to\b|\bresults? in\b|\bforces?\b", "causes"),
    (r"\bafter\b|\bfollow(?:s|ing)?\b|\bmoments after\b|\bthen\b", "precedes"),
    (r"\bbeneath\b|\bunder(?:ground|neath)?\b|\binside\b|\bburied\b", "below"),
    (r"\babove\b|\bacross\b|\bover\b", "above"),
    (r"\binto\b|\bconverts? into\b|\bturns? into\b", "transforms_into"),
)


def _slugify(text: str, max_words: int = 4) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3]
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "over", "how", "why", "can", "are", "was", "were", "only", "very", "more", "than"}
    filtered = [w for w in words if w not in stop][:max_words]
    return "_".join(filtered) if filtered else "general_concept"


def _match_domain_rules(text: str, topic: str, pillar: str, ent_types: set[str]) -> tuple[str, str, str, str] | None:
    """Match canonical domain rules against a target string (topic-first, then full context)."""
    if any(k in text for k in ("earthquake", "seismic", "p-wave", "s-wave", "seismograph", "hypocenter", "epicenter")):
        spatial = "urban_valley" if ("urban_building" in ent_types or "valley" in ent_types) else (
            "seismic_observatory" if "seismograph" in ent_types else "subsurface_crust"
        )
        mode = "physical_mechanism" if "seismic_wave" in ent_types else "cinematic_illustration"
        return "geophysics", "seismology", spatial, mode

    if any(k in text for k in ("slab pull", "subduction", "spreading ridge", "tectonic plate", "bolt")):
        return "geophysics", "plate_tectonics", "oceanic_lithosphere", "physical_mechanism"

    if any(k in text for k in ("reservoir", "anticline", "porous", "caprock", "sandstone")):
        return "geology", "petroleum_reservoir", "subsurface_geological_cross_section", "scientific_diagram"

    if any(k in text for k in ("offshore", "fpso", "subsea", "drilling rig", "wellhead", "separator", "oil and gas")):
        return "energy", "offshore_oil_gas", "marine_industrial_platform", "industrial_process"

    if any(k in text for k in ("satellite", "orbit", "spacecraft", "angular momentum", "planet", "gravity")):
        return "space", "orbital_mechanics", "earth_orbital_space", "space_visualization"

    if any(k in text for k in ("water cycle", "evaporat", "condens", "watershed", "precipitation", "rainfall", "ocean water")):
        return "science", "hydrology", "ocean_atmosphere_watershed", "physical_mechanism"

    if pillar.lower() == "story" or any(k in text for k in ("watchmaker", "forgotten parcel", "original drama", "folklore", "moral parable", "cultural fable")):
        return "story", _slugify(topic, 2), "narrative_drama_stage", "story_narrative"

    if pillar.lower() == "psychology" or any(k in text for k in ("working memory", "prefrontal", "cognitive", "distraction", "deja vu", "déjà vu")):
        return "psychology", _slugify(topic, 2), "cognitive_neural_stage", "scientific_diagram"

    if pillar.lower() == "phenomena" or any(k in text for k in ("solar halo", "ice crystal", "cirrus", "mirage", "aurora", "bioluminescen")):
        return "phenomena", _slugify(topic, 2), "atmospheric_optical_stage", "physical_mechanism"

    if any(k in text for k in ("rome", "roman", "ancient", "medieval", "empire", "aqueduct", "silk road", "printing press", "gutenberg", "pyramid", "cathedral", "century", "history")) or pillar.lower() == "history":
        return "history", _slugify(topic, 2), "historical_environment", "historical_reconstruction"

    if any(k in text for k in ("semiconductor", "transistor", "mosfet", "silicon", "microchip", "wafer")):
        return "technology", "semiconductors", "microelectronic_chamber", "scientific_diagram"

    if any(k in text for k in ("bridge", "suspension", "truss", "arch", "engineering", "turbine", "engine", "battery")):
        return "engineering", _slugify(topic, 2), "structural_diagram", "physical_mechanism"

    if any(k in text for k in ("photosynthes", "chloroplast", "chlorophyll", "leaf", "plant", "cell", "dna", "enzyme", "neuron", "heart")):
        return "biology", _slugify(topic, 2), "biological_cross_section", "physical_mechanism"

    if any(k in text for k in ("volcano", "magma", "lava", "caldera", "eruption")):
        return "geology", "volcanology", "volcanic_cross_section", "physical_mechanism"

    return None


def _infer_domain_and_mode(
    topic: str,
    pillar: str,
    low_text: str,
    entities: list[SemanticEntity],
    episode_domain: str = "",
) -> tuple[str, str, str, str]:
    """Return (domain, subdomain, spatial_context, explanation_mode) with topic-first precedence."""
    ent_types = {e.canonical_type for e in entities}
    topic_low = str(topic or "").lower().strip()
    if topic_low:
        topic_hit = _match_domain_rules(topic_low, topic, pillar, ent_types)
        if topic_hit is not None:
            return topic_hit

    combined = f"{topic_low} {low_text}".strip()
    comb_hit = _match_domain_rules(combined, topic, pillar, ent_types)
    if comb_hit is not None:
        if episode_domain and comb_hit[0] != episode_domain:
            # Keep episode domain coherent unless explicit topic match demanded otherwise
            return episode_domain, _slugify(topic, 2), comb_hit[2], comb_hit[3]
        return comb_hit

    dom = episode_domain or pillar.lower().strip() or "science"
    return dom, _slugify(topic, 2), "general_explanatory_stage", "scientific_diagram"


def _derive_specific_concept(domain: str, entities: list[SemanticEntity], actions: list[str], clause: str) -> str:
    ent_set = {e.canonical_type for e in entities}
    act_set = set(actions)
    low = clause.lower()

    if domain == "geophysics":
        if "buildings_oscillate_laterally" in act_set and ("urban_building" in ent_set or "building" in low or "valley" in low):
            return "earthquake_induced_building_oscillation"
        if "fault_rupture_slip" in act_set:
            return "tectonic_fault_elastic_rupture"
        if "p-wave" in low or "s-wave" in low or "compression" in low or "shear" in low:
            return "seismic_p_and_s_wave_propagation"
        if "seismograph" in ent_set or "borehole" in low or "station" in low:
            return "seismic_station_wave_detection"
        if "early_warning_alert" in ent_set or "alert" in low or "warn" in low:
            return "earthquake_early_warning_alert"
        if "surface" in low and ("roll" in low or "rayleigh" in low or "wave" in low):
            return "seismic_surface_ground_roll"

    if domain == "energy" and "rotary_drilling" in act_set:
        return "offshore_rotary_drilling_process"
    if domain == "geology" and "petroleum_reservoir" in ent_set:
        return "subsurface_petroleum_reservoir_trap"
    if domain == "space" and "orbital_motion" in act_set:
        return "satellite_orbital_velocity_balance"
    if domain == "science" and "evaporation_condensation" in act_set:
        return "hydrologic_cycle_phase_transport"
    if domain == "biology" and ("photosynthes" in low or "chloroplast" in low or "sunlight" in low):
        return "photosynthesis_light_energy_conversion"
    if domain == "history":
        return f"historical_{_slugify(clause, 3)}"
    if domain == "story":
        return f"story_{_slugify(clause, 3)}"
    if domain == "psychology":
        return f"cognitive_{_slugify(clause, 3)}"
    if domain == "phenomena":
        return f"phenomena_{_slugify(clause, 3)}"

    # Generic domain-independent synthesis from primary entity + action or clause
    if entities and actions:
        return f"{entities[0].canonical_type}_{actions[0]}"
    return _slugify(clause, 4)


# Synonym normalization for passive voice, metaphors, and unfamiliar technical phrasings
_SYNONYM_MAP: tuple[tuple[str, str], ...] = (
    (r"\b(?:are|were|is|get|gets|being)\s+shaken\b", "shaking"),
    (r"\b(?:are|were|is|get|gets|being)\s+swayed\b", "swaying"),
    (r"\b(?:are|were|is|get|gets|being)\s+split\b", "splits"),
    (r"\b(?:are|were|is|get|gets|being)\s+converted\b", "converts"),
    (r"\b(?:are|were|is|get|gets|being)\s+carried\b", "carry"),
    (r"\b(?:are|were|is|get|gets|being)\s+trapped\b", "trapped"),
    (r"\b(?:are|were|is|get|gets|being)\s+compressed\b", "compression"),
    (r"\b(?:are|were|is|get|gets|being)\s+sheared\b", "shearing"),
    (r"\b(?:are|were|is|get|gets|being)\s+pulled\b", "gravity"),
    (r"\bsolar\s+energy\b|\blight\s+energy\b|\bphotons?\b", "sunlight"),
    (r"\bthylakoids?\b|\bstroma\b|\bgrana\b|\bmesophyll\b", "chloroplast"),
    (r"\bsugar\b|\bcarbohydrates?\b|\bchemical\s+energy\b|\batp\b", "glucose"),
    (r"\bco2\b", "carbon dioxide"),
    (r"\bh2o\b", "water"),
    (r"\bskyscrapers?\b|\bhigh-?rises?\b", "buildings"),
    (r"\bsteel\s+cables?\b|\bsuspender\s+rods?\b|\bbridge\s+deck\b", "suspension cable deck"),
    (r"\bcivil\s+engineering\b|\bload\s+path\b|\banchorage\b", "tension compression anchor"),
    (r"\blike\s+a\s+spring\b|\belastic\s+spring\b", "elastic strain"),
    (r"\bcosmic\s+dance\b|\bfalling\s+around\s+earth\b", "orbital free-fall"),
    (r"\bsolar\s+factory\b|\bgreen\s+engine\b", "chloroplast photosynthesis"),
    # Figurative idioms that must never hijack scientific domains (e.g. "at the heart of every bridge")
    (r"\bat\s+the\s+heart\s+of\b", "at the core of"),
    (r"\bheart\s+of\s+(?:the|every|each|a|this)\b", "core of the"),
    (r"\bbackbone\s+of\b", "main support of"),
    (r"\blifeblood\s+of\b", "essential flow of"),
)


def _normalize_for_semantics(text: str) -> str:
    """Normalize passive voice, technical synonyms, and common explanatory metaphors."""
    low = str(text or "").lower().strip()
    for pat, repl in _SYNONYM_MAP:
        low = re.sub(pat, repl, low)
    return low


def analyze_narration_segment(
    narration: str,
    topic: str = "",
    pillar: str = "science",
    segment_id: str = "S01_01",
    start_time: float = 0.0,
    end_time: float = 3.5,
    caption: str | None = None,
    local_assistant: Any = None,
    parent_narration: str = "",
    episode_domain: str = "",
) -> NarrativeSegmentAlignment:
    """Extract a validated SemanticConcept and NarrativeSegmentAlignment from a narration segment.

    Supports parent-scene semantic context inheritance so short sub-shot clauses
    (e.g. 'chemical fuel?' or 'across the valley floor') retain their parent scene's
    subject entities and actions instead of dropping to low-confidence neutral cards.
    """
    text = str(narration or "").strip()
    low = _normalize_for_semantics(text)
    parent_low = _normalize_for_semantics(parent_narration) if parent_narration else ""
    cap = str(caption if caption is not None else text).strip()

    # Domain-first pre-inference so ambiguous terms ('compression', 'towers', 'convert', 'heart')
    # resolve to the episode's actual domain instead of leaking off-domain entities/actions.
    pre_domain, _pre_sub, _pre_sp, _pre_mode = _infer_domain_and_mode(
        topic, pillar, f"{low} {parent_low}", [], episode_domain=episode_domain
    )

    # Domain affinity guards for ambiguous lexical triggers
    _ENTITY_DOMAIN_GUARD: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
        # entity: (preferred_domains, explicit_override_terms_always_allowed)
        "seismic_wave": (("geophysics", "geology"), ("p-wave", "s-wave", "p-waves", "s-waves", "seismic", "rayleigh", "earthquake")),
        "tectonic_fault": (("geophysics", "geology"), ("fault", "tectonic", "hypocenter", "epicenter", "subduction")),
        "historical_road": (("history",), ("roman", "rome", "via appia", "aqueduct", "groma", "medieval", "ancient")),
        "urban_building": (("geophysics", "science", "history"), ("building", "buildings", "skyscraper", "skyline", "city")),
        "biological_cell": (("biology", "medicine"), ("photosynthesis", "chloroplast", "chlorophyll", "glucose", "dna", "enzyme", "neuron")),
        "offshore_platform": (("energy",), ("offshore", "fpso", "subsea", "wellhead", "drilling rig")),
        "drilling_equipment": (("energy", "geology"), ("drill", "drilling", "drill bit", "wellhead")),
    }
    _ACTION_DOMAIN_GUARD: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
        "historical_construction": (("history",), ("roman", "ancient", "medieval", "via appia")),
        "wave_propagation": (("geophysics", "science", "physics"), ("p-wave", "s-wave", "seismic", "rayleigh", "wavelength")),
        "evaporation_condensation": (("science", "geology"), ("evaporat", "condens", "precipitat", "rainfall", "cloud")),
        "biological_conversion": (("biology",), ("photosynthes", "chloroplast", "glucose", "enzyme", "cell")),
        "load_distribution": (("engineering", "energy"), ("suspension", "truss", "bridge", "beam", "anchorage", "load path", "span", "cable")),
        "rotary_drilling": (("energy", "geology"), ("drill", "drilling", "boring", "wellhead")),
        "electronic_switching": (("technology", "electronics"), ("transistor", "mosfet", "semiconductor", "microchip", "circuit", "binary", "logic")),
    }

    def _entity_allowed(canon: str, hits: list[str]) -> bool:
        if canon not in _ENTITY_DOMAIN_GUARD:
            return True
        pref_doms, overrides = _ENTITY_DOMAIN_GUARD[canon]
        if pre_domain in pref_doms:
            return True
        return any(h in overrides for h in hits)

    def _action_allowed(act: str, hits: list[str]) -> bool:
        if act not in _ACTION_DOMAIN_GUARD:
            return True
        pref_doms, overrides = _ACTION_DOMAIN_GUARD[act]
        if pre_domain in pref_doms:
            return True
        return any(h in overrides for h in hits)

    entities: list[SemanticEntity] = []
    evidence: list[str] = []
    seen_ent: set[str] = set()
    for canon, kind, role, triggers in _ENTITY_LEXICON:
        hits = [
            tr for tr in triggers
            if (re.search(rf"\b{re.escape(tr)}\b", low) if len(tr) <= 5 and " " not in tr else (tr in low))
        ]
        if hits and canon not in seen_ent and _entity_allowed(canon, hits):
            seen_ent.add(canon)
            entities.append(SemanticEntity(name=hits[0], canonical_type=canon, kind=kind, role=role))
            evidence.extend(hits[:2])

    action_hits_with_pos: list[tuple[int, str, str, list[str]]] = []
    for act, motion_type, triggers in _ACTION_LEXICON:
        hits = [tr for tr in triggers if tr in low]
        if hits and _action_allowed(act, hits):
            first_pos = min(low.find(h) for h in hits if low.find(h) >= 0)
            action_hits_with_pos.append((first_pos, act, motion_type, hits))
    # Order actions by narrative appearance so the leading clause's action is primary!
    action_hits_with_pos.sort(key=lambda item: item[0])
    actions: list[str] = []
    motion_props: list[str] = []
    for _pos, act, motion_type, hits in action_hits_with_pos:
        actions.append(act)
        motion_props.append(motion_type)
        evidence.extend(hits[:2])

    # Parent-scene context inheritance for grammatically incomplete sub-shot clauses
    inherited_from_parent = False
    if parent_low and (not entities or not actions):
        if not entities:
            for canon, kind, role, triggers in _ENTITY_LEXICON:
                p_hits = [
                    tr for tr in triggers
                    if (re.search(rf"\b{re.escape(tr)}\b", parent_low) if len(tr) <= 5 and " " not in tr else (tr in parent_low))
                ]
                if p_hits and canon not in seen_ent and _entity_allowed(canon, p_hits):
                    seen_ent.add(canon)
                    entities.append(SemanticEntity(name=p_hits[0], canonical_type=canon, kind=kind, role=role, properties={"inherited_from_parent": True}))
                    evidence.append(f"parent:{p_hits[0]}")
                    inherited_from_parent = True
                    if len(entities) >= 2:
                        break
        if not actions or any(w in low for w in ("before", "after", "while", "until")):
            for act, motion_type, triggers in _ACTION_LEXICON:
                p_hits = [tr for tr in triggers if tr in parent_low]
                if p_hits and _action_allowed(act, p_hits) and act not in actions:
                    # Parent clause action takes primary precedence on subordinate temporal clauses
                    if any(w in low for w in ("before", "after", "while", "until")):
                        actions.insert(0, act)
                        motion_props.insert(0, motion_type)
                    else:
                        actions.append(act)
                        motion_props.append(motion_type)
                    evidence.append(f"parent:{p_hits[0]}")
                    inherited_from_parent = True
                    break

    # Open-domain entity extraction when lexicon has zero hits: extract salient nouns/phrases
    if not entities and text:
        salient = _slugify(text, 2)
        entities.append(
            SemanticEntity(
                name=salient.replace("_", " "),
                canonical_type=salient,
                kind="abstract_concept",
                role="primary",
            )
        )

    domain, subdomain, spatial_ctx, expl_mode = _infer_domain_and_mode(
        topic, pillar, low, entities, episode_domain=episode_domain
    )
    specific = _derive_specific_concept(domain, entities, actions, text)

    # Properties (motion, intensity, scale)
    props: dict[str, Any] = {}
    if motion_props:
        props["motion"] = motion_props[0]
    for w, lvl in _INTENSITY_WORDS.items():
        if re.search(rf"\b{re.escape(w)}\b", low):
            props["intensity"] = lvl
            break
    if any(k in low for k in ("microscop", "particle", "atom", "cell", "pore", "chloroplast", "electron")):
        props["scale"] = "micro"
    elif any(k in low for k in ("global", "earth", "planet", "orbit", "empire", "valley", "skyline", "ocean")):
        props["scale"] = "macro"
    else:
        props["scale"] = "meso"

    # Temporal context (word-boundary safe so 'balances' does not match 'ce')
    temporal_ctx = "historical" if domain == "history" else "present"
    if any(re.search(rf"\b{re.escape(k)}\b", low) for k in ("ancient", "roman", "century", "medieval", "1440", "bce", "ce")):
        temporal_ctx = "historical"

    # Causal / spatial relationships
    causal_relations: list[CausalRelation] = []
    for pat, rel in _CAUSAL_PATTERNS:
        m = re.search(pat, low)
        if m:
            src = entities[0].canonical_type if entities else specific
            tgt = entities[1].canonical_type if len(entities) > 1 else (actions[0] if actions else spatial_ctx)
            causal_relations.append(CausalRelation(source=src, relation=rel, target=tgt, evidence=m.group(0)))

    # Confidence estimation (honest, non-inflated)
    lex_hits = len(evidence)
    if lex_hits >= 3 and actions:
        conf = min(0.96, 0.72 + 0.05 * min(5, lex_hits))
    elif lex_hits >= 1:
        conf = 0.58 + 0.06 * min(3, lex_hits)
    elif domain == "story" and len(text.split()) >= 4:
        conf = 0.64
    elif len(text.split()) >= 4:
        conf = 0.42
    else:
        conf = 0.25

    uncertain = conf < 0.55
    hierarchy = ConceptHierarchy(
        domain=domain,
        subdomain=subdomain,
        phenomenon=actions[0] if actions else subdomain,
        specific_concept=specific,
        kind="historical_period" if domain == "history" else ("process" if actions else "concept"),
    )

    primary_action = actions[0] if actions else "progressive_reveal"
    ent_summary = ", ".join(e.canonical_type for e in entities[:3]) or "subject"
    intended_expl = f"Show {ent_summary} demonstrating {primary_action.replace('_', ' ')} in {spatial_ctx.replace('_', ' ')}"

    concept = SemanticConcept(
        concept=specific,
        hierarchy=hierarchy,
        entities=entities,
        actions=actions,
        processes=list(motion_props),
        properties=props,
        spatial_context=spatial_ctx,
        temporal_context=temporal_ctx,
        causal_relations=causal_relations,
        visual_priority="high" if conf >= 0.7 else "medium",
        explanation_mode=expl_mode,
        confidence=conf,
        source_segment=segment_id,
        evidence=sorted(set(evidence)),
        intended_visual_explanation=intended_expl,
        uncertain=uncertain,
        epistemic_status="uncertain" if uncertain else "source_supported",
    )

    return NarrativeSegmentAlignment(
        segment_id=segment_id,
        narration=text,
        start_time=float(start_time),
        end_time=float(end_time),
        caption=cap,
        primary_concept=concept,
        supporting_concepts=[e.canonical_type for e in entities[1:4]],
        intended_visual_action=primary_action,
        animation_requirements=list(motion_props) or ["progressive_reveal"],
        confidence=conf,
        semantic_status="pending",
        human_review_required=uncertain,
    )


def analyze_episode_semantics(
    episode: dict[str, Any],
    shots: list[dict[str, Any]] | None = None,
) -> EpisodeSemanticPlan:
    """Analyze all narration segments of an episode into a validated EpisodeSemanticPlan."""
    topic = str(episode.get("topic") or "").strip()
    pillar = str(episode.get("pillar") or "science").strip()
    ep_domain, _ep_sub, _ep_sp, _ep_mode = _infer_domain_and_mode(topic, pillar, "", [])

    segments: list[NarrativeSegmentAlignment] = []
    scenes_by_num = {
        int(sc.get("scene_number") or (idx + 1)): str(sc.get("narration") or "")
        for idx, sc in enumerate(episode.get("scenes") or [])
        if isinstance(sc, dict)
    }
    if shots:
        for i, sh in enumerate(shots):
            sid = str(sh.get("shot_id") or f"S{i + 1:02d}")
            t0 = float(sh.get("start_seconds") or 0.0)
            dur = float(sh.get("duration_seconds") or 3.2)
            narr = str(sh.get("narration_segment") or sh.get("caption_text") or "")
            p_num = int(sh.get("parent_scene_number") or sh.get("scene_number") or 0)
            parent_narr = scenes_by_num.get(p_num, "")
            seg = analyze_narration_segment(
                narration=narr,
                topic=topic,
                pillar=pillar,
                segment_id=sid,
                start_time=t0,
                end_time=t0 + dur,
                caption=narr,
                parent_narration=parent_narr,
                episode_domain=ep_domain,
            )
            segments.append(seg)
    else:
        cursor = 0.0
        for s_idx, sc in enumerate(episode.get("scenes") or []):
            dur = float((sc.get("timing") or {}).get("duration_seconds") or sc.get("duration_estimate_seconds") or 13.0)
            narr = str(sc.get("narration") or "")
            seg = analyze_narration_segment(
                narration=narr,
                topic=topic,
                pillar=pillar,
                segment_id=f"S{s_idx + 1:02d}_01",
                start_time=cursor,
                end_time=cursor + dur,
                caption=narr,
                episode_domain=ep_domain,
            )
            segments.append(seg)
            cursor += dur

    overall_conf = sum(s.confidence for s in segments) / max(1, len(segments))
    inferred_domain = ep_domain or (segments[0].primary_concept.hierarchy.domain if segments else (pillar.lower() or "science"))
    progression = [s.primary_concept.concept for s in segments]
    needs_review = any(s.human_review_required for s in segments) or overall_conf < 0.60

    return EpisodeSemanticPlan(
        topic=topic,
        pillar=pillar,
        inferred_domain=inferred_domain,
        segments=segments,
        concept_progression=progression,
        overall_confidence=overall_conf,
        human_review_required=needs_review,
    )
