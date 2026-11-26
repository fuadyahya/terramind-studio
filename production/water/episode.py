"""Dynamic episode contract: production-pipeline artifacts -> renderer input.

The Water v1.0.0 renderer consumed a fixed ``story.json`` and five bundled
voice takes. This module builds the same shape from *generated* episode data:

    topic          <- the user's requested topic (locked by the pipeline)
    source         <- research provenance (verified URL when available,
                      otherwise an explicit human-review note)
    research       <- one-line research summary carried into qa.json
    scenes         <- Creative Director storyboard scenes, presented through
                      deterministic title/subtitle/tag derivation; the
                      narration_segment is carried VERBATIM (never rewritten)
    takes          <- one measured voice file per scene (TTS backend output)

All derivation is structural (no new LLM calls, no invented creative text):
narration is preserved exactly as written by the Scriptwriter and split by
the Creative Director.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

# Deterministic stopword list for tag derivation (kept small on purpose:
# tags only label the scene, they never replace narration).
_STOPWORDS = frozenset("""
a an and are around as at be because been before being below between both but
by can cannot could did do does doing down during each even ever every few for
from further gets getting go goes going had has have having he her here hers
him his how however i if in into is it its itself just keep keeps like made
make makes many may might more most much must my never no nor not now of on
once one only or other our ours out over own really same shall she should show
shows since so some still such take than that the their theirs them themselves
then there these they thing things think this those through to too toward
towards under until up very was way we well were what when where which while
who whom why will with would you your yours always anything everything nothing
something sometimes everywhere somewhere anywhere anyone everyone someone
nobody somebody anybody myself yourself themselves itself
we'll it's don't doesn't isn't aren't won't can't that's there's here's let's
i'm you're they're we're what's who's how's where's he's she's wasn't weren't
hasn't haven't couldn't shouldn't wouldn't didn't doesn't
""".split())

# Public alias: the creative validator reuses this list so "subject continuity"
# is judged on content words, never on stopwords shared by every sentence.
STOPWORDS = _STOPWORDS

_SERIES_BY_PILLAR = {
    "space": ("SPACE STUDIES", "COSMOS & ASTRONOMY"),
    "science": ("SCIENCE STUDIES", "NATURAL SCIENCE"),
    "history": ("HISTORY STUDIES", "CIVILIZATION"),
    "technology": ("TECHNOLOGY STUDIES", "ENGINEERING"),
    "psychology": ("PSYCHOLOGY STUDIES", "MIND & BEHAVIOUR"),
    "phenomena": ("PHENOMENA STUDIES", "OBSERVED PHENOMENA"),
    "story": ("STORY CHRONICLES", "NARRATIVE & DRAMA"),
}

# TerraMind V2.1 dimension 8 (art direction) requires an *episode-specific*
# identity, not one label for every topic. When the resolved pillar is the
# broad "science" bucket, the plate's series/domain labels are specialised
# from the topic's own subject, so an ocean episode does not carry the same
# "NATURAL SCIENCE" footer as an astronomy episode. Keyword table only — the
# topic text is never rewritten and no creative text is invented here.
_TOPIC_DOMAINS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("ENERGY STUDIES", "PETROLEUM & OFFSHORE", (
        "offshore", "petroleum", "crude oil", "oil and gas", "natural gas",
        "drilling rig", "fpso", "subsea", "reservoir", "wellhead", "separator",
        "pipeline", "hydrocarbon", "oilfield",
    )),
    ("SPACE STUDIES", "ASTRONOMY", (
        "space", "star", "planet", "galaxy", "cosmos", "universe",
        "black hole", "astronaut", "rocket", "nebula", "comet", "asteroid",
        "orbit", "satellite", "telescope", "milky way", "night sky", "moon",
        "mars", "eclipse", "gravity", "vacuum", "astronomy",
    )),
    ("SCIENCE STUDIES", "OCEANOGRAPHY", (
        "ocean", "sea", "marine", "tide", "reef", "current", "abyss",
        "whale", "turtle", "coral", "coast", "wave", "seafloor", "plankton",
    )),
    ("SCIENCE STUDIES", "CLIMATE SCIENCE", (
        "climate", "weather", "storm", "hurricane", "monsoon", "drought",
        "glacier", "atmosphere", "warming", "carbon", "ice age", "rainfall",
    )),
    ("SCIENCE STUDIES", "LIFE SCIENCE", (
        "life", "cell", "dna", "evolution", "species", "brain", "body",
        "gene", "bacteria", "microbe", "ecosystem", "photosynthesis",
        "animal", "plant", "forest", "insect", "bird", "fish",
    )),
    ("SCIENCE STUDIES", "GEOLOGY", (
        "earthquake", "volcano", "tectonic", "rock", "fossil", "mountain",
        "canyon", "crust", "mantle", "mineral", "sediment", "erosion",
        "cave", "strata", "continent",
    )),
    ("SCIENCE STUDIES", "PHYSICS", (
        "physics", "light", "sound", "energy", "electricity", "magnet",
        "quantum", "particle", "atom", "force", "motion", "heat", "thermal",
        "radiation", "superconduct",
    )),
    ("SCIENCE STUDIES", "CHEMISTRY", (
        "chemistry", "molecule", "chemical", "reaction", "element", "acid",
        "compound", "polymer", "catalyst", "solution",
    )),
)


# History is as broad as the science bucket: one "CIVILIZATION" footer for the
# printing press, the Silk Road and the fall of Rome would fail V2.1 dimension 8
# (art direction) on "episode-specific identity", so history plates are
# specialised from the topic's own subject. Keyword table only — the topic text
# is never rewritten and no creative copy is invented here.
_HISTORY_DOMAINS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("PRINT & KNOWLEDGE", (
        "printing press", "gutenberg", "movable type", "manuscript", "scribe",
        "alphabet", "writing system", "library", "alexandria", "rosetta",
        "hieroglyph", "cuneiform", "book", "encyclop", "knowledge",
    )),
    ("TRADE & EXCHANGE", (
        "silk road", "trade route", "trade", "barter", "coinage", "coin",
        "currency", "money", "merchant", "market", "spice", "caravan",
    )),
    ("EXPLORATION & CONTACT", (
        "exploration", "explorer", "voyage", "age of discovery", "coloniz",
        "colonial", "conquest", "new world", "expedition", "navigation",
        "compass", "cartograph", "mapmaker",
    )),
    ("IDEAS & CULTURE", (
        "renaissance", "enlightenment", "reformation", "humanism",
        "philosophy", "scientific revolution", "industrial revolution",
        "culture", "religio", "church", "monastery", "scholar",
    )),
    ("ANCIENT WORLD", (
        "ancient", "rome", "roman", "egypt", "greek", "pyramid", "pharaoh",
        "mesopotamia", "babylon", "sumer", "antiquity", "aztec", "maya",
        "inca", "dynasty", "archaeolog", "ruin", "stone age", "bronze age",
        "iron age", "neolithic",
    )),
    ("WAR & POWER", (
        "war", "battle", "siege", "empire", "kingdom", "revolution", "treaty",
        "monarchy", "feudal", "viking", "knight", "castle", "ottoman",
        "byzantine", "conquer", "rebellion", "independence",
    )),
)

# Pillars whose plate identity is specialised from the topic instead of using a
# single pillar-wide label.
_SPECIALISED_PILLARS = ("science", "history")


def resolve_identity(pillar: str, topic: str) -> tuple[str, str]:
    """Episode-specific ``(series_label, domain)`` for the rendered plates."""
    key = str(pillar or "science").lower()
    series, domain = _SERIES_BY_PILLAR.get(key, _SERIES_BY_PILLAR["science"])
    text = str(topic or "").lower()
    if key not in _SERIES_BY_PILLAR or key == "science":
        for label_series, label_domain, keywords in _TOPIC_DOMAINS:
            if any(keyword in text for keyword in keywords):
                return label_series, label_domain
    if key == "history":
        for label_domain, keywords in _HISTORY_DOMAINS:
            if any(keyword in text for keyword in keywords):
                return series, label_domain
    return series, domain


def _words(text: str) -> list[str]:
    return [w for w in "".join(
        c if c.isalnum() or c in " -'" else " " for c in str(text)
    ).split() if w]


def derive_title(narration_segment: str) -> str:
    """First-sentence fragment of the scene narration, <= 4 words."""
    text = str(narration_segment).strip()
    if not text:
        return "Untitled scene"
    sentence = text
    for stop in ".!?":
        if stop in sentence:
            sentence = sentence.split(stop)[0]
            break
    words = _words(sentence)
    if not words:
        words = _words(text)
    fragment = " ".join(words[:4]).strip(" ,;:")
    if len(words) > 4:
        fragment += "…"
    return fragment[:60] or "Untitled scene"


def derive_subtitle(visual_description: str) -> str:
    """First clause of the scene's visual description, <= 6 words, stripped of style meta-phrases."""
    import re
    text = str(visual_description).strip()
    if not text:
        return ""
    # Strip leaked prompt style boilerplate so on-screen subtitles show concrete subject matter.
    text = re.sub(
        r"\b(?:in\s+a\s+)?stylized\s+3d(?:\s+cartoon)?(?:\s+style)?\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b3d\s+cartoon(?:\s+style)?\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,;:-")
    if not text:
        text = str(visual_description).strip()
    clause = text.split(".")[0].split(",")[0]
    words = _words(clause)
    if not words:
        words = _words(text)
    subtitle = " ".join(words[:6]).strip(" ,;:")
    if len(words) > 6:
        subtitle += "…"
    return subtitle[:80]


def derive_tag(narration_segment: str, visual_description: str, fallback: str) -> str:
    """Most salient content word shared by narration and visuals."""
    narration_words = [w.lower() for w in _words(narration_segment)]
    visual_words = [w.lower() for w in _words(visual_description)]
    topic_singles = {
        w.lower() for w in _words(fallback or "")
        if len(w) >= 4 and w.lower() not in _STOPWORDS
    }

    def _canon(word: str) -> str:
        # Fold regular plural forms of the episode's own subject word
        # (e.g. "mirages" -> "mirage") so plate tags stay consistent.
        if word.endswith("s") and word[:-1] in topic_singles:
            return word[:-1]
        if word.endswith("es") and word[:-2] in topic_singles:
            return word[:-2]
        return word

    counts: dict[str, int] = {}
    for raw in narration_words:
        word = _canon(raw)
        if len(word) >= 4 and word not in _STOPWORDS:
            counts[word] = counts.get(word, 0) + (6 if word in topic_singles else 2)
    for raw in visual_words:
        word = _canon(raw)
        if len(word) >= 4 and word not in _STOPWORDS:
            counts[word] = counts.get(word, 0) + (7 if word in topic_singles else 3)
    if not counts:
        return str(fallback or "Field note")
    best = max(sorted(counts), key=counts.get)
    return best.capitalize()[:40]


def resolve_source(research: dict[str, Any], fact_check: dict[str, Any]) -> str:
    """Provenance line for qa.json — never claims verification that didn't happen."""
    if isinstance(research, dict):
        for claim in research.get("key_claims") or []:
            if not isinstance(claim, dict):
                continue
            url = str(claim.get("source_url") or "").strip()
            status = str(claim.get("verification_status") or "").upper()
            if url and status in {"VERIFIED", "EVIDENCE_BACKED"}:
                return url
        for source in research.get("scholarly_sources") or []:
            if not isinstance(source, dict):
                continue
            url = str(source.get("url") or source.get("source_url") or "").strip()
            coverage = str(source.get("coverage") or "").upper()
            if url and coverage == "COVERED":
                return url
    verdict = str((fact_check or {}).get("verdict", "")).upper()
    note = (
        "Agent research brief; no independently verified source URL. "
        f"Fact-check verdict: {verdict or 'UNKNOWN'}; human source review required."
    )
    return note


def _narrative_purpose(index: int, total: int) -> str:
    """Deterministic narrative role by scene position."""
    if index == 1:
        return "hook"
    if index == total:
        return "resolution"
    roles = ("setup", "mechanism", "evidence", "implication")
    return roles[min(index - 2, len(roles) - 1)]


def _default_camera(index: int, total: int) -> str:
    if index == 1:
        return "wide establishing push-in"
    if index == total:
        return "slow crane pull-back resolve"
    return "medium analytical tracking push"


def _extract_clauses(narration: str) -> list[str]:
    """Split scene narration into spoken clauses for timed visual overlays."""
    import re
    raw = [c.strip() for c in re.split(r"(?<=[.!?;])\s+", str(narration or "").strip()) if c.strip()]
    clauses: list[str] = []
    for sent in raw:
        words = sent.split()
        if len(words) <= 10:
            clauses.append(sent)
        else:
            # Split long sentences near midpoint on comma or word boundary
            mid = len(words) // 2
            clauses.append(" ".join(words[:mid]))
            clauses.append(" ".join(words[mid:]))
    return clauses or ([str(narration).strip()] if str(narration).strip() else [])


def _emphasis_keywords(narration: str, visual: str, limit: int = 3) -> list[str]:
    counts: dict[str, int] = {}
    for w in _words(narration):
        lw = w.lower()
        if len(lw) >= 4 and lw not in _STOPWORDS:
            counts[lw] = counts.get(lw, 0) + 2
    for w in _words(visual):
        lw = w.lower()
        if len(lw) >= 4 and lw not in _STOPWORDS:
            counts[lw] = counts.get(lw, 0) + 3
    ranked = sorted(counts.keys(), key=lambda k: (-counts[k], k))
    return [w.upper() for w in ranked[:limit]]


def _accent_3d_for_motif(motif: str) -> str:
    return {
        "sky": "low_poly_planet_orbit",
        "air": "low_poly_wave_lattice",
        "water": "isometric_hydro_prism",
        "heat": "low_poly_thermal_cone",
        "earth": "isometric_strata_block",
        "life": "low_poly_cell_polyhedron",
        "human": "isometric_monolith_column",
        "mind": "low_poly_neural_polytope",
        "machine": "isometric_chip_block",
        "abstract": "low_poly_octahedron",
    }.get(motif, "low_poly_octahedron")


# ---------------------------------------------------------------------------
# Adaptive Color Palette System (Rich Illustrated Cartoon Explainer)
# ---------------------------------------------------------------------------

TERRAMIND_BRAND_PALETTE: dict[str, str] = {
    "name": "terramind_motion_navy",
    "bg_top": "#070E20",
    "bg_bot": "#101E3A",
    "surface": "#16294D",
    "grid": "#213B6B",
    "primary": "#22D3EE",
    "secondary": "#F5B942",
    "accent": "#9D7BFF",
    "purple": "#9D7BFF",
    "gold": "#F5B942",
    "muted": "#8FA8CC",
    "ink": "#F8FAFC",
    "lighting_mood": "space_cosmos",
}

TOPIC_PALETTES: dict[str, dict[str, str]] = {
    "terramind_motion_navy": dict(TERRAMIND_BRAND_PALETTE),
    "offshore_oil_gas": {
        "name": "offshore_oil_gas",
        "bg_top": "#163663",      # Rich Offshore Azure Sky
        "bg_bot": "#0C3D66",      # Deep Ocean Water
        "surface": "#1B5583",     # Marine Slate Blue
        "grid": "#2C73A8",
        "primary": "#38BDF8",     # Bright Cyan Water / Sky Highlight
        "secondary": "#F97316",   # Industrial Safety Orange
        "accent": "#FACC15",      # Hi-Vis Jacket & Helmet Gold
        "purple": "#60A5FA",
        "gold": "#F59E0B",
        "muted": "#93C5FD",
        "ink": "#F8FAFC",
        "lighting_mood": "offshore_daylight",
    },
    "petroleum_geology": {
        "name": "petroleum_geology",
        "bg_top": "#183B69",      # Clean Sky over Surface Rig
        "bg_bot": "#2B2118",      # Earth Brown Subsurface
        "surface": "#8B6239",     # Sedimentary Sandstone
        "grid": "#C7964E",
        "primary": "#F59E0B",     # Hydrocarbon Amber
        "secondary": "#F97316",   # Sandstone Accent
        "accent": "#38BDF8",      # Aquifer Water Blue
        "purple": "#A855F7",
        "gold": "#FDE047",        # Gas Cap Gold
        "muted": "#D6B78A",
        "ink": "#F8FAFC",
        "lighting_mood": "geology_warm",
    },
    "space_cosmos": {
        "name": "space_cosmos",
        "bg_top": "#070F26",
        "bg_bot": "#132248",
        "surface": "#1B2F5E",
        "grid": "#284582",
        "primary": "#22D3EE",
        "secondary": "#F5B942",
        "accent": "#9D7BFF",
        "purple": "#9D7BFF",
        "gold": "#F5B942",
        "muted": "#94B3E0",
        "ink": "#F8FAFC",
        "lighting_mood": "space_cosmos",
    },
    "biology_organic": {
        "name": "biology_organic",
        "bg_top": "#0F3132",
        "bg_bot": "#154D45",
        "surface": "#1F6E5B",
        "grid": "#2E8C73",
        "primary": "#34D399",
        "secondary": "#F5B942",
        "accent": "#2DD4BF",
        "purple": "#A78BFA",
        "gold": "#FDE047",
        "muted": "#9AE6B4",
        "ink": "#F8FAFC",
        "lighting_mood": "daylight_crisp",
    },
    "semiconductor_cyan": {
        "name": "semiconductor_cyan",
        "bg_top": "#0E1D33",
        "bg_bot": "#162E4E",
        "surface": "#1F426E",
        "grid": "#2B5B94",
        "primary": "#22D3EE",
        "secondary": "#F5B942",
        "accent": "#9D7BFF",
        "purple": "#9D7BFF",
        "gold": "#F5B942",
        "muted": "#8AAEC9",
        "ink": "#F8FAFC",
        "lighting_mood": "lab_cyan_glow",
    },
    "warm_historical": {
        "name": "warm_historical",
        "bg_top": "#2E2219",
        "bg_bot": "#4A3525",
        "surface": "#6D4F37",
        "grid": "#8D6A4A",
        "primary": "#F59E0B",
        "secondary": "#FDE047",
        "accent": "#E07A5F",
        "purple": "#D97706",
        "gold": "#F5B942",
        "muted": "#D6C0A6",
        "ink": "#F8FAFC",
        "lighting_mood": "golden_hour_warm",
    },
    "dream_indigo": {
        "name": "dream_indigo",
        "bg_top": "#121738",
        "bg_bot": "#212B5E",
        "surface": "#2D3C7A",
        "grid": "#3E529E",
        "primary": "#38D9E8",
        "secondary": "#F5B942",
        "accent": "#A78BFA",
        "purple": "#A78BFA",
        "gold": "#F5B942",
        "muted": "#A9BBE0",
        "ink": "#F8FAFC",
        "lighting_mood": "twilight_cool",
    },
    "atmospheric_sky": {
        "name": "atmospheric_sky",
        "bg_top": "#15325C",
        "bg_bot": "#22538F",
        "surface": "#2E6DB3",
        "grid": "#438AD1",
        "primary": "#38BDF8",
        "secondary": "#F5B942",
        "accent": "#9D7BFF",
        "purple": "#9D7BFF",
        "gold": "#F5B942",
        "muted": "#A7CEEE",
        "ink": "#F8FAFC",
        "lighting_mood": "daylight_crisp",
    },
    "desert_mirage": {
        "name": "desert_mirage",
        "bg_top": "#2E241C",
        "bg_bot": "#523B26",
        "surface": "#7A5735",
        "grid": "#A37648",
        "primary": "#F59E0B",
        "secondary": "#FDE047",
        "accent": "#38BDF8",
        "purple": "#A78BFA",
        "gold": "#F5B942",
        "muted": "#DFC4A0",
        "ink": "#F8FAFC",
        "lighting_mood": "golden_hour_warm",
    },
    "electrochem_copper": {
        "name": "electrochem_copper",
        "bg_top": "#132236",
        "bg_bot": "#1E3652",
        "surface": "#2A4A6E",
        "grid": "#3B628E",
        "primary": "#2DD4BF",
        "secondary": "#F59E0B",
        "accent": "#9D7BFF",
        "purple": "#9D7BFF",
        "gold": "#F5B942",
        "muted": "#9BB8D4",
        "ink": "#F8FAFC",
        "lighting_mood": "lab_cyan_glow",
    },
    "polar_aurora": {
        "name": "polar_aurora",
        "bg_top": "#071426",
        "bg_bot": "#102847",
        "surface": "#183B66",
        "grid": "#24528A",
        "primary": "#2EE6C5",
        "secondary": "#F5B942",
        "accent": "#B388FF",
        "purple": "#B388FF",
        "gold": "#F5B942",
        "muted": "#8FB5D1",
        "ink": "#F8FAFC",
        "lighting_mood": "space_cosmos",
    },
    "energy_transition": {
        "name": "energy_transition",
        "bg_top": "#163554",
        "bg_bot": "#1F4F73",
        "surface": "#2A6B8F",
        "grid": "#3889B3",
        "primary": "#2DD4BF",
        "secondary": "#F97316",
        "accent": "#FACC15",
        "purple": "#60A5FA",
        "gold": "#F5B942",
        "muted": "#A2CEDE",
        "ink": "#F8FAFC",
        "lighting_mood": "offshore_daylight",
    },
    "seismic_earth": {
        "name": "seismic_earth",
        "bg_top": "#15284D",
        "bg_bot": "#3A2C25",
        "surface": "#6D4F3A",
        "grid": "#9A7050",
        "primary": "#22D3EE",
        "secondary": "#F97316",
        "accent": "#FACC15",
        "purple": "#A78BFA",
        "gold": "#F5B942",
        "muted": "#C9B09A",
        "ink": "#F8FAFC",
        "lighting_mood": "seismic_dramatic",
    },
    "terra_ocean": {
        "name": "terra_ocean",
        "bg_top": "#14355E",
        "bg_bot": "#0E4A7A",
        "surface": "#1B669E",
        "grid": "#2D85C4",
        "primary": "#38BDF8",
        "secondary": "#F5B942",
        "accent": "#2DD4BF",
        "purple": "#9D7BFF",
        "gold": "#F5B942",
        "muted": "#9ACEEC",
        "ink": "#F8FAFC",
        "lighting_mood": "offshore_daylight",
    },
}


def format_opening_title(raw_title: str) -> str:
    """Format an episode topic into crisp editorial Title Case while preserving acronyms."""
    text = " ".join(str(raw_title or "").split()).strip()
    if not text:
        return ""
    minor = {"a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "into", "nor", "of", "on", "or", "per", "the", "to", "vs", "via", "with"}
    acronyms = {"AI", "DNA", "RNA", "CO2", "CPU", "GPU", "HDI", "IC", "LED", "MOSFET", "MRI", "NASA", "PTSD", "REM", "RF", "UV", "VR", "3D", "2D"}
    words = text.split(" ")
    out: list[str] = []
    for idx, w in enumerate(words):
        core = w.strip("?!.,:;\"'()[]")
        upper_core = core.upper()
        if upper_core in acronyms:
            out.append(w.replace(core, upper_core) if core else w)
        elif idx > 0 and idx < len(words) - 1 and core.lower() in minor:
            out.append(w.lower())
        elif core and core.isupper() and len(core) >= 2:
            out.append(w)
        else:
            # Capitalize first alphabetic character without mangling leading quotes/hyphens
            chars = list(w)
            for ci, ch in enumerate(chars):
                if ch.isalpha():
                    chars[ci] = ch.upper()
                    break
            out.append("".join(chars))
    return " ".join(out)


def _has_kw(text: str, kw: str) -> bool:
    """Word-boundary keyword match (supports trailing '*' for intentional stems)."""
    import re
    if kw.endswith("*"):
        pat = r"(?<!\w)" + re.escape(kw[:-1])
    else:
        pat = r"(?<!\w)" + re.escape(kw) + r"(?!\w)"
    return re.search(pat, text) is not None


def select_topic_palette(topic: str, pillar: str = "") -> dict[str, str]:
    """Choose a coherent, subject-matched adaptive palette (Section 3.4)."""
    text = f"{topic} {pillar}".lower()
    if any(_has_kw(text, k) for k in ("reservoir*", "anticline", "sandstone", "caprock", "porous rock", "petroleum geology", "hydrocarbon trap*")):
        return dict(TOPIC_PALETTES["petroleum_geology"])
    if any(_has_kw(text, k) for k in ("offshore", "oil and gas", "oil & gas", "crude oil", "fpso", "subsea", "drilling rig*", "wellhead", "separator", "petroleum", "pipeline*")):
        return dict(TOPIC_PALETTES["offshore_oil_gas"])
    if any(_has_kw(text, k) for k in ("semiconductor*", "transistor*", "mosfet", "microchip*", "silicon", "chip*", "circuit*", "computer*", "quantum", "encryption")):
        return dict(TOPIC_PALETTES["semiconductor_cyan"])
    if any(_has_kw(text, k) for k in ("fossil*", "coal", "renewable*", "wind turbine*", "wind energy", "solar*", "carbon", "emission*", "sustainable energy", "green energy")):
        return dict(TOPIC_PALETTES["energy_transition"])
    if any(_has_kw(text, k) for k in ("earthquake*", "seismic*", "fault*", "tectonic*", "richter", "epicenter", "subduction", "tremor*", "volcano*", "magma")):
        return dict(TOPIC_PALETTES["seismic_earth"])
    if any(_has_kw(text, k) for k in ("battery", "batteries", "lithium", "electrode*", "overheat*", "charging")):
        return dict(TOPIC_PALETTES["electrochem_copper"])
    if any(_has_kw(text, k) for k in ("mirage*", "desert*", "sand", "lava", "fire")):
        return dict(TOPIC_PALETTES["desert_mirage"])
    if any(_has_kw(text, k) for k in ("aurora*", "northern lights", "magnetosphere", "solar wind", "firefly", "fireflies", "bioluminesc*")):
        return dict(TOPIC_PALETTES["polar_aurora"])
    if any(_has_kw(text, k) for k in ("dna", "rna", "gene*", "cell*", "evolution", "biology", "forest", "plant*", "photosynthesis", "coral", "ecosystem")):
        return dict(TOPIC_PALETTES["biology_organic"])
    if any(_has_kw(text, k) for k in ("rome", "roman*", "ancient", "road*", "empire*", "printing", "silk road", "egypt*", "history", "civilization*")):
        return dict(TOPIC_PALETTES["warm_historical"])
    if any(_has_kw(text, k) for k in ("dream*", "sleep*", "déjà", "deja", "memory", "memories", "brain*", "emotion*", "stress", "trauma*", "psycholog*", "yawn*")):
        return dict(TOPIC_PALETTES["dream_indigo"])
    if any(_has_kw(text, k) for k in ("satellite*", "orbit*", "space", "cosmos", "galaxy", "black hole", "planet*", "star*", "gravity", "astronomy")):
        return dict(TOPIC_PALETTES["space_cosmos"])
    if any(_has_kw(text, k) for k in ("ocean*", "sea", "marine", "tide", "ice", "glacier")):
        return dict(TOPIC_PALETTES["terra_ocean"])
    if any(_has_kw(text, k) for k in ("sky", "blue", "rayleigh", "rainbow*", "lightning", "atmosphere*", "sound", "silent")):
        return dict(TOPIC_PALETTES["atmospheric_sky"])
    return dict(TOPIC_PALETTES["terramind_motion_navy"])


# Universal 2D composition detectors: maps what a narration segment is actually
# explaining (mechanism, object, spatial change) to one of 21 rich full-screen
# Adaptive Hybrid 2D animated compositions + scene-specific variant.
_COMPOSITION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fossil_underground_reserves", (
        "fossil*", "coal", "coal seam*", "oil reservoir*", "crude oil", "oil",
        "petroleum", "natural gas", "finite", "replenish*", "deplet*",
        "extract*", "drilling", "pumpjack*", "light switch", "flip a light",
        "non-renewable", "underground reserve*", "cannot renew",
    )),
    ("renewable_wind_solar_grid", (
        "wind energy", "wind turbine*", "turbine*", "solar", "solar panel*",
        "photovoltaic", "renewable*", "clean energy", "sustainable energy",
        "green energy", "gas turbine*", "emission*", "emissions", "carbon",
        "power grid", "lifecycle", "life-cycle", "sustainable future",
    )),
    ("global_resource_map", (
        "nations", "countries", "global", "worldwide", "distributional",
        "inequality", "energy security", "energy insecurity", "reserves map",
        "produce oil", "producing nations", "geopolitic*", "regions",
    )),
    ("human_development_index", (
        "human development", "hdi", "education", "life expectancy", "employment",
        "poverty", "patent*", "universit*", "co-ownership", "diffusion",
        "bidirectional", "causality", "economic", "social", "policy",
        "human well-being", "society", "population",
    )),
    ("seismic_earthquake_fault", (
        "earthquake*", "seismic*", "p-wave*", "s-wave*", "fault*", "fault line*",
        "rupture*", "epicenter", "hypocenter", "seismograph*", "tremor*",
        "shaking", "richter", "magnitude", "stress buildup", "elastic rebound",
        "ground motion", "surface wave*",
    )),
    ("mosfet_cross_section", (
        "mosfet", "transistor*", "conductive channel", "gate voltage",
        "source and drain", "drain", "oxide", "threshold voltage",
        "electrical switch", "microscopic switch", "silicon gate", "gate",
        "switch", "switching", "conductor", "insulator", "faucet", "valve",
        "turn it on", "on and off", "conduct*",
    )),
    ("crystal_lattice_doping", (
        "doping", "dopant*", "phosphorus", "boron", "silicon atom*", "crystal*",
        "lattice", "covalent", "charge carrier*", "free electron*",
        "electron*", "n-type", "p-type", "silicon", "impurit*",
        "another element", "atomic",
    )),
    ("chip_circuit_zoom", (
        "integrated circuit*", "microchip*", "billions of transistor*",
        "processor*", "chip*", "circuit*", "hardware", "logic gate*",
        "binary", "algorithm*", "computing", "smartphone*", "electronics",
        "gadget*", "application*", "modern", "device*",
    )),
    ("battery_electrochem", (
        "battery", "batteries", "lithium", "capacity", "degrade*",
        "degradation", "electrode*", "anode", "cathode", "electrolyte",
        "charging", "charge cycle*", "overheat*", "thermal runaway",
        "lithium ion*", "ions",
    )),
    ("stress_hormone_regulation", (
        "ptsd", "trauma*", "stress hormone*", "cortisol", "study found",
        "study showed", "clinical", "experiment*", "lower levels",
        "mitigate", "stress response", "emotional recovery", "trauma",
    )),
    ("memory_conflict_graph", (
        "déjà", "deja", "familiarity", "conflict", "memory error", "recall",
        "consolidat*", "store emotional", "memory", "memories", "hippocampus",
        "cognitive", "perception", "decision", "bias", "neural pathway*",
        "synapse*", "process and store", "integrate",
    )),
    ("brain_sleep_architecture", (
        "dream*", "sleep*", "rem", "brain*", "mind", "emotional", "emotion*",
        "amygdala", "cortex", "subconscious", "wake", "waking", "nightmare*",
        "yawn*", "mental", "psychological", "resilience",
    )),
    ("tectonic_subduction_slab", (
        "slab", "subduction", "mantle", "tectonic*", "trench", "mid-ocean ridge",
        "tectonic plate*", "crust", "volcano*", "magma",
        "continental", "geolog*",
    )),
    ("layered_road_engineering", (
        "road*", "paving", "drainage", "foundation*", "volcanic ash",
        "concrete", "mortar", "stone*", "strata", "aqueduct*",
        "arch", "arches", "bridge*", "masonry", "construction", "highway*",
        "camber", "cobblestone*",
    )),
    ("geographic_route_map", (
        "airplane*", "flight*", "route*", "continent*", "empire*", "trade",
        "commerce", "communication*", "map", "border*", "journey*",
        "migration*", "silk road", "shipping", "compass", "navigat*",
        "expansion", "roman empire", "ancient rome",
    )),
    ("optical_refraction_rays", (
        "mirage*", "refract*", "bending", "bend*", "curved", "curving",
        "ducting", "refractive index", "optical", "illusion*", "lens",
        "prism", "rainbow*", "dispersion", "hot air", "cool air",
        "desert*", "shimmer*", "light ray*", "horizon", "density gradient",
    )),
    ("rayleigh_scattering_atmosphere", (
        "sky blue", "blue sky", "rayleigh", "scatter*", "wavelength*",
        "sunlight", "spectrum", "sunset*", "sunrise*", "ozone", "violet",
        "atmosphere*", "short wavelength*", "air molecule*", "blue light",
        "red light", "sky",
    )),
    ("magnetosphere_aurora", (
        "aurora*", "borealis", "australis", "solar wind", "magnetosphere",
        "magnetic cusp", "proton*", "charged particle*", "ionosphere",
        "northern lights", "southern lights", "magnetic field", "polar",
        "geomagnetic", "oxygen", "nitrogen",
    )),
    ("acoustic_wave_medium", (
        "sound", "silent", "silence", "vacuum", "acoustic*", "vibrat*",
        "pressure wave*", "compression*", "rarefaction*", "echo*",
        "thunder", "decibel*", "sound wave*",
    )),
    ("hydrologic_cycle_flow", (
        "puddle*", "evaporat*", "condens*", "rain", "rainfall", "cloud*",
        "ocean*", "salty", "river*", "glacier*", "water cycle",
        "droplet*", "vapor", "vapour", "tide*", "transpiration", "xylem", "pull water",
    )),
    # Rich Illustrated Explainer Compositions (Offshore Oil & Gas, Petroleum Reservoir, Satellite, Seismic)
    ("offshore_platform", (
        "offshore platform*", "jacket", "offshore", "helipad", "crane", "flare*",
        "deck", "ocean", "sea", "deepwater", "production platform",
    )),
    ("drilling_rig_operation", (
        "drill*", "drill bit*", "drill string", "mud", "cuttings", "borehole",
        "casing", "derrick", "penetrat*",
    )),
    ("fpso_vessel", (
        "fpso", "floating", "offloading", "tanker", "riser*", "hull", "storage ship",
    )),
    ("subsea_wellhead_tree", (
        "subsea", "christmas tree", "wellhead", "blowout", "bop", "manifold", "seabed",
    )),
    ("subsea_pipeline_flow", (
        "pipeline*", "pipe", "valve*", "gauge", "flow*", "multiphase", "transport*",
        "crude", "slug",
    )),
    ("oil_gas_separator", (
        "separator*", "separat*", "three-phase", "gas outlet", "produced water",
        "process*", "weir", "refin*", "clean",
    )),
    ("petroleum_reservoir_cutaway", (
        "reservoir*", "anticline", "caprock", "gas cap", "aquifer", "trap*",
        "sedimentary", "strata", "geological", "hydrocarbon*", "subsurface",
    )),
    ("reservoir_porous_rock_macro", (
        "pore*", "porous", "sandstone", "permeab*", "microscopic", "grain*",
        "migrat*", "sponge",
    )),
    ("illustrated_earth_satellite_orbit", (
        "satellite*", "orbit*", "orbital velocity", "cosmic dance", "earth",
        "spacecraft", "without running out of fuel", "years",
    )),
    ("satellite_closeup_hardware", (
        "solar panel*", "antenna", "dish", "thruster*", "refuel*", "payload",
    )),
    ("orbital_swing_physics_analogy", (
        "swing", "legs", "spinning top", "angular momentum", "rolling motion",
        "friction", "vacuum", "ball",
    )),
    # Extended Cinematic Scientific Motion Compositions (backed by scientific_visuals.py)
    ("orbital_planetary_system", (
        "satellite*", "orbit*", "orbital velocity", "angular momentum", "kepler",
        "planet*", "moon", "solar system", "eclipse", "comet", "asteroid",
        "star*", "sun", "galaxy", "space", "cosmos", "universe", "spacecraft",
    )),
    ("gravity_spacetime_well", (
        "gravity", "gravitational", "spacetime", "relativity", "einstein",
        "curvature", "warp", "geodesic", "lensing", "dark matter", "mass",
    )),
    ("black_hole_accretion", (
        "black hole", "event horizon", "singularity", "accretion", "quasar",
        "pulsar", "neutron star", "supernova", "hawking", "relativistic jet*",
    )),
    ("force_vector_dynamics", (
        "force*", "newton*", "momentum", "angular momentum", "inertia", "velocity",
        "acceleration", "friction", "torque", "lift", "drag", "thrust", "swing",
        "spinning top", "rolling motion", "fuel", "refuel", "physics",
    )),
    ("electromagnetic_wave_field", (
        "electromagnetic", "photon*", "frequency", "wavelength", "radio",
        "microwave", "infrared", "ultraviolet", "x-ray", "magnetic", "field",
        "quantum", "radiation", "vacuum",
    )),
    ("energy_flow_grid", (
        "energy", "power", "electricity", "turbine", "fusion", "nuclear",
        "generator", "kilowatt", "fuel", "propulsion", "solar panel*",
    )),
    ("dna_double_helix", (
        "dna", "rna", "gene*", "genetic", "genome", "mutation", "evolution",
        "chromosome", "protein", "helix", "heredity", "crispr", "biology",
    )),
    ("cellular_mitosis_membrane", (
        "cell*", "bacteria", "microbe*", "virus*", "immune", "mitosis", "organ*",
        "enzyme", "photosynthesis", "blood", "heart", "oxygen", "metabolism",
        "tree*", "plant*", "root*", "leaf", "leaves", "capillary", "cohesion",
    )),
    ("molecular_reaction_chain", (
        "molecule*", "chemical", "reaction*", "catalyst", "acid*", "compound",
        "bond*", "hydrogen bond*", "ion*", "hydrogen", "carbon", "polymer*",
        "chemistry", "ice", "freeze*", "freezing", "float*", "sink*", "density",
        "liquid", "solid", "water molecule*",
    )),
    ("cinematic_era_timeline", (
        "century", "centuries", "ancient", "history", "timeline", "era", "dynasty",
        "empire", "medieval", "islamic", "scholar*", "mathematics", "algebra",
        "renaissance", "industrial", "civilization*", "archaeolog*", "years ago",
    )),
    ("optical_fiber_waveguide", (
        "fiber", "laser", "internet", "network", "protocol", "encryption",
        "algorithm*", "gps", "radar", "sensor*", "bandwidth", "transmit*", "signal*",
    )),
    ("feedback_loop_equilibrium", (
        "feedback", "cycle", "system", "equilibrium", "balance", "paradox",
        "cause", "effect", "exponential", "habit*", "bias", "decision", "engineering",
    )),
)

# Domain-coherent composition clusters so a scene never hijacks an unrelated
# physical metaphor (e.g. a battery in a dream video, or a Roman road in a sky video).
_TOPIC_CLUSTERS: dict[str, tuple[str, ...]] = {
    "offshore_oil_gas": (
        "offshore_platform",
        "drilling_rig_operation",
        "subsea_wellhead_tree",
        "subsea_pipeline_flow",
        "oil_gas_separator",
        "fpso_vessel",
    ),
    "petroleum_reservoir": (
        "petroleum_reservoir_cutaway",
        "reservoir_porous_rock_macro",
        "drilling_rig_operation",
        "subsea_pipeline_flow",
        "oil_gas_separator",
    ),
    "space_satellite": (
        "illustrated_earth_satellite_orbit",
        "orbital_swing_physics_analogy",
        "satellite_closeup_hardware",
        "force_vector_dynamics",
        "gravity_spacetime_well",
    ),
    "semiconductor": ("chip_circuit_zoom", "crystal_lattice_doping", "mosfet_cross_section", "universal_concept_flow"),
    "energy_fossil": (
        "fossil_underground_reserves",
        "renewable_wind_solar_grid",
        "global_resource_map",
        "human_development_index",
    ),
    "battery": ("battery_electrochem", "stress_hormone_regulation", "universal_concept_flow"),
    "neuroscience": ("brain_sleep_architecture", "memory_conflict_graph", "stress_hormone_regulation", "universal_concept_flow"),
    "optics_sky": ("rayleigh_scattering_atmosphere", "optical_refraction_rays", "universal_concept_flow"),
    "optics_mirage": ("optical_refraction_rays", "rayleigh_scattering_atmosphere", "universal_concept_flow"),
    "history_roads": ("geographic_route_map", "layered_road_engineering", "cinematic_era_timeline"),
    "history_timeline": ("cinematic_era_timeline", "geographic_route_map", "feedback_loop_equilibrium", "human_development_index"),
    "geology": ("seismic_earthquake_fault", "tectonic_subduction_slab", "global_resource_map", "geographic_route_map"),
    "aurora": ("magnetosphere_aurora", "global_resource_map"),
    "acoustics": ("acoustic_wave_medium", "electromagnetic_wave_field", "force_vector_dynamics"),
    "hydrology": ("hydrologic_cycle_flow", "rayleigh_scattering_atmosphere", "molecular_reaction_chain"),
    "space_astronomy": (
        "illustrated_earth_satellite_orbit",
        "orbital_planetary_system",
        "force_vector_dynamics",
        "gravity_spacetime_well",
        "energy_flow_grid",
    ),
    "physics_mechanics": (
        "force_vector_dynamics",
        "electromagnetic_wave_field",
        "gravity_spacetime_well",
        "energy_flow_grid",
        "feedback_loop_equilibrium",
    ),
    "biology_life": (
        "cellular_mitosis_membrane",
        "dna_double_helix",
        "molecular_reaction_chain",
        "hydrologic_cycle_flow",
        "feedback_loop_equilibrium",
    ),
    "chemistry_matter": (
        "molecular_reaction_chain",
        "crystal_lattice_doping",
        "force_vector_dynamics",
        "feedback_loop_equilibrium",
        "hydrologic_cycle_flow",
    ),
    "tech_optics": (
        "optical_fiber_waveguide",
        "electromagnetic_wave_field",
        "chip_circuit_zoom",
        "feedback_loop_equilibrium",
    ),
}


def _topic_allowed_compositions(topic: str) -> tuple[str, ...] | None:
    """Return domain-coherent compositions for recognized topic families, or None for open topics."""
    t = str(topic or "").lower()
    if any(_has_kw(t, k) for k in ("reservoir*", "anticline", "porous rock", "sandstone", "caprock", "oil trapped", "gas trapped", "petroleum geology")):
        return _TOPIC_CLUSTERS["petroleum_reservoir"]
    if any(_has_kw(t, k) for k in ("offshore", "oil and gas", "oil & gas", "fpso", "subsea", "drilling rig*", "wellhead", "separator", "oil production", "oilfield*")):
        return _TOPIC_CLUSTERS["offshore_oil_gas"]
    if any(_has_kw(t, k) for k in ("semiconductor*", "transistor*", "mosfet", "microchip*", "silicon", "chip*")):
        return _TOPIC_CLUSTERS["semiconductor"]
    if any(_has_kw(t, k) for k in ("fossil*", "coal", "petroleum", "crude oil", "renewable*", "wind energy", "wind turbine*", "solar*", "cannot renew", "clean energy")):
        return _TOPIC_CLUSTERS["energy_fossil"]
    if any(_has_kw(t, k) for k in ("battery", "batteries", "lithium", "electrode*")):
        return _TOPIC_CLUSTERS["battery"]
    if any(_has_kw(t, k) for k in ("satellite*", "orbit*", "spacecraft")) and "black hole" not in t:
        return _TOPIC_CLUSTERS["space_satellite"]
    if any(_has_kw(t, k) for k in ("gravity", "spacetime", "black hole", "planet*", "star*", "galaxy", "cosmos", "universe", "astronomy", "solar system", "eclipse", "rocket*")):
        return _TOPIC_CLUSTERS["space_astronomy"]
    if any(_has_kw(t, k) for k in ("dream*", "sleep*", "déjà", "deja", "memory", "memories", "brain*", "psycholog*", "yawn*")):
        return _TOPIC_CLUSTERS["neuroscience"]
    if any(_has_kw(t, k) for k in ("mirage*", "refract*", "prism", "lens", "rainbow*")):
        return _TOPIC_CLUSTERS["optics_mirage"]
    if any(_has_kw(t, k) for k in ("sky", "rayleigh", "sunset*", "atmosphere*")):
        return _TOPIC_CLUSTERS["optics_sky"]
    if any(_has_kw(t, k) for k in ("rome", "roman*", "road*", "aqueduct*", "silk road", "empire*")):
        return _TOPIC_CLUSTERS["history_roads"]
    if any(_has_kw(t, k) for k in ("history", "medieval", "islamic", "scholar*", "printing", "renaissance", "ancient", "century", "dynasty", "timeline", "mathematic*")):
        return _TOPIC_CLUSTERS["history_timeline"]
    if any(_has_kw(t, k) for k in ("tectonic*", "earthquake*", "seismic*", "fault*", "volcano*", "subduction", "plate*")):
        return _TOPIC_CLUSTERS["geology"]
    if any(_has_kw(t, k) for k in ("aurora*", "northern lights", "magnetosphere", "solar wind")):
        return _TOPIC_CLUSTERS["aurora"]
    if any(_has_kw(t, k) for k in ("sound", "silent", "acoustic*", "echo*", "thunder")):
        return _TOPIC_CLUSTERS["acoustics"]
    if any(_has_kw(t, k) for k in ("ice", "float*", "sink*", "freeze*", "density", "molecule*", "chemical", "reaction*", "chemistry", "acid*")):
        return _TOPIC_CLUSTERS["chemistry_matter"]
    if any(_has_kw(t, k) for k in ("dna", "rna", "gene*", "cell*", "evolution", "bacteria", "virus*", "biology", "tree*", "plant*", "photosynthesis", "heart", "blood")):
        return _TOPIC_CLUSTERS["biology_life"]
    if any(_has_kw(t, k) for k in ("puddle*", "water cycle", "evaporat*", "ocean*", "rain", "glacier*")):
        return _TOPIC_CLUSTERS["hydrology"]
    if any(_has_kw(t, k) for k in ("physics", "force*", "newton*", "momentum", "inertia", "velocity", "quantum", "electromagnetic", "relativity")):
        return _TOPIC_CLUSTERS["physics_mechanics"]
    if any(_has_kw(t, k) for k in ("fiber", "laser", "internet", "network", "encryption", "algorithm*", "gps", "radar")):
        return _TOPIC_CLUSTERS["tech_optics"]
    return None

_CAMERA_ARC = (
    ("push_in",     1.00, 1.16,  0.00, -0.02),
    ("pan_right",   1.08, 1.14, -0.05,  0.05),
    ("zoom_detail", 1.02, 1.22,  0.02,  0.00),
    ("pan_left",    1.10, 1.15,  0.05, -0.05),
    ("track_focus", 1.04, 1.18, -0.03,  0.04),
    ("pull_back",   1.20, 1.00,  0.00,  0.01),
)

_TRANSITION_CYCLE = (
    "zoom_through",
    "match_cut",
    "mask_reveal",
    "whip_pan",
    "wipe_left",
    "morph_dissolve",
    "dip_to_dark",
    "object_based_transition",
)


def _resolve_camera_plan(
    camera_text: str,
    index: int,
    total: int,
    used_modes: list[str] | None = None,
) -> dict[str, Any]:
    """Convert storyboard camera notes into smooth world-camera parameters with guaranteed variety."""
    text = str(camera_text or "").lower()
    is_static_legacy = "static" in text
    if not is_static_legacy and any(k in text for k in ("pull back", "pull-back", "zoom out", "reveal", "wide out")):
        mode, zs, ze, px0, px1 = "pull_back", 1.20, 1.00, 0.0, 0.0
    elif not is_static_legacy and any(k in text for k in ("push in", "push-in", "zoom in", "into", "close-up", "macro")):
        mode, zs, ze, px0, px1 = "push_in", 1.00, 1.18, 0.0, 0.0
    elif not is_static_legacy and any(k in text for k in ("pan right", "track right", "sweep right", "follow")):
        mode, zs, ze, px0, px1 = "pan_right", 1.08, 1.14, -0.06, 0.06
    elif not is_static_legacy and any(k in text for k in ("pan left", "track left")):
        mode, zs, ze, px0, px1 = "pan_left", 1.08, 1.14, 0.06, -0.06
    elif not is_static_legacy and any(k in text for k in ("pan down", "sink", "descend", "downward")):
        mode, zs, ze, px0, px1 = "pan_down", 1.08, 1.14, 0.0, 0.0
    else:
        if index == 1:
            mode, zs, ze, px0, px1 = _CAMERA_ARC[0]
        elif index == total:
            mode, zs, ze, px0, px1 = _CAMERA_ARC[-1]
        else:
            mode, zs, ze, px0, px1 = _CAMERA_ARC[(index - 1) % len(_CAMERA_ARC)]

    # Prevent monotonous camera repetition when a storyboard writes "push in" for 4+ scenes
    if used_modes is not None and (
        used_modes.count(mode) >= 2 or (used_modes and used_modes[-1] == mode and index > 1)
    ):
        if index == total:
            mode, zs, ze, px0, px1 = _CAMERA_ARC[-1]
        else:
            for cand in _CAMERA_ARC:
                if cand[0] != mode and used_modes.count(cand[0]) < 2 and (not used_modes or used_modes[-1] != cand[0]):
                    mode, zs, ze, px0, px1 = cand
                    break
    if used_modes is not None:
        used_modes.append(mode)

    py0, py1 = (-0.05, 0.05) if mode == "pan_down" else (0.02, -0.02) if mode == "pull_back" else (-0.015, 0.015)
    return {
        "mode": mode,
        "zoom_start": round(zs, 3),
        "zoom_end": round(ze, 3),
        "pan_x_start": round(px0, 3),
        "pan_x_end": round(px1, 3),
        "pan_y_start": round(py0, 3),
        "pan_y_end": round(py1, 3),
    }


def _resolve_transition(
    raw_transition: str,
    index: int,
    total: int,
    used_transitions: list[str] | None = None,
) -> str:
    allowed = {
        "zoom_through", "camera_push_through", "wipe_left", "wipe_up",
        "slide_pan", "whip_pan", "iris_zoom", "dip_cut", "dip_to_dark",
        "morph_dissolve", "match_cut", "mask_reveal", "object_based_transition",
        "dissolve",
    }
    clean = str(raw_transition or "").strip().lower().replace("-", "_").replace(" ", "_")
    if index == 1:
        if used_transitions is not None:
            used_transitions.append("fade_in")
        return "fade_in"
    chosen = clean if clean in allowed else _TRANSITION_CYCLE[(index - 2) % len(_TRANSITION_CYCLE)]
    # Prevent monotonous repeated transitions (e.g. LLM emitting morph_dissolve 5x in a row)
    if used_transitions is not None and (
        used_transitions.count(chosen) >= 2 or (used_transitions and used_transitions[-1] == chosen)
    ):
        for cand in _TRANSITION_CYCLE:
            if cand != chosen and used_transitions.count(cand) < 2 and (not used_transitions or used_transitions[-1] != cand):
                chosen = cand
                break
    if used_transitions is not None:
        used_transitions.append(chosen)
    return chosen


def _pick_composition_and_variant(
    narration: str,
    visual: str,
    action: str,
    motion: str,
    topic: str,
    index: int,
    total: int,
    used_counts: dict[str, int],
) -> tuple[str, str]:
    """Select the exact 2D animated composition & scene variant from narration meaning."""
    # Prioritize narration + action + motion over generic storyboard filler
    primary_text = f"{narration} {action} {motion}".lower()
    full_text = f"{primary_text} {visual} {topic}".lower()
    allowed = _topic_allowed_compositions(topic)

    scores: list[tuple[float, str]] = []
    for comp, keywords in _COMPOSITION_RULES:
        if allowed is not None and comp not in allowed:
            continue
        p_hits = sum(2.5 for kw in keywords if _has_kw(primary_text, kw))
        t_hits = sum(1.0 for kw in keywords if _has_kw(full_text, kw))
        score = p_hits + t_hits
        # Structural narrative arc nudge for semiconductor opening, doping, & closing pull-back
        narr_low = narration.lower()
        if allowed == _TOPIC_CLUSTERS["semiconductor"]:
            if comp == "chip_circuit_zoom":
                if index == 1 and not any(_has_kw(narr_low, k) for k in ("doping", "dopant*", "mosfet")):
                    score += 8.0
                elif index == total and not any(_has_kw(narr_low, k) for k in ("doping", "dopant*")):
                    score += 8.0
            elif comp == "crystal_lattice_doping" and any(_has_kw(narr_low, k) for k in ("doping", "dopant*", "phosphorus", "boron", "another element")):
                score += 6.5
            elif comp == "mosfet_cross_section" and any(_has_kw(narr_low, k) for k in ("faucet", "turn it on", "switch", "conductor", "insulator", "gate", "mosfet")):
                score += 3.5
        if score > 0:
            repeat_penalty = used_counts.get(comp, 0) * 1.45
            scores.append((score - repeat_penalty, comp))

    domain_non_fallback = [c for c in (allowed or ()) if c != "universal_concept_flow"]
    if scores:
        scores.sort(key=lambda item: (-item[0], item[1]))
        chosen = scores[0][1]
        # Prevent one composition from monopolizing >2 scenes when multiple domain-coherent visuals exist
        if used_counts.get(chosen, 0) >= 2:
            if len(scores) >= 2 and scores[1][0] >= 1.0 and used_counts.get(scores[1][1], 0) < 2:
                chosen = scores[1][1]
            elif len(domain_non_fallback) >= 2:
                least_used = min(domain_non_fallback, key=lambda c: (used_counts.get(c, 0), c))
                if used_counts.get(least_used, 0) < 2:
                    chosen = least_used
    elif allowed:
        chosen = allowed[(index - 1) % len(allowed)]
    else:
        chosen = "universal_concept_flow"

    # Choose a meaningful visual variant driven by BOTH scene meaning and narrative position,
    # avoiding identical composition:variant repeats across consecutive scenes.
    nth = used_counts.get(chosen, 0)
    used_variants: set[str] = used_counts.setdefault("_variants", set())  # type: ignore[assignment]

    def _dedupe_variant(preferred: str, pool: tuple[str, ...]) -> str:
        key = f"{chosen}:{preferred}"
        if key not in used_variants:
            used_variants.add(key)
            return preferred
        for cand in pool:
            ckey = f"{chosen}:{cand}"
            if ckey not in used_variants:
                used_variants.add(ckey)
                return cand
        used_variants.add(key)
        return preferred

    if chosen == "fossil_underground_reserves":
        pool = ("light_switch_to_earth", "extraction_pumpjack", "finite_vs_renewable_horizon")
        if index == 1 or any(_has_kw(primary_text, k) for k in ("light switch", "flip", "coal seam*")):
            variant = _dedupe_variant("light_switch_to_earth", pool)
        elif index == total or any(_has_kw(primary_text, k) for k in ("sustainable future", "conclusion", "renewable*")):
            variant = _dedupe_variant("finite_vs_renewable_horizon", pool)
        else:
            variant = _dedupe_variant("extraction_pumpjack", pool)
    elif chosen == "renewable_wind_solar_grid":
        pool = ("wind_turbine_emissions", "solar_wind_hybrid", "clean_energy_transition")
        if any(_has_kw(primary_text, k) for k in ("emission*", "gas turbine*", "20%", "40%", "reduc*")):
            variant = _dedupe_variant("wind_turbine_emissions", pool)
        elif index == total or any(_has_kw(primary_text, k) for k in ("future", "conclusion", "transition", "lifecycle")):
            variant = _dedupe_variant("clean_energy_transition", pool)
        else:
            variant = _dedupe_variant("solar_wind_hybrid", pool)
    elif chosen == "global_resource_map":
        pool = ("energy_distribution", "climate_trade_network", "regional_comparison")
        if any(_has_kw(primary_text, k) for k in ("oil", "coal", "fossil*", "inequality", "energy security", "insecurity")):
            variant = _dedupe_variant("energy_distribution", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "human_development_index":
        pool = ("hdi_pillars", "research_patents_diffusion", "policy_impact_balance")
        if any(_has_kw(primary_text, k) for k in ("patent*", "universit*", "co-ownership", "diffusion", "firm*")):
            variant = _dedupe_variant("research_patents_diffusion", pool)
        elif any(_has_kw(primary_text, k) for k in ("education", "life expectancy", "employment", "hdi", "human development", "poverty")):
            variant = _dedupe_variant("hdi_pillars", pool)
        else:
            variant = _dedupe_variant("policy_impact_balance", pool)
    elif chosen == "seismic_earthquake_fault":
        pool = ("tectonic_stress_buildup", "fault_rupture_waves", "p_vs_s_wave_mechanics", "seismograph_epicenter")
        if index == 1 or any(_has_kw(primary_text, k) for k in ("stress", "buildup", "locked", "pressure")):
            variant = _dedupe_variant("tectonic_stress_buildup", pool)
        elif any(_has_kw(primary_text, k) for k in ("seismograph*", "epicenter", "triangulat*", "magnitude", "richter")):
            variant = _dedupe_variant("seismograph_epicenter", pool)
        elif any(_has_kw(primary_text, k) for k in ("p-wave*", "s-wave*", "compressional", "transverse", "shear", "longitudinal")):
            variant = _dedupe_variant("p_vs_s_wave_mechanics", pool)
        else:
            variant = _dedupe_variant("fault_rupture_waves", pool)
    elif chosen == "magnetosphere_aurora":
        pool = ("polar_curtain_observer", "solar_wind_funnel", "atmospheric_glow_bands", "magnetic_cusp_stream")
        if index == 1:
            variant = _dedupe_variant("polar_curtain_observer", pool)
        elif any(_has_kw(primary_text, k) for k in ("oxygen", "nitrogen", "color*", "green", "crimson", "violet", "altitude")):
            variant = _dedupe_variant("atmospheric_glow_bands", pool)
        elif any(_has_kw(primary_text, k) for k in ("cusp*", "magnetosphere", "shield", "dipole", "deflect*")):
            variant = _dedupe_variant("magnetic_cusp_stream", pool)
        else:
            variant = _dedupe_variant("solar_wind_funnel", pool)
    elif chosen == "chip_circuit_zoom":
        if index == total or (index > 1 and any(_has_kw(primary_text, k) for k in ("billion*", "integrated", "scale", "modern"))):
            variant = _dedupe_variant("ic_pullback", ("ic_pullback", "signal_routing", "chip_opening"))
        else:
            variant = _dedupe_variant("chip_opening" if nth == 0 else "signal_routing", ("chip_opening", "signal_routing", "ic_pullback"))
    elif chosen == "crystal_lattice_doping":
        if any(_has_kw(primary_text, k) for k in ("doping", "dopant*", "phosphorus", "boron", "impurit*", "hole*", "n-type", "p-type", "donor", "acceptor")):
            variant = _dedupe_variant("doping_carriers", ("doping_carriers", "pure_lattice"))
        else:
            variant = _dedupe_variant("pure_lattice", ("pure_lattice", "doping_carriers"))
    elif chosen == "mosfet_cross_section":
        if nth == 0 and any(_has_kw(primary_text, k) for k in ("build*", "oxide", "substrate", "source", "drain", "construct*", "layer*")):
            variant = _dedupe_variant("construct_layers", ("construct_layers", "gate_channel_switch"))
        elif any(_has_kw(primary_text, k) for k in ("channel", "voltage", "switch*", "current", "flow*")):
            variant = _dedupe_variant("gate_channel_switch", ("gate_channel_switch", "construct_layers"))
        else:
            variant = _dedupe_variant("construct_layers" if nth == 0 else "gate_channel_switch", ("construct_layers", "gate_channel_switch"))
    elif chosen == "battery_electrochem":
        pool = ("ion_shuttle", "thermal_stress", "capacity_fade", "solid_state_compare")
        if index == total or any(_has_kw(primary_text, k) for k in ("future", "solid", "advanced", "newer", "mitigate")):
            variant = _dedupe_variant("solid_state_compare", pool)
        elif any(_has_kw(primary_text, k) for k in ("heat", "thermal", "temperature", "elevated", "overheat*")):
            variant = _dedupe_variant("thermal_stress", pool)
        elif any(_has_kw(primary_text, k) for k in ("capacity", "degrade*", "aging", "fade", "wear", "lose")):
            variant = _dedupe_variant("capacity_fade", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "brain_sleep_architecture":
        pool = ("sleep_onset", "memory_consolidation", "emotion_balance", "sunrise_resilience")
        if index == 1:
            variant = _dedupe_variant("sleep_onset", pool)
        elif index == total:
            variant = _dedupe_variant("sunrise_resilience", pool)
        elif any(_has_kw(primary_text, k) for k in ("consolidat*", "store", "memory", "memories")):
            variant = _dedupe_variant("memory_consolidation", pool)
        elif any(_has_kw(primary_text, k) for k in ("regulat*", "manage", "calm", "health", "daily", "integrate")):
            variant = _dedupe_variant("emotion_balance", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "layered_road_engineering":
        pool = ("strata_buildup", "paving_drainage", "arch_engineering", "legacy_cross_section")
        if index == total or any(_has_kw(primary_text, k) for k in ("modern", "today", "legacy", "survive*", "centur*")):
            variant = _dedupe_variant("legacy_cross_section", pool)
        elif any(_has_kw(primary_text, k) for k in ("drain*", "water", "rain", "camber", "slope")):
            variant = _dedupe_variant("paving_drainage", pool)
        elif any(_has_kw(primary_text, k) for k in ("volcanic", "mortar", "concrete", "foundation*", "stone*")):
            variant = _dedupe_variant("strata_buildup", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "geographic_route_map":
        pool = ("empire_road_network", "route_tracking", "global_expansion")
        if any(_has_kw(primary_text, k) for k in ("airplane*", "flight*", "north", "pole")):
            variant = _dedupe_variant("polar_flight_route", ("polar_flight_route", "route_tracking", "global_expansion"))
        elif any(_has_kw(primary_text, k) for k in ("rome", "roman*", "empire*", "trade", "commerce")):
            variant = _dedupe_variant("empire_road_network", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "optical_refraction_rays":
        pool = ("virtual_puddle_ray", "gradient_bending", "atmospheric_ducting")
        if any(_has_kw(primary_text, k) for k in ("duct*", "superior", "horizon")):
            variant = _dedupe_variant("atmospheric_ducting", pool)
        elif any(_has_kw(primary_text, k) for k in ("puddle*", "water", "illusion*", "trick*", "eye")):
            variant = _dedupe_variant("virtual_puddle_ray", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "rayleigh_scattering_atmosphere":
        pool = ("daytime_dome", "wavelength_split", "sunset_long_path")
        if any(_has_kw(primary_text, k) for k in ("sunset*", "sunrise*", "red", "orange", "horizon")):
            variant = _dedupe_variant("sunset_long_path", pool)
        elif any(_has_kw(primary_text, k) for k in ("wavelength*", "short", "prism", "spectrum", "scatter*")):
            variant = _dedupe_variant("wavelength_split", pool)
        else:
            variant = _dedupe_variant(pool[nth % len(pool)], pool)
    elif chosen == "orbital_swing_physics_analogy":
        pool = ("swing_push", "spinning_top", "rolling_ball_vacuum")
        if any(_has_kw(primary_text, k) for k in ("spinning top", "top", "spin*")):
            variant = _dedupe_variant("spinning_top", pool)
        elif any(_has_kw(primary_text, k) for k in ("ball", "rolling", "fuel", "refuel", "vacuum", "friction")):
            variant = _dedupe_variant("rolling_ball_vacuum", pool)
        else:
            variant = _dedupe_variant("swing_push", pool)
    elif chosen in (
        "offshore_platform", "drilling_rig_operation", "fpso_vessel",
        "subsea_wellhead_tree", "subsea_pipeline_flow", "oil_gas_separator",
        "petroleum_reservoir_cutaway", "reservoir_porous_rock_macro",
        "illustrated_earth_satellite_orbit", "satellite_closeup_hardware",
        "orbital_planetary_system", "gravity_spacetime_well", "black_hole_accretion",
        "force_vector_dynamics", "electromagnetic_wave_field", "energy_flow_grid",
        "dna_double_helix", "cellular_mitosis_membrane", "molecular_reaction_chain",
        "cinematic_era_timeline", "optical_fiber_waveguide", "feedback_loop_equilibrium",
    ):
        pool = (
            "establishing_diagram",
            "mechanism_cutaway",
            "vector_dynamics",
            "scale_comparison",
            "system_resolve",
        )
        variant = _dedupe_variant(pool[min(index - 1, len(pool) - 1)], pool)
    else:
        pool = (
            "human_context_scene",
            "cause_effect_cutaway",
            "before_after_split",
            "timeline_evolution",
            "scale_zoom_synthesis",
        )
        variant = _dedupe_variant(pool[min(index - 1, len(pool) - 1)], pool)

    used_counts[chosen] = nth + 1
    return chosen, variant


def _build_visual_beats(narration: str, composition: str, variant: str, action: str) -> list[dict[str, Any]]:
    """Decompose one scene's narration into 3-4 timed progressive visual beats."""
    clauses = _extract_clauses(narration)
    if len(clauses) < 3:
        # Ensure at least 3 progressive animation beats inside every scene
        base_clause = clauses[0] if clauses else narration
        clauses = [base_clause, base_clause, base_clause]
    elif len(clauses) > 4:
        # Group into 4 cohesive beats (~24 beats across a 6-scene episode)
        grouped = []
        for b in range(4):
            s = b * len(clauses) // 4
            e = (b + 1) * len(clauses) // 4
            grouped.append(" ".join(clauses[s:e]))
        clauses = grouped

    beat_roles = ("introduce", "construct", "animate_mechanism", "payoff")
    total_b = len(clauses)
    beats = []
    for idx, cl in enumerate(clauses):
        kws = _emphasis_keywords(cl, action, limit=2)
        beats.append({
            "beat_index": idx + 1,
            "start_frac": round(idx / total_b, 3),
            "end_frac": round((idx + 1) / total_b, 3),
            "phase": beat_roles[min(idx, len(beat_roles) - 1)],
            "composition": composition,
            "variant": variant,
            "focus_keywords": kws,
            "clause": cl,
        })
    return beats


def _measure_wav_speech_profile(take_path: Path | str | None) -> tuple[float, float, list[float]] | None:
    """Measure speech onset, offset, and internal pause midpoints from a 16-bit PCM WAV.

    Zero external dependencies (Python stdlib `wave` + `struct`), <10ms on CPU.
    Returns `(speech_start_s, speech_end_s, pause_times_s)` or `None` for non-WAV.
    """
    if not take_path:
        return None
    p = Path(str(take_path))
    if not p.is_file() or p.suffix.lower() != ".wav":
        return None
    try:
        import struct
        import wave
        with wave.open(str(p), "rb") as wf:
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            nframes = wf.getnframes()
            if sw != 2 or sr <= 0 or nframes <= 0:
                return None
            raw = wf.readframes(nframes)
        step_frames = max(1, int(sr * 0.04))  # 40ms analysis window
        bytes_per_frame = nch * sw
        rms_vals: list[float] = []
        total_windows = nframes // step_frames
        for wi in range(total_windows):
            off = wi * step_frames * bytes_per_frame
            chunk = raw[off:off + step_frames * bytes_per_frame]
            if len(chunk) < 4:
                continue
            samples = struct.unpack(f"<{len(chunk)//2}h", chunk)
            # Stride by channels for speed
            sq = 0.0
            cnt = 0
            for si in range(0, len(samples), max(1, nch * 2)):
                v = samples[si] / 32768.0
                sq += v * v
                cnt += 1
            rms_vals.append((sq / max(1, cnt)) ** 0.5)
        if not rms_vals:
            return None
        peak_rms = max(rms_vals)
        if peak_rms < 1e-4:
            return None
        thresh = max(0.012, peak_rms * 0.08)
        active = [r >= thresh for r in rms_vals]
        win_s = step_frames / float(sr)
        first_idx = next((i for i, a in enumerate(active) if a), 0)
        last_idx = len(active) - 1 - next((i for i, a in enumerate(reversed(active)) if a), 0)
        speech_start = max(0.0, first_idx * win_s - 0.03)
        speech_end = min(nframes / float(sr), (last_idx + 1) * win_s + 0.05)

        # Find internal silence pauses >= 160ms (4 consecutive silent windows)
        pauses: list[float] = []
        run_start: int | None = None
        for idx in range(first_idx, last_idx + 1):
            if not active[idx]:
                if run_start is None:
                    run_start = idx
            else:
                if run_start is not None and (idx - run_start) >= 4:
                    mid = ((run_start + idx) * 0.5) * win_s
                    pauses.append(round(mid, 3))
                run_start = None
        return (round(speech_start, 3), round(speech_end, 3), pauses)
    except Exception:
        return None


def _pick_cue_emphasis_word(chunk: str) -> str:
    """Pick at most 1 salient content word in a subtitle cue for subtle accent emphasis."""
    candidates: list[tuple[int, str]] = []
    for raw_w in str(chunk or "").split():
        clean = raw_w.strip(".,!?;:\"'()[]{}")
        low = clean.lower()
        if len(clean) >= 5 and low not in _STOPWORDS and any(c.isalpha() for c in clean):
            # Prefer percentages, domain nouns, and longer specific words
            bonus = 4 if "%" in raw_w or any(c.isdigit() for c in clean) else 0
            candidates.append((len(clean) + bonus, clean))
    if not candidates:
        return ""
    candidates.sort(key=lambda item: -item[0])
    return candidates[0][1]


def build_subtitle_cues(
    narration: str,
    duration_seconds: float,
    start_offset: float = 0.0,
    take_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Split verbatim spoken narration into clean, mobile-readable 2-line timed cues.

    Strictly follows the spoken narration — never adds words, never leaks
    visual descriptions, and respects word boundaries (~30-34 chars per line,
    at most 2 lines per cue). When a PCM WAV take is available, snaps cue
    boundaries to measured RMS speech onset/offset and real internal pauses.
    """
    import re
    text = " ".join(str(narration or "").split()).strip()
    if not text or duration_seconds <= 0:
        return []

    # Split into natural speech units on sentence/clause punctuation first, then
    # chunk long clauses into crisp 2-line mobile subtitles (max ~58 chars/cue).
    raw_parts = [p.strip() for p in re.split(r"(?<=[.!?;,:])\s+", text) if p.strip()]
    chunks: list[str] = []
    max_cue_chars = 56
    for part in raw_parts:
        words = part.split()
        cur = ""
        for w in words:
            trial = f"{cur} {w}".strip()
            if len(trial) <= max_cue_chars or not cur:
                cur = trial
            else:
                chunks.append(cur)
                cur = w
        if cur:
            if chunks and len(cur) < 14 and len(chunks[-1]) + 1 + len(cur) <= 62:
                chunks[-1] = f"{chunks[-1]} {cur}"
            else:
                chunks.append(cur)

    if not chunks:
        chunks = [text]

    # Weight duration proportionally by spoken characters + punctuation pause
    weights = []
    for ch in chunks:
        pause = 5.5 if ch.endswith((".", "!", "?")) else (2.5 if ch.endswith((",", ";", ":")) else 0.0)
        weights.append(max(6.0, float(len(ch)) + pause))
    total_w = sum(weights) or 1.0

    # Use real WAV speech onset/offset and internal pause snapping when available
    profile = _measure_wav_speech_profile(take_path)
    if profile is not None:
        sp_start, sp_end, pauses = profile
        sp_start = min(sp_start, max(0.0, duration_seconds - 0.3))
        sp_end = min(duration_seconds - 0.04, max(sp_start + 0.2, sp_end))
    else:
        sp_start, sp_end, pauses = 0.04, max(0.24, duration_seconds - 0.08), []

    usable_dur = max(0.2, sp_end - sp_start)
    # Build nominal boundaries in local take time, then gently snap sentence boundaries
    # to nearby real acoustic pauses (within +/- 0.35s) without ever violating monotonicity.
    local_bounds: list[float] = [sp_start]
    acc_w = 0.0
    for idx, (ch, w) in enumerate(zip(chunks, weights)):
        acc_w += w
        if idx == len(chunks) - 1:
            local_bounds.append(sp_end)
        else:
            nom = sp_start + usable_dur * (acc_w / total_w)
            if pauses and ch.endswith((".", "!", "?", ",", ";", ":")):
                nearest = min(pauses, key=lambda pt: abs(pt - nom))
                if abs(nearest - nom) <= 0.35 and nearest > local_bounds[-1] + 0.25 and nearest < sp_end - 0.25:
                    nom = nearest
            local_bounds.append(max(local_bounds[-1] + 0.18, min(sp_end - 0.12, nom)))

    cues: list[dict[str, Any]] = []
    for idx, ch in enumerate(chunks):
        c_start = start_offset + local_bounds[idx]
        c_end = start_offset + local_bounds[idx + 1]
        # Wrap into at most 2 balanced lines
        words = ch.split()
        if len(ch) <= 32 or len(words) <= 3:
            lines = [ch]
        else:
            mid_target = len(ch) / 2.0
            best_split = 1
            best_diff = 1e9
            acc = 0
            for wi in range(1, len(words)):
                acc += len(words[wi - 1]) + (1 if wi > 1 else 0)
                diff = abs(acc - mid_target)
                if diff < best_diff:
                    best_diff = diff
                    best_split = wi
            lines = [" ".join(words[:best_split]), " ".join(words[best_split:])]
        cues.append({
            "index": idx + 1,
            "start_seconds": round(c_start, 3),
            "end_seconds": round(c_end, 3),
            "text": ch,
            "lines": lines,
            "emphasis_word": _pick_cue_emphasis_word(ch),
            "audio_aligned": profile is not None,
        })
    return cues


def build_episode(
    *,
    topic: str,
    pillar: str,
    research_note: str,
    storyboard: dict[str, Any],
    script_title: str,
    takes: list[Path],
    source: str,
    episode_number: int = 1,
    qa_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the renderer episode dict from validated pipeline artifacts."""
    scenes_in = (storyboard or {}).get("scenes") or []
    if not scenes_in:
        raise ValueError("Storyboard contains no scenes; cannot build an episode.")

    series_label, domain = resolve_identity(pillar, topic)
    total = len(scenes_in)
    palette = select_topic_palette(topic, pillar)

    # Import lazily to avoid circular import at module load time.
    from production.water import render as water_render

    scenes = []
    used_compositions: dict[str, int] = {}
    used_camera_modes: list[str] = []
    used_transitions: list[str] = []
    for index, scene in enumerate(scenes_in, start=1):
        if not isinstance(scene, dict):
            raise ValueError(f"Storyboard scene {index} is not an object.")
        narration = str(scene.get("narration_segment") or "").strip()
        if not narration:
            raise ValueError(f"Storyboard scene {index} has no narration_segment.")
        visual = str(scene.get("visual_description") or "").strip()
        title = derive_title(narration)
        subtitle = derive_subtitle(visual)
        tag = derive_tag(narration, visual, fallback=topic)
        purpose = _narrative_purpose(index, total)
        camera = str(scene.get("camera") or "").strip() or _default_camera(index, total)
        motion_desc = str(scene.get("motion") or "").strip()
        character_action = str(scene.get("character_action") or "").strip()
        character_mode = str(scene.get("character_mode") or "").strip().lower()
        if character_mode not in {"none", "minimal_context", "guide", "recurring_guide"}:
            character_mode = (
                "none"
                if character_action.lower().startswith("none")
                else "recurring_guide"
            )
        sound_effect = str(scene.get("sound_effect") or "").strip()
        raw_transition = str(scene.get("transition") or "").strip()
        transition_in = _resolve_transition(raw_transition, index, total, used_transitions)
        transition = (
            "fade_in" if index == 1
            else ("fade_out" if index == total else transition_in)
        )
        temp_scene = {
            "title": title,
            "subtitle": subtitle,
            "tag": tag,
            "narration": narration,
            "visual_description": visual,
        }
        motif_family = water_render.classify_motif(temp_scene)
        motion_directive = (
            water_render.OPENING_MOTION if (total >= 3 and index == 1)
            else (
                water_render.CLOSING_MOTION if (total >= 3 and index == total)
                else water_render.MOTIF_MOTION.get(motif_family, "pulse")
            )
        )
        composition, variant = _pick_composition_and_variant(
            narration, visual, character_action, motion_desc, topic,
            index, total, used_compositions,
        )
        camera_plan = _resolve_camera_plan(camera, index, total, used_camera_modes)
        visual_beats = _build_visual_beats(narration, composition, variant, character_action or motion_desc)
        clauses = _extract_clauses(narration)
        keywords = _emphasis_keywords(narration, visual, limit=3)

        scenes.append({
            "scene_id": f"scene_{index:02d}",
            "scene_number": index,
            "narrative_purpose": purpose,
            "title": title,
            "subtitle": subtitle,
            "tag": tag,
            "narration": narration,          # VERBATIM — never rewritten here
            "visual_description": visual,
            "camera": camera,
            "motion": motion_desc,
            "character_mode": character_mode,
            "character_action": character_action,
            "sound_effect": sound_effect,
            "transition": transition,
            "visual_concept": {
                "motif_family": motif_family,
                "motion_directive": motion_directive,
                "accent_3d": _accent_3d_for_motif(motif_family),
                "infographic_mode": purpose,
            },
            "visual_plan": {
                "composition": composition,
                "variant": variant,
                "camera": camera_plan,
                "transition_in": transition_in,
                "beats": visual_beats,
                "beat_count": len(visual_beats),
                "primary_subject": tag.lower(),
            },
            "text_overlays": {
                "title_reveal_seconds": 2.8 if index == 1 else 0.0,
                "emphasis_keywords": keywords,
                "clauses": clauses,
            },
            "duration_estimate_seconds": scene.get("duration_seconds"),
        })

    # Editorial continuity smoothing: prevent jarring single-scene ping-pong
    # jumps (e.g., sky -> air -> sky -> air -> air -> sky) when raw transitions
    # exceed the narrative continuity budget. Aligns isolated 1-scene islands
    # (A -> B -> A) into their enclosing act (A -> A -> A), keeping intentional
    # act shifts intact and never substituting 'abstract'.
    raw_families = [s["visual_concept"]["motif_family"] for s in scenes]
    max_jumps = 1 + max(0, len(scenes) - 4)

    def _jump_count(fams: list[str]) -> int:
        return sum(1 for k in range(1, len(fams)) if fams[k] != fams[k - 1])

    if len(scenes) >= 4 and _jump_count(raw_families) > max_jumps:
        smoothed = list(raw_families)
        for idx in range(1, len(smoothed) - 1):
            if _jump_count(smoothed) <= max_jumps:
                break
            prev_f, cur_f, next_f = smoothed[idx - 1], smoothed[idx], smoothed[idx + 1]
            if prev_f == next_f and cur_f != prev_f and prev_f != "abstract":
                smoothed[idx] = prev_f
                scenes[idx]["motif_family"] = prev_f
                scenes[idx]["visual_concept"]["continuity_smoothed_from"] = cur_f
                scenes[idx]["visual_concept"]["motif_family"] = prev_f
                scenes[idx]["visual_concept"]["accent_3d"] = _accent_3d_for_motif(prev_f)
                scenes[idx]["visual_concept"]["motion_directive"] = (
                    water_render.MOTIF_MOTION.get(prev_f, "pulse")
                )

    storyboard_meta = {
        "visual_style": str((storyboard or {}).get("visual_style") or "").strip(),
        "mascot_bible": (storyboard or {}).get("mascot_bible"),
        "continuity_rules": (storyboard or {}).get("continuity_rules") or [],
    }

    episode = {
        "topic": str(topic or "").strip(),
        "script_title": str(script_title or "").strip(),
        "pillar": str(pillar or "science").lower(),
        "source": str(source or "").strip(),
        "research": str(research_note or "").strip(),
        "series_label": series_label,
        "footer_label": f"{domain}   /   EPISODE {int(episode_number):02d}",
        "palette": palette,
        "presentation_contract": {
            "mode": "clean_fullscreen_2d",
            "visual_direction": "2d_cartoon_explainer",
            "style_identity": "illustrated_atlas_motion_explainer",
            "golden_reference": "V2.1-Follow-the-Bolt.mp4",
            "character_style": "recurring_guide",
            "illustration_detail": "rich_illustrated_assets",
            "animation_style": "story_driven",
            "color_system": "adaptive_palette",
            "creative_direction": "Rich Illustrated Cartoon Explainer (2D Cartoon · Recurring Guide · Adaptive Palette)",
            "opening_title_only": True,
            "opening_title_max_seconds": 2.8,
            "forbidden_headings_suppressed": True,
            "subtitles_from_narration_only": True,
            "branding": "subtle_wordmark",
            "total_visual_beats": sum(s["visual_plan"]["beat_count"] for s in scenes),
        },
        "storyboard_meta": storyboard_meta,
        "scenes": scenes,
        "takes": [str(Path(p)) for p in takes],
        "qa_extra": dict(qa_extra or {}),
    }
    from production.water import atlas_assets, cinematic_2d
    episode["atlas_visual_plan"] = atlas_assets.plan_topic_visual_concepts(topic, scenes)
    cinematic_2d.build_cinematic_shotlist(episode)
    csb = episode.get("cinematic_storyboard") or {}
    episode["presentation_contract"]["total_main_shots"] = int(csb.get("total_shots") or len(scenes))
    episode["presentation_contract"]["total_visual_beats"] = int(csb.get("total_beats") or episode["presentation_contract"]["total_visual_beats"])
    validate_episode(episode)
    return episode


def attach_measured_timing(
    episode: dict[str, Any],
    scene_timing: list[dict[str, Any]],
) -> dict[str, Any]:
    """Enrich episode scenes with measured timeline, per-clause sync events & clean subtitles."""
    scenes = episode.get("scenes") or []
    takes = episode.get("takes") or []
    fps = 24.0
    for s_idx, (scene, timing) in enumerate(zip(scenes, scene_timing)):
        start_s = round(float(timing.get("start_frame", 0)) / fps, 3)
        dur_s = round(float(timing.get("duration_seconds", 0.0)), 3)
        end_s = round(start_s + dur_s, 3)
        narration = str(scene.get("narration") or "")
        total_words = max(1, len(_words(narration)))
        clauses = (scene.get("text_overlays") or {}).get("clauses") or _extract_clauses(narration)
        clause_weights = [max(1, len(_words(c))) for c in clauses]
        weight_sum = max(1, sum(clause_weights))
        sync_events = []
        cursor = start_s
        for idx, (clause, w) in enumerate(zip(clauses, clause_weights)):
            frac = w / weight_sum
            c_dur = dur_s * frac
            c_end = end_s if idx == len(clauses) - 1 else round(cursor + c_dur, 3)
            kw = _emphasis_keywords(clause, "", limit=1)
            sync_events.append({
                "index": idx + 1,
                "start_seconds": round(cursor, 3),
                "end_seconds": c_end,
                "text": clause,
                "emphasis_word": kw[0] if kw else "",
            })
            cursor = c_end
        take_path = takes[s_idx] if s_idx < len(takes) else None
        subtitle_cues = build_subtitle_cues(narration, dur_s, start_offset=start_s, take_path=take_path)
        scene["timing"] = {
            "start_frame": int(timing.get("start_frame", 0)),
            "frames": int(timing.get("frames", 0)),
            "start_seconds": start_s,
            "end_seconds": end_s,
            "duration_seconds": dur_s,
            "word_count": total_words,
            "words_per_second": round(total_words / dur_s, 2) if dur_s > 0 else 0.0,
            "sync_events": sync_events,
            "subtitle_cues": subtitle_cues,
        }
    # Re-align Storytelling 2.0 multi-shot storyboard to exact measured voice-take frame boundaries!
    from production.water import cinematic_2d
    cinematic_2d.build_cinematic_shotlist(episode, scene_timing=scene_timing)
    csb = episode.get("cinematic_storyboard") or {}
    pres = episode.setdefault("presentation_contract", {})
    pres["total_main_shots"] = int(csb.get("total_shots") or len(scenes))
    pres["total_visual_beats"] = int(csb.get("total_beats") or pres.get("total_visual_beats") or 0)
    return episode


def validate_episode(episode: dict[str, Any]) -> None:
    """Fail closed on any contract violation before the renderer starts."""
    if not isinstance(episode, dict):
        raise ValueError("Episode must be a dict.")
    if not str(episode.get("topic", "")).strip():
        raise ValueError("Episode topic is empty.")
    if not str(episode.get("source", "")).strip():
        raise ValueError("Episode source/provenance is empty.")
    scenes = episode.get("scenes")
    if not isinstance(scenes, list) or len(scenes) < 2:
        raise ValueError("Episode needs at least two scenes.")
    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            raise ValueError(f"Episode scene {index} must be an object.")
        for field in ("title", "tag", "narration"):
            if not str(scene.get(field, "")).strip():
                raise ValueError(f"Episode scene {index} has an empty '{field}'.")
    takes = episode.get("takes")
    if not isinstance(takes, list) or len(takes) != len(scenes):
        raise ValueError("Episode needs exactly one voice take per scene.")
    for index, take in enumerate(takes, start=1):
        path = Path(str(take))
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"Episode take {index} is missing or empty: {path}")
