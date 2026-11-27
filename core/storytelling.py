"""General-audience storytelling readability screening and honest narration controls.

Supports:
  1. Readability & audience accessibility screening for curious general viewers:
     - Jargon density & inline explanation check
     - Unexplained acronym check
     - Sentence length pacing check (spoken clarity)
     - Cliché opening detection ("Have you ever wondered...", "Did you know...", etc.)
  2. Honest Pocket TTS delivery shaping:
     - Maps per-segment delivery intentions ONLY to real supported Pocket TTS CLI
       controls (`--temperature`, `--eos-threshold`, `--frames-after-eos`,
       `--sampler-decode-steps`) — never claims fake emotion tags exist.
     - Expands scientific units, symbols, and pronunciation hints cleanly for spoken
       TTS input while keeping on-screen display subtitles crisp and standard.
"""
from __future__ import annotations

import re
from typing import Any

# Generic clichés to flag/avoid in openings
CLICHE_OPENING_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("have_you_ever_wondered", re.compile(r"^\s*have you ever wondered\b", re.IGNORECASE)),
    ("have_you_ever_seen", re.compile(r"^\s*have you ever (?:seen|noticed|heard)\b", re.IGNORECASE)),
    ("ever_wondered", re.compile(r"^\s*ever wondered\b", re.IGNORECASE)),
    ("did_you_know", re.compile(r"^\s*did you know\b", re.IGNORECASE)),
    ("in_this_video", re.compile(r"\bin this video\b", re.IGNORECASE)),
    ("today_we_will", re.compile(r"\btoday(?:,|)\s+we(?:'ll| will| are going to|'re going to)\b", re.IGNORECASE)),
    ("welcome_back", re.compile(r"^\s*welcome (?:back|to)\b", re.IGNORECASE)),
)

# Specialist technical terms that should be explained in plain language when used
SPECIALIST_JARGON_TERMS: frozenset[str] = frozenset({
    "refractive index", "snell's law", "total internal reflection", "thermohaline",
    "chemosynthesis", "magnetoreception", "cryptochrome", "zooxanthellae",
    "luciferase", "luciferin", "subduction", "pyroclastic", "lithosphere",
    "asthenosphere", "ionosphere", "magnetosphere", "piezoelectric",
    "bioluminescence", "cryptobiosis", "anisotropic", "birefringence",
    "adiabatic", "isothermal", "viscoelastic", "eigenvalue", "stoichiometry",
    "electromagnetic", "photolithography", "semiconductor", "superconductor",
    "rayleigh scattering", "coriolis", "convection", "barometric",
    "mitochondria", "photosynthesis", "neurotransmitter", "hippocampus",
    "amygdala", "synaptic", "epigenetic", "homeostasis",
})

# Plain-language explanation markers near a technical term
_PLAIN_EXPLANATION_CUES: tuple[str, ...] = (
    "meaning", "called", "known as", "which is", "that is", "acts like",
    "works like", "behaves like", "like a", "basically", "in other words",
    "in simple terms", "simply", "a measure of", "a layer of", "the way",
    "how much", "how fast", "bend", "bends", "bending", "pulls", "pushes",
    "traps", "creates", "turns", "changes", "tiny", "everyday", "imagine",
)

# Everyday acronyms general audiences already know without expansion
COMMON_EVERYDAY_ACRONYMS: frozenset[str] = frozenset({
    "USA", "UK", "TV", "AI", "GPS", "DNA", "NASA", "LED", "MRI", "UV",
    "FAQ", "DIY", "AM", "PM", "CEO", "USB", "CPU", "GPU", "HTTP", "API",
    "MP4", "FPS", "TTS", "NOAA", "USGS", "ESA",
})

# Real, honest mapping of storyteller delivery intentions -> verified Pocket TTS CLI controls
# Pocket TTS supports: --temperature, --eos-threshold, --frames-after-eos, --sampler-decode-steps.
# It does NOT support native emotion SSML tags.
DELIVERY_INTENTION_PRESETS: dict[str, dict[str, Any]] = {
    "curious": {
        "temperature": 0.50,
        "eos_threshold": -4.0,
        "frames_after_eos": 4,
        "pause_after_ms": 180,
        "description": "Engaging, curious opening energy with slightly livelier prosodic variation.",
    },
    "wonder": {
        "temperature": 0.52,
        "eos_threshold": -4.0,
        "frames_after_eos": 4,
        "pause_after_ms": 200,
        "description": "Warm sense of discovery and awe without theatrical exaggeration.",
    },
    "explanatory": {
        "temperature": 0.42,
        "eos_threshold": -4.0,
        "frames_after_eos": 4,
        "pause_after_ms": 140,
        "description": "Clear, steady, conversational clarity for step-by-step mechanisms.",
    },
    "excited": {
        "temperature": 0.54,
        "eos_threshold": -3.8,
        "frames_after_eos": 4,
        "pause_after_ms": 150,
        "description": "Upbeat, energized phrasing for surprising twists.",
    },
    "surprised": {
        "temperature": 0.52,
        "eos_threshold": -3.8,
        "frames_after_eos": 4,
        "pause_after_ms": 200,
        "description": "Contrasting beat emphasizing a counterintuitive reveal.",
    },
    "dramatic_reveal": {
        "temperature": 0.48,
        "eos_threshold": -4.0,
        "frames_after_eos": 5,
        "pause_after_ms": 220,
        "description": "Measured buildup into the core 'aha' insight with clean tail decay.",
    },
    "reflective": {
        "temperature": 0.40,
        "eos_threshold": -4.2,
        "frames_after_eos": 5,
        "pause_after_ms": 200,
        "description": "Thoughtful, grounded pacing connecting science to everyday life.",
    },
    "calm_conclusion": {
        "temperature": 0.38,
        "eos_threshold": -4.2,
        "frames_after_eos": 6,
        "pause_after_ms": 240,
        "description": "Satisfying, unhurried closing cadence with generous end-of-speech tail.",
    },
}

DEFAULT_PRONUNCIATION_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Units and temperature symbols (spoken clearly, subtitles remain concise)
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*°\s*C\b"), r"\1 degrees Celsius"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*°\s*F\b"), r"\1 degrees Fahrenheit"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*km/h\b", re.IGNORECASE), r"\1 kilometers per hour"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*mph\b", re.IGNORECASE), r"\1 miles per hour"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*m/s\b", re.IGNORECASE), r"\1 meters per second"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*km\b"), r"\1 kilometers"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*mm\b"), r"\1 millimeters"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*cm\b"), r"\1 centimeters"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*nm\b"), r"\1 nanometers"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*Hz\b"), r"\1 hertz"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*kHz\b"), r"\1 kilohertz"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*MHz\b"), r"\1 megahertz"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*GHz\b"), r"\1 gigahertz"),
    # Chemical formulas & common scientific shorthand
    (re.compile(r"\bCO2\b"), "carbon dioxide"),
    (re.compile(r"\bH2O\b"), "water"),
    (re.compile(r"\bO2\b"), "oxygen"),
    (re.compile(r"\bN2\b"), "nitrogen"),
    (re.compile(r"\bCH4\b"), "methane"),
    # Clean spoken spacing for dash/ellipsis pauses
    (re.compile(r"\s*—\s*"), ", "),
    (re.compile(r"\s*–\s*"), " to "),
)


def parse_pronunciation_notes(notes: list[str] | None) -> dict[str, str]:
    """Parse 'Term: spoken-guide' or 'Term (spoken-guide)' notes safely."""
    mapping: dict[str, str] = {}
    if not isinstance(notes, list):
        return mapping
    for entry in notes:
        raw = str(entry or "").strip()
        if not raw:
            continue
        # Match 'Term: phonetic' or 'Term -> phonetic'
        m = re.match(r"^([A-Za-z][A-Za-z0-9' -]{1,32})\s*(?::|->|=)\s*([A-Za-z][A-Za-z0-9' -]{1,48})$", raw)
        if not m:
            # Match 'Term (phonetic)'
            m = re.match(r"^([A-Za-z][A-Za-z0-9' -]{1,32})\s*\(([A-Za-z][A-Za-z0-9' -]{1,48})\)$", raw)
        if m:
            term = m.group(1).strip()
            spoken = m.group(2).strip()
            # Avoid substituting very short everyday words or IPA-only symbols
            if len(term) >= 4 and len(spoken) >= 3 and term.lower() != spoken.lower():
                mapping[term] = spoken
    return mapping


def expand_spoken_text(
    text: str,
    *,
    pronunciation_notes: list[str] | None = None,
    pronunciation_map: dict[str, str] | None = None,
) -> str:
    """Prepare spoken TTS text without altering displayed subtitles.

    Expands units, formulas, dashes, and optional pronunciation hints so
    Pocket TTS articulates technical terms naturally without stumbling.
    """
    out = str(text or "").strip()
    if not out:
        return ""
    for pattern, repl in DEFAULT_PRONUNCIATION_REPLACEMENTS:
        out = pattern.sub(repl, out)

    combined_map: dict[str, str] = {}
    if pronunciation_notes:
        combined_map.update(parse_pronunciation_notes(pronunciation_notes))
    if isinstance(pronunciation_map, dict):
        for k, v in pronunciation_map.items():
            ks, vs = str(k or "").strip(), str(v or "").strip()
            if len(ks) >= 3 and vs:
                combined_map[ks] = vs

    for term, spoken in combined_map.items():
        # Replace whole words case-insensitively
        out = re.sub(rf"\b{re.escape(term)}\b", spoken, out, flags=re.IGNORECASE)

    # Collapse stray whitespace and ensure clean sentence-final punctuation
    out = re.sub(r"\s+", " ", out).strip()
    if out and out[-1] not in ".!?":
        out += "."
    return out


def infer_segment_delivery(
    scene_index: int,
    total_scenes: int,
    text: str,
    explicit_intention: str | None = None,
) -> dict[str, Any]:
    """Select an honest delivery intention and its verified Pocket TTS controls."""
    clean_explicit = str(explicit_intention or "").strip().lower().replace(" ", "_")
    if clean_explicit in DELIVERY_INTENTION_PRESETS:
        intention = clean_explicit
    else:
        low = str(text or "").lower()
        if scene_index <= 1:
            intention = "curious"
        elif scene_index >= total_scenes:
            intention = "calm_conclusion"
        elif any(cue in low for cue in ("twist", "actually", "instead", "illusion", "surprise", "isn't", "not what")):
            intention = "dramatic_reveal"
        elif any(cue in low for cue in ("imagine", "picture", "wonder", "shimmer", "glow", "vast")):
            intention = "wonder"
        elif scene_index == max(2, total_scenes - 1):
            intention = "reflective"
        else:
            intention = "explanatory"

    preset = dict(DELIVERY_INTENTION_PRESETS[intention])
    return {
        "intention": intention,
        "tts_controls": {
            "temperature": preset["temperature"],
            "eos_threshold": preset["eos_threshold"],
            "frames_after_eos": preset["frames_after_eos"],
            "pause_after_ms": preset["pause_after_ms"],
        },
        "supported_by_engine": True,
        "engine_honesty_note": (
            "Pocket TTS uses --temperature, --eos-threshold, and --frames-after-eos "
            "plus punctuation/phrasing shaping; it has no native emotion SSML tags."
        ),
    }


def build_script_segments(
    narration: str,
    *,
    target_duration_seconds: float = 80.0,
    scene_count: int = 6,
    explicit_intentions: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Split narration into ordered storyteller segments with delivery metadata."""
    cleaned = str(narration or "").strip()
    if not cleaned:
        return []
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", cleaned)
        if s.strip()
    ]
    if not sentences:
        sentences = [cleaned]

    count = max(1, min(int(scene_count or 6), len(sentences)))
    roles = ("opening", "setup", "mechanism", "reveal", "perspective", "closing")
    sent_words = [max(1, len(s.split())) for s in sentences]
    total_words = max(1, sum(sent_words))

    # Balance sentences by cumulative word budget so an opening question like
    # "Why Does Ice Float on Water?" (6 words) groups cleanly with its immediate
    # setup sentence instead of creating a 5-word scene that fails Hook QA.
    segments: list[dict[str, Any]] = []
    cur = 0
    for idx in range(count):
        remaining_slots = count - idx
        if remaining_slots == 1:
            end = len(sentences)
        else:
            rem_words = sum(sent_words[cur:])
            target_w = rem_words / remaining_slots
            end = cur + 1
            acc = sent_words[cur]
            max_end = len(sentences) - (remaining_slots - 1)
            min_opening = 8 if (idx == 0 and rem_words >= 12) else 0
            while end < max_end:
                nxt_w = sent_words[end]
                # Keep full-length scripts balanced without splitting a tiny 4-sentence fixture awkwardly
                if (min_opening and acc < min_opening) or abs((acc + nxt_w) - target_w) <= abs(acc - target_w):
                    acc += nxt_w
                    end += 1
                else:
                    break
        seg_text = " ".join(sentences[cur:end]).strip()
        cur = end
        wc = len(seg_text.split())
        est_s = round(max(3.0, float(target_duration_seconds) * (wc / total_words)), 2)
        explicit = (
            explicit_intentions[idx]
            if isinstance(explicit_intentions, list) and idx < len(explicit_intentions)
            else None
        )
        delivery = infer_segment_delivery(idx + 1, count, seg_text, explicit_intention=explicit)
        segments.append({
            "segment_number": idx + 1,
            "role": roles[min(idx, len(roles) - 1)],
            "text": seg_text,
            "word_count": wc,
            "estimated_seconds": est_s,
            "delivery_intention": delivery["intention"],
            "tts_controls": delivery["tts_controls"],
        })
    return segments


def evaluate_readability(
    narration: str,
    *,
    title: str = "",
    hook: str = "",
) -> dict[str, Any]:
    """Screen a narration script for curious general-audience accessibility.

    Measures sentence rhythm, technical jargon with/without plain-language
    explanation, unexplained specialist acronyms, and generic cliché openings.
    """
    text = str(narration or "").strip()
    opening_probe = str(hook or text[:180]).strip()

    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", text)
        if s.strip()
    ]
    words = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", text)
    wc = len(words)
    sc = max(1, len(sentences)) if text else 0
    sent_lengths = [len(re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", s)) for s in sentences]
    avg_sent_words = round(sum(sent_lengths) / max(1, len(sent_lengths)), 1) if sent_lengths else 0.0
    max_sent_words = max(sent_lengths) if sent_lengths else 0
    overly_long = [
        {"sentence_index": idx + 1, "words": length, "excerpt": sentences[idx][:120]}
        for idx, length in enumerate(sent_lengths)
        if length > 26
    ]

    # Cliché detection on opening & full narration
    cliche_matches: list[str] = []
    for name, pattern in CLICHE_OPENING_PATTERNS:
        if pattern.search(opening_probe) or pattern.search(text[:220]):
            if name not in cliche_matches:
                cliche_matches.append(name)

    # Technical jargon & inline plain-language explanation check
    low_text = text.lower()
    terms_used: list[str] = []
    unexplained_terms: list[str] = []
    for term in sorted(SPECIALIST_JARGON_TERMS):
        if re.search(rf"\b{re.escape(term)}\b", low_text):
            terms_used.append(term)
            # Check the sentence containing the term and its immediate neighbor for plain explanation
            explained = False
            for idx, sent in enumerate(sentences):
                if term in sent.lower():
                    window = " ".join(sentences[max(0, idx - 1): min(len(sentences), idx + 2)]).lower()
                    if any(cue in window for cue in _PLAIN_EXPLANATION_CUES):
                        explained = True
                        break
            if not explained:
                unexplained_terms.append(term)

    # Unexplained specialist acronyms (all-caps 3-6 letters not in everyday list)
    raw_acronyms = sorted(set(re.findall(r"\b[A-Z]{3,6}\b", text)))
    unexplained_acronyms: list[str] = []
    for acr in raw_acronyms:
        if acr in COMMON_EVERYDAY_ACRONYMS:
            continue
        # Consider explained if preceded/followed by parenthetical or expansion phrase
        if re.search(rf"\({acr}\)|\b{acr}\s*\(|stands for|short for|known as {acr}|called {acr}", text):
            continue
        unexplained_acronyms.append(acr)

    # Transparent plain-language accessibility score [0..100]
    score = 100.0
    if avg_sent_words > 20.0:
        score -= min(20.0, (avg_sent_words - 20.0) * 2.5)
    score -= min(24.0, len(overly_long) * 6.0)
    score -= min(25.0, len(unexplained_terms) * 8.0)
    score -= min(18.0, len(unexplained_acronyms) * 6.0)
    score -= min(15.0, len(cliche_matches) * 8.0)
    if wc == 0:
        score = 0.0
    score = round(max(0.0, min(100.0, score)), 1)

    if score >= 80.0:
        grade = "ACCESSIBLE"
    elif score >= 60.0:
        grade = "MODERATE"
    else:
        grade = "DENSE"

    recommendations: list[str] = []
    if cliche_matches:
        recommendations.append(
            f"Replace generic opening cliché ({', '.join(cliche_matches)}) with a vivid concrete observation or puzzle."
        )
    if overly_long:
        recommendations.append(
            f"Break up {len(overly_long)} long sentence(s) (>26 words) into shorter spoken beats for natural narration."
        )
    if unexplained_terms:
        recommendations.append(
            f"Translate specialist term(s) immediately in plain everyday language: {', '.join(unexplained_terms[:5])}."
        )
    if unexplained_acronyms:
        recommendations.append(
            f"Spell out or explain specialist acronym(s) on first use: {', '.join(unexplained_acronyms[:5])}."
        )

    return {
        "title": str(title or "").strip(),
        "word_count": wc,
        "sentence_count": sc,
        "avg_sentence_words": avg_sent_words,
        "max_sentence_words": max_sent_words,
        "overly_long_sentences": overly_long,
        "cliche_opening_detected": bool(cliche_matches),
        "cliche_matches": cliche_matches,
        "technical_terms_used": terms_used,
        "unexplained_technical_terms": unexplained_terms,
        "unexplained_acronyms": unexplained_acronyms,
        "plain_language_score": score,
        "readability_grade": grade,
        "recommendations": recommendations,
        "requires_human_listening_review": True,
    }
