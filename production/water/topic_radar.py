"""TerraMind Water 4.0 Evolution — Topic Radar Engine.

Generates, evaluates, refreshes, deduplicates, and manages production-ready topic
suggestions across all 5 TerraMind pillars (Science, History, Technology, Psychology,
Phenomena).

Design commitments:
  - 5 suggestions per category (25 active suggestions by default), mixing evergreen
    wonder with emerging/timely educational angles.
  - Transparent weighted scoring across all 7 Part 4.4 dimensions:
      visual_potential, source_quality, novelty, trend_signals,
      educational_value, production_feasibility, historical_similarity.
  - Complete honesty: when no verified live trend API is configured, `trend_signals`
    is explicitly marked `UNAVAILABLE` (never fabricated!) and weights renormalize
    transparently across available signals.
  - Strict deduplication against existing jobs on disk, SQLite `production_jobs`,
    `topic_history`, saved/rejected/produced suggestions, and near-duplicate angles.
  - Atomic duplicate-click protection for One-Click Produce — NEVER auto-publishes.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from database import DatabaseManager

CATEGORIES: tuple[str, ...] = (
    "science",
    "history",
    "technology",
    "psychology",
    "phenomena",
)

CATEGORY_LABELS: dict[str, str] = {
    "science": "Science",
    "history": "History",
    "technology": "Technology",
    "psychology": "Psychology",
    "phenomena": "Phenomena",
}

VALID_STATUSES: frozenset[str] = frozenset({
    "SUGGESTED",
    "SAVED",
    "PRODUCING",
    "PRODUCED",
    "REJECTED",
    "ARCHIVED",
})

# Base transparent weights across the 7 scoring dimensions (sum = 1.00 when all 7 are live;
# renormalized honestly over available dimensions when `trend_signals` is UNAVAILABLE).
BASE_WEIGHTS: dict[str, float] = {
    "visual_potential": 0.22,
    "source_quality": 0.17,
    "novelty": 0.17,
    "trend_signals": 0.10,
    "educational_value": 0.14,
    "production_feasibility": 0.10,
    "historical_distinctness": 0.10,
}

_STOPWORDS = frozenset({
    "the", "and", "for", "that", "with", "from", "this", "what", "when", "where",
    "why", "how", "does", "did", "can", "are", "was", "were", "into", "over",
    "under", "about", "actually", "really", "ever", "your", "our", "its", "their",
    "have", "has", "not", "but", "you", "they", "make", "makes", "made",
    "use", "uses", "used", "using", "work", "works", "happen", "happens",
})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_topic(title: str) -> str:
    """Canonical lowercase alphanumeric topic key for deduplication."""
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", str(title or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def topic_tokens(text: str) -> set[str]:
    """Content-word stem set for semantic near-duplicate detection."""
    toks = set()
    for w in normalize_topic(text).split():
        if len(w) <= 2 or w in _STOPWORDS:
            continue
        # Light plural/suffix normalization
        if len(w) > 5 and w.endswith("ing"):
            w = w[:-3]
        elif len(w) > 4 and w.endswith("ed"):
            w = w[:-2]
        elif len(w) > 4 and w.endswith("es"):
            w = w[:-2]
        elif len(w) > 3 and w.endswith("s"):
            w = w[:-1]
        toks.add(w)
    return toks


def compute_topic_similarity(title_a: str, title_b: str) -> float:
    """Token Jaccard + containment similarity in [0.0, 1.0]."""
    na, nb = normalize_topic(title_a), normalize_topic(title_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = topic_tokens(na), topic_tokens(nb)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    jaccard = inter / max(1, union)
    containment = inter / max(1, min(len(ta), len(tb)))
    return round(max(jaccard, 0.85 * containment), 4)


# ---------------------------------------------------------------------------
# Deep Multi-Batch Curated Candidate Catalog (15+ per category = 75+ topics)
# Ensures 3+ consecutive full Refreshes always yield fresh, non-duplicate ideas
# backed by real scholarly domains and rich 2D visual storytelling potential.
# ---------------------------------------------------------------------------

def _entry(
    title: str,
    hook: str,
    synopsis: str,
    why_interesting: str,
    angle: str,
    visual_potential: float,
    source_quality: float,
    educational_value: float,
    feasibility: float,
    novelty_base: float,
    source_refs: list[str],
    bucket: str = "evergreen",
) -> dict[str, Any]:
    return {
        "title": title,
        "hook": hook,
        "synopsis": synopsis,
        "why_interesting": why_interesting,
        "narrative_angle": angle,
        "visual_potential": visual_potential,
        "source_quality": source_quality,
        "educational_value": educational_value,
        "production_feasibility": feasibility,
        "novelty_base": novelty_base,
        "source_refs": source_refs,
        "bucket": bucket,
    }


TOPIC_CANDIDATE_POOL: dict[str, list[dict[str, Any]]] = {
    "science": [
        _entry(
            "Why Do Volcanoes Erupt?",
            "Why can a silent snow-capped peak suddenly explode with the force of thousands of bombs?",
            "Follow buoyant magma from subducting ocean slabs through pressurized gas-charged chambers to explosive surface eruptions and island building.",
            "Turns hidden deep-Earth thermodynamics into a dramatic pressure-cooker story with unmistakable cause-and-effect visuals.",
            "Scale journey from quiet mountain village -> tectonic subduction cutaway -> rising gas-bubble physics -> stratospheric ash plume -> fertile new land.",
            96, 95, 94, 95, 88,
            ["USGS Volcano Hazards Program", "Smithsonian Global Volcanism Program", "Nature Geoscience"],
            "evergreen",
        ),
        _entry(
            "How Do Deep-Sea Hydrothermal Vents Support Life Without Sunlight?",
            "How do entire ecosystems thrive in pitch-black crushing ocean depths hotter than boiling water?",
            "Reveal chemosynthesis where mineral-rich black smokers feed specialized bacteria, giant tube worms, and metallic-shelled snails without a single photon.",
            "Flips the textbook rule that all life needs sunlight, using dramatic abyssal glow-vs-darkness documentary visuals.",
            "Surface sunlit reef -> abyssal plunge -> chimney mineral cutaway -> bacterial chemosynthesis loop -> tube worm symbiosis.",
            94, 94, 95, 92, 91,
            ["NOAA Ocean Exploration", "Woods Hole Oceanographic Institution", "Science Magazine"],
            "emerging",
        ),
        _entry(
            "Why Does Ice Float When Almost Every Other Solid Sinks?",
            "If ice sank like frozen wax or iron, Earth's oceans would freeze solid from the bottom up.",
            "Zoom into hydrogen bonds locking cooling water molecules into an open hexagonal crystal lattice that is less dense than liquid water.",
            "Connects an everyday glass of ice water directly to planetary habitability and molecular geometry.",
            "Ice cube in glass -> molecular zoom -> liquid tumbling vs hexagonal cage -> frozen lake insulating fish beneath.",
            93, 96, 95, 96, 86,
            ["Royal Society of Chemistry", "USGS Water Science School", "PNAS"],
            "evergreen",
        ),
        _entry(
            "How Do Trees Pull Water Over 100 Meters Against Gravity Without a Pump?",
            "A giant redwood lifts hundreds of liters of water above a 30-story building with zero moving parts.",
            "Explain the cohesion-tension mechanism: evaporation at microscopic leaf stomata pulls continuous hydrogen-bonded water columns up xylem tubes.",
            "Combines macro forest majesty with surprising capillary and negative-pressure physics.",
            "Redwood canopy establishing -> bark cutaway into xylem -> leaf stoma evaporation -> molecular water chain tension.",
            92, 95, 93, 93, 90,
            ["Nature Plants", "US Forest Service Botany", "Annual Review of Plant Biology"],
            "evergreen",
        ),
        _entry(
            "Why Do Fireflies Glow Without Burning Up?",
            "An incandescent bulb wastes 90% of its energy as heat, yet a firefly produces almost 100% cold light.",
            "Step inside the firefly lantern where luciferin, luciferase, ATP, and oxygen react cleanly to emit mating pulses with near-zero thermal waste.",
            "High visual contrast and crisp biochemical animation contrasting hot filaments against cold bioluminescence.",
            "Twilight meadow -> lantern cutaway -> luciferin-luciferase molecular lock -> oxygen trigger flash -> coded courtship signals.",
            95, 94, 92, 94, 89,
            ["Smithsonian Institution", "Annual Review of Biochemistry", "MIT Biology"],
            "evergreen",
        ),
        _entry(
            "How Do Ocean Currents Control Global Weather?",
            "Why is London far warmer than Canadian cities at the exact same latitude?",
            "Trace the global thermohaline conveyor belt driven by salt density, cold polar sinking, and wind gyres redistributing tropical heat.",
            "Global animated ocean ribbons + cutaway density sinking make climate dynamics instantly legible.",
            "Split map London vs Labrador -> surface warm Gulf Stream -> Arctic salt-freezing sink -> deep global conveyor loop.",
            93, 95, 95, 92, 87,
            ["NOAA Climate.gov", "NASA Earth Observatory", "IPCC Physical Science Basis"],
            "emerging",
        ),
        _entry(
            "Why Does Lightning Strike Faster Than You Can Blink Yet Split Into Branches?",
            "Before you even see a lightning bolt, an invisible stepped leader is already feeling its way through the sky.",
            "Break down storm-cloud charge separation, jagged ionized air channels, and the blistering return stroke heating air hotter than the Sun's surface.",
            "Natural high-contrast visual pacing from slow cloud charging to microsecond branched discharge.",
            "Storm anvil buildup -> ice-crystal charge collision -> downward stepped leader -> upward streamer connection -> thunder shockwave.",
            95, 94, 93, 93, 86,
            ["NOAA National Severe Storms Laboratory", "NASA Lightning Imaging Sensor", "AGU JGR Atmospheres"],
            "evergreen",
        ),
        _entry(
            "How Do Tardigrades Survive the Vacuum of Outer Space?",
            "A microscopic 'water bear' can be boiled, frozen near absolute zero, and exposed to space radiation—and wake up fine.",
            "Explore cryptobiosis and glass-like bioprotectant proteins (TDPs) that pause cellular decay when tardigrades dry into a resilient tun state.",
            "Unforgettable microscopic character subject + molecular glass-shield animation.",
            "Moss droplet zoom -> tardigrade silhouette -> dehydration into tun -> vitrified protein shield -> rehydration revival.",
            91, 93, 92, 90, 93,
            ["Molecular Cell", "ESA Astrobiology", "Current Biology"],
            "emerging",
        ),
        _entry(
            "Why Does Earth's Magnetic Field Flip Polarity?",
            "Every few hundred thousand years, a compass needle pointing north would slowly swing around to point south.",
            "Dive into Earth's swirling liquid-iron outer core geodynamo and see how paleomagnetic stripes on the seafloor preserve ancient reversals.",
            "Links deep planetary core fluid dynamics to seafloor stripes and space-weather shielding.",
            "Compass needle spinning -> planetary cutaway to outer core -> convective iron eddies -> mid-ocean ridge magnetic barcode.",
            94, 95, 94, 92, 92,
            ["NASA Science Geomagnetism", "USGS Geomagnetism Program", "Nature Earth & Environment"],
            "emerging",
        ),
        _entry(
            "How Do Migrating Birds Navigate Thousands of Kilometers Without GPS?",
            "Young songbirds fly solo across entire oceans to wintering grounds they have never seen before.",
            "Unpack avian magnetoreception—quantum-sensitive cryptochrome proteins in the retina, star-compass learning, and infrasound landmarks.",
            "Bridges sweeping aerial migration maps with mesmerizing retinal magnetic-field overlays.",
            "Coastal flock launch -> continental flight path -> eye cutaway to cryptochrome molecules -> geomagnetic field horizon overlay.",
            92, 92, 93, 90, 94,
            ["Nature", "Cornell Lab of Ornithology", "Journal of Experimental Biology"],
            "emerging",
        ),
        _entry(
            "Why Do Coral Reefs Turn Ghost White During Marine Heatwaves?",
            "A bleached coral isn't dead yet—it has just evicted the microscopic solar panels keeping it alive.",
            "Show the symbiotic exchange between coral polyps and colorful zooxanthellae algae, and how heat stress triggers reactive oxygen expulsion.",
            "Urgent, visually striking color-to-white transformation explaining reef ecology accurately.",
            "Vibrant reef wide -> single polyp cutaway -> algae sugar-for-shelter trade -> warm water stress -> expulsion and recovery window.",
            93, 96, 95, 93, 90,
            ["NOAA Coral Reef Watch", "Australian Institute of Marine Science", "Science"],
            "emerging",
        ),
        _entry(
            "How Does Sound Travel Four Times Faster Underwater Than in Air?",
            "A whale's song can cross an entire ocean basin, while your voice fades after one city block.",
            "Compare molecular spacing and bulk compressibility in gases vs liquids, plus the deep-ocean SOFAR sound channel that traps acoustic waves.",
            "Crystal-clear wave propagation split comparison across air molecules vs densely packed water molecules.",
            "Split screen diver & hiker -> molecular compression wave race -> deep ocean SOFAR refraction waveguide -> whale chorus.",
            91, 94, 92, 95, 88,
            ["NOAA Ocean Acoustics", "Acoustical Society of America", "MIT OpenCourseWare Physics"],
            "evergreen",
        ),
        _entry(
            "Why Are Snowflakes Almost Always Six-Sided Yet Rarely Identical?",
            "Every falling snowflake records the exact temperature and humidity of every cloud layer it passed through.",
            "Follow a hexagonal water-vapor seed crystal branching into plates and dendrites as microscopic air currents shift millisecond by millisecond.",
            "Iconic radial symmetry geometry paired with atmospheric descent storytelling.",
            "Winter sky zoom -> dust-speck ice prism -> six-corner growth instability -> temperature-humidity path chart -> twin crystal divergence.",
            94, 95, 91, 94, 87,
            ["Caltech SnowCrystals Research", "American Meteorological Society", "Physics Today"],
            "evergreen",
        ),
        _entry(
            "How Do Glaciers Carve Entire Mountain Valleys Like Slow-Motion Rivers?",
            "Solid ice looks rigid, yet under its own immense weight it flows like thick honey and grinds bedrock to powder.",
            "Demonstrate basal sliding, internal crystal deformation, plucking, and abrasion turning V-shaped river gorges into dramatic U-shaped glacial valleys.",
            "Time-lapse geological cutaway transformation with high visual clarity.",
            "Alpine icefield -> ice-pressure cross-section -> bedrock plucking & grinding -> retreating ice revealing U-valley & moraines.",
            92, 95, 93, 93, 88,
            ["National Snow and Ice Data Center", "USGS Glaciology", "Geological Society of America"],
            "evergreen",
        ),
        _entry(
            "Why Does Helium Make Your Voice Sound High-Pitched?",
            "Helium doesn't actually change how fast your vocal cords vibrate—it transforms the speed of sound inside your throat.",
            "Show how lower gas density triples sound speed, shifting vocal-tract resonant formants upward while leaving fundamental pitch intact.",
            "Debunks a universal myth with super clean acoustic standing-wave animation.",
            "Vocal cord vibration closeup -> air vs helium wave speed race -> vocal tract formant filter shift -> safety note on oxygen.",
            90, 95, 92, 94, 89,
            ["Acoustical Society of America", "American Journal of Physics", "MIT Physics Demos"],
            "evergreen",
        ),
    ],
    "history": [
        _entry(
            "How Did the Printing Press Spark an Information Revolution?",
            "Before 1450, copying a single book by hand took months—then metal movable type multiplied Europe's books from thousands to millions.",
            "Step inside Gutenberg's workshop to inspect oil-based ink, alloy type molds, wine-press mechanics, and the explosion of literacy and science.",
            "High-impact mechanical cutaway combined with Europe-wide network diffusion maps.",
            "Medieval scriptorium -> alloy punch & matrix closeup -> screw-press lever action -> city-by-city print map -> scientific revolution.",
            93, 96, 95, 94, 87,
            ["British Library", "Gutenberg Museum Mainz", "Cambridge University Press History"],
            "evergreen",
        ),
        _entry(
            "How Did Polynesian Wayfinders Cross the Pacific Without Instruments?",
            "Long before magnetic compasses reached Europe, Pacific navigators sailed thousands of miles across open ocean with pinpoint accuracy.",
            "Decode the star compass, ocean swell refraction patterns bouncing off distant islands, seabird flight corridors, and cloud-lagoon reflections.",
            "Breathtaking nocturnal star-dome + wave-interference animations over double-hulled canoes.",
            "Double-hulled canoe at dusk -> horizon star-compass wheel -> island swell-diffraction geometry -> seabird range rings -> landfall.",
            95, 94, 96, 92, 94,
            ["Polynesian Voyaging Society", "Smithsonian National Museum of Natural History", "University of Hawaii Press"],
            "emerging",
        ),
        _entry(
            "Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?",
            "Roman harbor piers have survived pounding saltwater waves for 2,000 years while modern seawalls crumble in decades.",
            "Zoom into volcanic ash (pozzolana) and hot-mixed lime clasts that actively recrystallize and self-heal microscopic cracks when seawater seeps in.",
            "Fresh MIT 2023+ materials-archaeology breakthrough with crisp cutaway chemistry.",
            "Roman seawall vs crumbling modern pier -> volcanic ash quarry -> hot-mixed lime clast microscopic view -> saltwater crack self-healing.",
            94, 96, 95, 95, 93,
            ["MIT News / Science Advances (2023)", "American Mineralogist", "Smithsonian Magazine"],
            "emerging",
        ),
        _entry(
            "How Did Ancient Mariners Solve the Deadly Longitude Problem?",
            "For centuries sailors could measure latitude from the Sun, but guessing east-west longitude wrecked entire fleets.",
            "Follow John Harrison's decades-long battle to invent a temperature-compensated marine chronometer that kept exact home-port time on pitching ships.",
            "Rich clockwork cutaway engineering + historical ocean-navigation stakes.",
            "1707 Scilly naval disaster map -> Earth rotation 15-deg/hour clock math -> brass pendulum failure at sea -> Harrison H4 balance spring.",
            93, 96, 95, 93, 90,
            ["Royal Museums Greenwich", "British Horological Institute", "National Maritime Museum"],
            "evergreen",
        ),
        _entry(
            "How Did the Silk Road Connect Empires Without a Single Highway?",
            "The Silk Road wasn't one paved road—it was a shifting relay network of oases, mountain passes, and monsoon sea lanes.",
            "Trace how silk, paper, spices, glass, algebra, and compasses moved hand-to-hand through caravanserais from Chang'an to Samarkand and Venice.",
            "Sweeping animated Eurasian route maps paired with material-culture exchange vignettes.",
            "Chang'an departure gate -> Taklamakan oasis caravanserai -> relay trade ledger -> maritime monsoon link -> ideas outlasting empires.",
            92, 95, 94, 92, 87,
            ["UNESCO Silk Roads Programme", "Metropolitan Museum of Art", "Oxford Research Encyclopedia"],
            "evergreen",
        ),
        _entry(
            "How Did Ancient Egyptians Align the Great Pyramid Within 0.05 Degrees of True North?",
            "Without a compass or telescope, Giza's builders aligned a 230-meter stone monument more accurately than the Greenwich Observatory.",
            "Examine the leading archaeoastronomical methods: tracking circumpolar stars with a plumb line (merkhet) and equinox solar shadow arcs.",
            "Clean geometric astronomy diagrams set against atmospheric dusk desert horizons.",
            "Giza plateau twilight -> compass vs true north comparison -> circumpolar twin-star plumb sighting -> equinox gnomon shadow line.",
            94, 93, 93, 94, 91,
            ["Nature Archaeoastronomy", "Journal of Ancient Egyptian Architecture", "Smithsonian"],
            "evergreen",
        ),
        _entry(
            "How Did the Antikythera Mechanism Predict Eclipses Over 2,000 Years Ago?",
            "Pulled from a Greek shipwreck in 1901, a corroded lump of bronze turned out to contain over 30 precision interlocking gears.",
            "Reconstruct the ancient analog astronomical computer tracking lunar anomalies, Olympic cycles, and Saros eclipse predictions via epicyclic gearing.",
            "Mesmerizing interlocking gearwork cutaway animation with authentic historical wonder.",
            "1901 sponge diver discovery -> X-ray CT scan slice -> differential bronze gear train -> lunar anomaly pin-and-slot -> eclipse dial.",
            96, 95, 95, 92, 94,
            ["Scientific Reports (UCL Antikythera Research Team)", "Nature", "National Archaeological Museum Athens"],
            "emerging",
        ),
        _entry(
            "How Did Medieval Islamic Scholars Preserve and Transform World Mathematics?",
            "Why do words like algebra, algorithm, and zero trace directly back to ninth-century Baghdad?",
            "Step into the House of Wisdom where Al-Khwarizmi synthesized Indian numerals and Greek geometry into systematic symbolic problem-solving.",
            "Connects historical manuscript culture to everyday modern computing and algorithms.",
            "Baghdad House of Wisdom courtyard -> Roman numerals vs Hindu-Arabic place value -> geometric balancing (al-jabr) -> Europe transmission.",
            91, 95, 95, 93, 90,
            ["British Library", "MacTutor History of Mathematics", "UNESCO"],
            "evergreen",
        ),
        _entry(
            "Why Did the Inca Empire Build Thousands of Kilometers of Mountain Roads Without Wheels?",
            "Stretching 40,000 km across the Andes, the Qhapaq Nan ran messages faster than European horses—purely on foot.",
            "Explore stepped stone causeways, braided-grass suspension bridges, chasqui relay runners, and knotted quipu accounting cords.",
            "Dramatic Andean vertical elevation profiles + ingenious suspension bridge engineering.",
            "Andean ridge wide -> stepped stone trail vs wheel limit -> woven ichu-grass bridge assembly -> chasqui runner relay + quipu knots.",
            93, 94, 94, 92, 93,
            ["Smithsonian National Museum of the American Indian", "UNESCO Qhapaq Nan", "Dumbarton Oaks"],
            "emerging",
        ),
        _entry(
            "How Did Ancient Aqueducts Deliver Fresh Water Over 90 Kilometers Using Only Gravity?",
            "Roman engineers kept water flowing across hills and valleys with a slope gentler than a bathtub drain.",
            "Show chorobates water-level surveying, underground tunnels, inverted pressure siphons, and multi-tiered stone arches supplying fountains and baths.",
            "Clean hydraulic elevation cutaway dispelling the myth that aqueducts were mostly tall bridges.",
            "Mountain spring source -> chorobates leveling tool -> 80% underground tunnel reality -> arched valley crossing -> urban distribution castellum.",
            94, 95, 94, 95, 88,
            ["Frontinus De Aquaeductu", "Archaeological Institute of America", "MIT Engineering History"],
            "evergreen",
        ),
        _entry(
            "How Did the Rosetta Stone Unlock 3,000 Years of Forgotten History?",
            "For fourteen centuries nobody on Earth could read Egyptian hieroglyphs—until a French scholar spotted royal names inside oval cartouches.",
            "Trace Jean-Francois Champollion's linguistic detective breakthrough comparing Greek, Demotic, and phonetic-plus-ideographic hieroglyphs.",
            "Visual puzzle-cracking narrative with animated cartouche symbol matching.",
            "1799 Nile delta trench -> three-script slab split view -> Ptolemy & Cleopatra cartouche alignment -> phonetic breakthrough.",
            91, 96, 94, 93, 88,
            ["The British Museum", "Oxford Egyptology", "Smithsonian"],
            "evergreen",
        ),
        _entry(
            "Why Did Salt Once Shape Trade Routes, Cities, and Empires?",
            "Before refrigeration, salt was the sole technology that kept armies fed and winter populations alive.",
            "Follow trans-Saharan salt caravans, Roman salarium logistics, and Venetian salt monopolies that funded maritime republics.",
            "Surprising everyday-object-to-geopolitics explainer with crisp trade maps.",
            "Kitchen salt shaker -> bacterial preservation closeup -> Saharan Taoudenni caravan -> Venice lagoon pans -> global trade empire.",
            89, 94, 92, 92, 89,
            ["Smithsonian History", "Cambridge Economic History", "UNESCO Timbuktu"],
            "evergreen",
        ),
        _entry(
            "How Did Early Seismoscopes in Han Dynasty China Detect Earthquakes Hundreds of Kilometers Away?",
            "In 132 CE, Zhang Heng built a bronze vessel ringed by eight dragons that dropped a ball pointing toward an unfelt distant quake.",
            "Illustrate the internal inverted pendulum mechanism sensitive to low-frequency P-waves and directional horizontal ground motion.",
            "Iconic historical artifact cutaway bridging history and geophysics.",
            "Han imperial court -> ornate bronze dragon vessel -> internal inverted pendulum cutaway -> distant tremor wave -> directional ball drop.",
            94, 93, 93, 94, 93,
            ["Seismological Society of America", "Needham Science and Civilisation in China", "USGS"],
            "emerging",
        ),
        _entry(
            "How Did the Telegraph Shrink Global Communication From Months to Minutes?",
            "In 1858, a copper cable laid across the Atlantic Ocean floor let two continents speak in real time for the first time in human history.",
            "Explain electromagnetic clickers, Morse variable-length coding, gutta-percha insulation, and signal dispersion across thousands of miles.",
            "Bridges maritime expedition adventure with crisp electrical engineering visuals.",
            "Sailing mail ship vs copper wire -> Morse frequency tree -> steamship cable laying -> Atlantic seafloor signal attenuation -> modern fiber.",
            91, 95, 93, 93, 88,
            ["IEEE History Center", "Smithsonian National Museum of American History", "Science Museum London"],
            "evergreen",
        ),
        _entry(
            "How Did Ancient Harappan Cities Engineer Covered Drainage 4,500 Years Ago?",
            "Long before Rome, Mohenjo-daro featured standardized bricks, private bathrooms, and gravity-graded brick sewers beneath gridded streets.",
            "Explore Indus Valley urban planning, inspection manholes, soak pits, and waterproof bitumen-lined Great Bath masonry.",
            "Under-told ancient engineering marvel with crisp isometric city cutaways.",
            "Indus river plain -> gridded street plan -> standardized 1:2:4 brick ratios -> house drain to street sewer cutaway -> Great Bath.",
            92, 94, 95, 92, 94,
            ["UNESCO Mohenjo-daro", "Harappa Archaeological Research Project", "Archaeological Survey of India"],
            "emerging",
        ),
    ],
    "technology": [
        _entry(
            "How Do GPS Satellites Pinpoint Your Location Using Einstein's Relativity?",
            "Without correcting for Einstein's general and special relativity, your phone's GPS would drift by over 10 kilometers every single day.",
            "Walk through atomic-clock trilateration from four satellites and show why weaker gravity in orbit speeds satellite clocks by 38 microseconds daily.",
            "Mind-blowing bridge between everyday smartphone navigation and spacetime physics.",
            "Phone blue dot on street -> 4-satellite sphere intersection -> nanosecond clock math -> orbital time dilation gauge -> drift corrected.",
            96, 97, 96, 95, 92,
            ["NASA Space Communications & Navigation", "GPS.gov", "Living Reviews in Relativity"],
            "evergreen",
        ),
        _entry(
            "How Does Fiber-Optic Glass Carry the Entire Internet Across Oceans?",
            "Over 98% of international internet traffic doesn't go through satellites—it flashes as laser pulses inside hair-thin glass under the sea.",
            "Demonstrate total internal reflection, wavelength-division multiplexing (stacking dozens of laser colors), and erbium optical amplifiers.",
            "Glowing internal laser bounce geometry + ocean-floor cable cross-section.",
            "Subsea cable map -> armored cable cutaway -> total internal reflection glass core -> multi-color laser multiplexing -> amplifier repeaters.",
            95, 96, 95, 95, 90,
            ["IEEE Spectrum", "TeleGeography Submarine Cable Map", "Bell Labs Technical Journal"],
            "evergreen",
        ),
        _entry(
            "How Do Lithium-Ion Batteries Store and Release Energy Thousands of Times?",
            "Inside your phone battery, trillions of lithium ions shuttle back and forth across microscopic layered shelves every time you plug it in.",
            "Animate graphite anode, cathode oxide lattice, separator membrane, and external electron circuit during charging vs discharging, plus dendrite aging.",
            "Ultra-clean cutaway ion shuttle choreography with immediate everyday relevance.",
            "Smartphone battery cutaway -> charging lithium ion migration -> electron circuit powering screen -> SEI layer & aging mechanics.",
            95, 96, 94, 96, 88,
            ["Nobel Prize in Chemistry 2019 Background", "DOE Battery Tech", "Nature Energy"],
            "evergreen",
        ),
        _entry(
            "How Does Public-Key Encryption Keep Passwords Safe on Public Wi-Fi?",
            "How can two strangers agree on a secret code while an eavesdropper listens to every single word they exchange?",
            "Visualize asymmetric trapdoor math (color-mixing / modular clock analogy) showing why multiplying huge primes is effortless while factoring is intractable.",
            "Turns abstract cryptography into intuitive visual color/clock mechanics.",
            "Cafe Wi-Fi eavesdropper -> padlock open/close asymmetry -> Diffie-Hellman color mixing -> prime multiplication trapdoor -> HTTPS shield.",
            93, 96, 95, 94, 91,
            ["NIST Cryptographic Standards", "MIT OpenCourseWare Cryptography", "RFC 8446 TLS 1.3"],
            "evergreen",
        ),
        _entry(
            "How Do Noise-Canceling Headphones Turn Sound Into Silence?",
            "Active noise canceling doesn't block roaring airplane engines—it fights sound with an exact upside-down twin wave.",
            "Trace external microphones, real-time DSP phase inversion in microseconds, destructive wave interference, and why steady hum cancels better than voices.",
            "Textbook destructive-interference animation grounded in a familiar airplane cabin scene.",
            "Airplane cabin rumble -> outer mic capture -> DSP wave inversion -> crest-meets-trough flatline -> passive seal for high frequencies.",
            94, 95, 93, 96, 90,
            ["IEEE Signal Processing", "Acoustical Society of America", "MIT Media Lab"],
            "evergreen",
        ),
        _entry(
            "How Does a Touchscreen Know Exactly Where Your Finger Is?",
            "Tap your phone screen with a plastic pen and nothing happens—tap with your fingertip and it responds to the millimeter.",
            "Reveal the invisible diamond grid of transparent ITO electrodes measuring tiny shifts in mutual electrostatic capacitance caused by your conductive skin.",
            "Micro-layered glass stack cutaway with live electric-field distortion animations.",
            "Finger vs stylus test -> multi-layer glass cutaway -> invisible diamond electrode grid -> electric field bending -> X/Y scan controller.",
            93, 95, 93, 95, 91,
            ["IEEE Sensors Journal", "MIT Technology Review", "Corning Materials Science"],
            "evergreen",
        ),
        _entry(
            "How Do Extreme Ultraviolet Machines Etch Circuits Smaller Than a Virus?",
            "Modern AI chips pack billions of transistors onto a fingernail by shooting tin droplets with lasers 50,000 times a second.",
            "Walk inside an EUV lithography scanner: molten tin plasma, ultra-flat Bragg mirrors in vacuum, photomask shadows, and photoresist etching.",
            "Cutting-edge 2025/2026 semiconductor marvel with jaw-dropping precision optics visuals.",
            "Silicon wafer scale -> molten tin droplet + CO2 laser pulse -> 13.5nm EUV mirror bounce -> nanoscale mask shadow -> etched finFET.",
            96, 95, 95, 92, 96,
            ["IEEE Spectrum", "SPIE Lithography Papers", "ASML / MIT Microsystems Tech"],
            "emerging",
        ),
        _entry(
            "How Does a Jet Engine Compress Freezing Air Into Supersonic Thrust?",
            "A modern turbofan swallows a squash-court worth of air every second and accelerates it smoothly enough to cross continents.",
            "Step through suck-squeeze-bang-blow inside a high-bypass turbofan: fan bypass airflow, multi-stage compressor, combustor ring, and turbine shaft.",
            "Iconic cutaway airflow + temperature-color gradient engineering explainer.",
            "Airliner takeoff -> nacelle cutaway -> 80% cold bypass thrust reveal -> compressor pressure cascade -> turbine feedback shaft.",
            95, 96, 94, 94, 89,
            ["NASA Glenn Research Center Beginner's Guide", "FAA Aviation Handbook", "MIT AeroAstro"],
            "evergreen",
        ),
        _entry(
            "How Do Solar Panels Convert Sunlight Directly Into Electricity?",
            "No turbines, no steam, no moving parts—just photons knocking silicon electrons across a one-way junction.",
            "Connect photovoltaic photon energy to band gaps, N/P silicon junction electric fields, and why single-junction cells hit the Shockley-Queisser limit.",
            "Clean atomic-to-rooftop visual continuity showcasing renewable physics.",
            "Sunlit rooftop array -> silicon cell cutaway -> photon liberating electron -> P-N junction one-way slide -> inverter to home grid.",
            93, 96, 94, 95, 87,
            ["NREL Solar Research", "DOE Energy Efficiency", "MIT Energy Initiative"],
            "evergreen",
        ),
        _entry(
            "How Do Large Language Models Predict the Next Word With Attention?",
            "An AI doesn't look up sentences in a database—it weighs relationships between every word at once inside high-dimensional geometry.",
            "Visually demystify tokens, vector embeddings, and self-attention spotlights connecting pronouns to distant nouns layer by layer.",
            "Timely high-curiosity topic made visually intuitive without hype or jargon.",
            "Prompt text -> token pieces -> word-meaning coordinate space -> attention beams linking context -> probability bar next-token pick.",
            93, 95, 96, 93, 95,
            ["Vaswani et al. 'Attention Is All You Need' (2017)", "Stanford CS224N", "3Blue1Brown / MIT CSAIL"],
            "emerging",
        ),
        _entry(
            "How Does MRI See Inside Your Body Without Harmful Radiation?",
            "Unlike X-rays, an MRI uses a magnet tens of thousands of times stronger than Earth's to listen to hydrogen atoms singing back.",
            "Animate proton spin alignment, radio-frequency tipping pulses, T1/T2 tissue relaxation differences, and magnetic gradient spatial slicing.",
            "Fascinating medical-physics animation turning invisible quantum spins into anatomical slices.",
            "Hospital MRI bore -> superconducting coil cutaway -> hydrogen proton spin alignment -> RF tip & echo -> soft-tissue contrast image.",
            94, 96, 95, 93, 91,
            ["National Institute of Biomedical Imaging (NIBIB)", "Radiological Society of North America", "MIT OCW"],
            "evergreen",
        ),
        _entry(
            "How Do Maglev Trains Float at 600 km/h With Zero Track Friction?",
            "When a train lifts completely off its rails, air resistance becomes the only thing holding it back.",
            "Compare electromagnetic suspension vs superconducting electrodynamic levitation, plus synchronized traveling magnetic guideway waves that propel the nose.",
            "Sleek futuristic motion-graphics cutaway of magnetic poles pulling and pushing in sync.",
            "Train station glide -> track cross-section -> superconducting figure-8 coil lift -> alternating guideway wave propulsion -> aerodynamic nose.",
            94, 94, 93, 94, 90,
            ["IEEE Vehicular Technology", "US Department of Energy Maglev", "JR Central Technical Reports"],
            "emerging",
        ),
        _entry(
            "How Do QR Codes Still Scan Even When a Third of the Pattern Is Torn Off?",
            "Tear off a corner of a QR code or place a logo right in the center, and your phone camera still decodes it instantly.",
            "Break down finder squares, timing strips, binary zig-zag packing, and Reed-Solomon polynomial error correction recovering missing bytes.",
            "Clever interactive-looking visual anatomy of an everyday grid everyone scans daily.",
            "Coffee shop scan -> 3 finder squares orientation -> mask pattern balancing -> Reed-Solomon checksum grid -> damaged block recovery.",
            92, 96, 94, 96, 93,
            ["ISO/IEC 18004 QR Standard", "MIT OpenCourseWare Coding Theory", "IEEE Information Theory"],
            "evergreen",
        ),
        _entry(
            "How Do Satellites Stay in Orbit Without Running Out of Fuel?",
            "Astronauts on the Space Station aren't floating because gravity disappeared—gravity there is still 90% as strong as on Earth.",
            "Illustrate Newton's cannonball: continuous free-fall matched to Earth's curvature at 7.8 km/s, drag decay in LEO, and geostationary altitude.",
            "Debunks the 'zero-gravity' misconception with ultra-clear orbital geometry.",
            "ISS window view -> gravity arrow reveal -> Newton's mountain cannonball arcs -> 7.8 km/s continuous miss -> LEO vs GEO rings.",
            95, 97, 95, 95, 89,
            ["NASA Orbital Mechanics Basics", "ESA Education", "MIT AeroAstro"],
            "evergreen",
        ),
        _entry(
            "How Does Solid-State Flash Memory Store Photos Without Any Power?",
            "Unplug a USB drive for years and every pixel of your photos is still waiting inside—trapped by quantum tunneling.",
            "Zoom into floating-gate / charge-trap memory cells where electrons cross an insulating oxide wall and remain locked representing 0s and 1s.",
            "Turns everyday SD cards and SSDs into an astonishing quantum-physics story.",
            "Thumb drive cutaway -> NAND array grid -> single charge-trap transistor -> quantum tunneling barrier -> multi-level voltage readout.",
            93, 95, 94, 94, 92,
            ["IEEE Solid-State Circuits", "Nature Electronics", "Stanford EE311"],
            "emerging",
        ),
    ],
    "psychology": [
        _entry(
            "Why Does Deja Vu Feel So Uncannily Real?",
            "Have you ever walked into a brand-new room and felt certain you already lived this exact second?",
            "Explore leading cognitive neuroscience models: temporal-lobe familiarity misfires and prefrontal conflict-checking verifying that the memory isn't real.",
            "Relatable universal human experience translated into clear cortical signal-checking visuals.",
            "Unfamiliar cafe doorway -> sensory input stream -> rhinal cortex false-familiarity ping -> frontal lobe fact-check -> healthy-brain insight.",
            92, 93, 94, 93, 91,
            ["Psychological Science", "Memory & Cognition (Akira O'Connor / Anne Cleary)", "APA"],
            "evergreen",
        ),
        _entry(
            "Why Does Time Seem to Speed Up as You Get Older?",
            "Why did a single summer at age eight feel endless, while an entire year in adulthood vanishes in a blink?",
            "Contrast proportional lifetime perception with memory-density encoding: novel experiences pack rich timestamps while familiar routines compress in recall.",
            "Emotional, deeply resonant concept with crisp timeline-compression graphics.",
            "Childhood summer vs adult calendar -> proportional fraction bars -> hippocampus novelty encoding -> routine compression -> creating dense memories.",
            93, 93, 95, 94, 90,
            ["European Review (Adrian Bejan)", "Trends in Cognitive Sciences", "Scientific American Mind"],
            "evergreen",
        ),
        _entry(
            "Why Do Humans Catch Yawns Just by Seeing Someone Else Yawn?",
            "Even reading the word 'yawn' right now might be quietly nudging your jaw to open.",
            "Examine social-empathy mirroring networks, brain-cooling / arousal-shift hypotheses, and why contagious yawning tracks social bonding across species.",
            "Immediate viewer engagement hook paired with expressive character-interaction shots.",
            "Subway commuter yawn -> visual cue chain reaction -> mirror-neuron empathy circuit -> chimpanzee & dog cross-species evidence -> vigilance sync.",
            92, 92, 92, 94, 89,
            ["Neuroscience & Biobehavioral Reviews", "Proceedings of the Royal Society B", "APA"],
            "evergreen",
        ),
        _entry(
            "How Does Your Brain Edit Out Your Own Blind Spot Every Waking Second?",
            "Right now there is a hole in the vision of both of your eyes where zero light is detected—yet you never notice it.",
            "Locate the optic-nerve exit on the retina and show how visual cortex predictive filling-in seamlessly paints patterns across the gap.",
            "Interactive perceptual discovery with vivid retinal cutaway + pattern-completion animations.",
            "Optical blind-spot reveal -> eye cutaway to optic disc -> missing photoreceptor gap -> cortical predictive brush -> binocular overlap.",
            95, 96, 95, 95, 92,
            ["Journal of Neuroscience", "National Eye Institute", "Vision Research"],
            "evergreen",
        ),
        _entry(
            "Why Do Songs Get Stuck in Your Head on Endless Loop?",
            "An 'earworm' hijacks your brain's phonological loop—especially when a melody is simple enough to hum yet has one surprising twist.",
            "Unpack involuntary musical imagery, the Zeigarnik effect of unfinished melodies, and why chewing gum or solving a puzzle clears the loop.",
            "Playful auditory-visual motif showing looping waveform ribbons in working memory.",
            "Headphone beat fading out -> phonological loop track -> melodic predictability sweet spot -> Zeigarnik gap -> cognitive reset switch.",
            90, 93, 92, 93, 91,
            ["Psychology of Aesthetics, Creativity, and the Arts", "Goldsmiths Music Mind & Brain", "APA"],
            "evergreen",
        ),
        _entry(
            "Why Do You Forget Why You Walked Into Another Room?",
            "Passing through a simple doorway tells your brain to file away the previous scene and open a fresh mental chapter.",
            "Explain the 'Doorway Effect' (event boundaries) where working memory segments continuous life into discrete spatial episodes.",
            "Super relatable daily mystery with clean room-to-room architectural scene transitions.",
            "Walking into kitchen blank -> event-boundary mental folder -> doorway threshold trigger -> spatial context refresh -> walking back cue.",
            93, 94, 94, 95, 92,
            ["Quarterly Journal of Experimental Psychology (Radvansky & Copeland)", "Nature Human Behaviour", "APA"],
            "evergreen",
        ),
        _entry(
            "How Does the Placebo Effect Trigger Real Chemical Changes Inside Your Brain?",
            "A sugar pill contains zero medicine—yet brain scans show it can release real endogenous opioids and calm pain pathways.",
            "Trace expectation circuits from prefrontal cortex to brainstem periaqueductal gray, plus open-label placebo findings and ethical medical limits.",
            "High-credibility mind-body neuroscience visualized through clear descending neural pathways.",
            "Clinical trial split -> prefrontal expectation signal -> descending pain-modulating pathway -> endogenous endorphin release -> honest limits.",
            92, 95, 95, 93, 91,
            ["Nature Reviews Neuroscience", "Harvard Program in Placebo Studies", "NIH NCCIH"],
            "emerging",
        ),
        _entry(
            "Why Does Your Brain Invent Vivid Stories While You Sleep?",
            "Every night during REM sleep, your visual and emotional centers light up almost like waking life—while your logic critic clocks out.",
            "Map REM acetylcholine surges, amygdala emotion processing, memory consolidation replay, and why prefrontal suppression makes absurd dream plots feel normal.",
            "Rich atmospheric night-to-neural cutaway exploring why dreams feel bizarre yet meaningful.",
            "Sleeping silhouette -> sleep-stage wave chart -> REM brainstem activation -> prefrontal critic dimming -> hippocampus memory weaving.",
            94, 95, 95, 94, 88,
            ["Nature Neuroscience", "Sleep Research Society", "Harvard Medical School Sleep Division"],
            "evergreen",
        ),
        _entry(
            "Why Are Human Memories Rewritten Every Single Time You Recall Them?",
            "Memory isn't a video file saved on a hard drive—every time you remember an event, you rebuild it from scratch.",
            "Explain reconsolidation: opening a memory makes neural synapses temporarily malleable so present mood and subtle suggestions quietly blend in.",
            "Transforms how viewers view eyewitness confidence and personal nostalgia.",
            "Video-file myth vs jigsaw puzzle -> synaptic trace reactivation -> reconsolidation open window -> detail drift -> cognitive guardrails.",
            92, 96, 96, 93, 92,
            ["Nature Reviews Neuroscience (Nader / Loftus)", "Psychological Review", "APS"],
            "evergreen",
        ),
        _entry(
            "Why Does Spotlight Attention Make Us Blind to Obvious Changes Right in Front of Us?",
            "You can stare straight at a scene while a giant background change happens—and completely miss it.",
            "Illustrate inattentional blindness and change blindness: your brain samples tiny foveal snapshots and stitches an illusion of complete detail.",
            "Great interactive-feeling split visual test explaining cognitive bandwidth limits.",
            "Busy street scene -> narrow foveal spotlight beam -> change-blindness flicker -> top-down prediction filter -> multitasking safety lesson.",
            93, 95, 94, 94, 90,
            ["Trends in Cognitive Sciences (Simons & Chabris)", "Vision Science", "APA"],
            "evergreen",
        ),
        _entry(
            "Why Does a Single Smell Instantly Unlock Memories From Decades Ago?",
            "Every other sense routes through a relay switchboard first—except smell, which plugs almost straight into emotion and memory.",
            "Compare visual/auditory thalamic routing against the olfactory bulb's direct highway into the amygdala and hippocampus (Proust effect).",
            "Crisp dual-pathway neural anatomy comparison with warm sensory storytelling.",
            "Fresh rain or bakery scent -> olfactory receptor cilia -> direct amygdala-hippocampus expressway -> vivid autobiographical recall.",
            93, 95, 94, 94, 91,
            ["Progress in Neurobiology", "Monell Chemical Senses Center", "Harvard Gazette Neuroscience"],
            "evergreen",
        ),
        _entry(
            "How Do Habits Rewire Effortful Decisions Into Automatic Autopilot?",
            "Once you learn to drive or tie your shoes, control shifts from your conscious planner deep into the basal ganglia.",
            "Break down the cue-routine-reward loop, dopaminergic prediction errors, and why replacing a routine works far better than sheer willpower.",
            "Actionable psychology grounded in real striatal circuit neuroscience.",
            "Morning coffee routine -> prefrontal overload vs basal ganglia shortcut -> cue-action-reward ring -> dopamine spike shift -> habit rewiring.",
            92, 95, 95, 94, 89,
            ["Annual Review of Neuroscience (Ann Graybiel, MIT)", "Nature Neuroscience", "APA"],
            "evergreen",
        ),
        _entry(
            "Why Does Your Own Recorded Voice Sound So Strange to You?",
            "When you speak, you hear a richer bass track vibrating straight through your skull bones—something nobody else ever hears.",
            "Contrast dual bone-plus-air conduction inside your head with pure air conduction captured by a microphone.",
            "Relatable acoustic-perceptual puzzle with super clear skull-wave cutaway visuals.",
            "Voice memo playback cringe -> air wave path -> jaw/skull bone-conduction bass boost -> frequency spectrum comparison -> perceptual shock.",
            91, 95, 92, 95, 90,
            ["Acoustical Society of America", "Journal of Voice", "Scientific American"],
            "evergreen",
        ),
        _entry(
            "Why Do We See Faces in Clouds, Cars, and Electrical Outlets?",
            "Your brain's fusiform face area fires in under 170 milliseconds—and it prefers a thousand false alarms over missing one real face.",
            "Explain pareidolia as an evolutionary survival bias tuned for social detection and rapid threat/expression reading.",
            "Playful visual examples paired with fast cortical face-template matching diagrams.",
            "Car grille & cloud silhouettes -> 170ms fusiform face area trigger -> evolutionary false-positive payoff matrix -> emotion perception.",
            93, 94, 93, 95, 91,
            ["Psychological Science (Palmer & Clifford)", "Current Biology", "MIT McGovern Institute"],
            "emerging",
        ),
        _entry(
            "Why Does Mental Fatigue Feel Physically Exhausting Even When Sitting Still?",
            "Six hours of intense focus barely changes total brain calories—yet your prefrontal cortex builds up chemical braking signals.",
            "Explore recent 2022+ neurobiology on lateral prefrontal glutamate accumulation, cognitive control cost, and why restorative rest clears decision fatigue.",
            "Modern, deeply relatable brain-chemistry explainer with crisp synapse balance visuals.",
            "Desk worker staring at screen -> myth of glucose depletion -> prefrontal synapse glutamate buildup -> effort-cost balance scale -> rest reset.",
            91, 93, 94, 92, 95,
            ["Current Biology (Wiehler et al., 2022)", "Trends in Cognitive Sciences", "INSERM Paris Brain Institute"],
            "emerging",
        ),
    ],
    "phenomena": [
        _entry(
            "Why Do Auroras Paint Neon Curtains Across Polar Skies?",
            "An aurora begins 150 million kilometers away when violent magnetic storms on the Sun hurl charged particles toward Earth.",
            "Follow solar-wind plasma funneled along Earth's magnetic poles colliding with high-altitude oxygen and nitrogen atoms to emit emerald and crimson photons.",
            "Spectacular high-contrast polar sky visuals paired with clear magnetosphere geometry.",
            "Solar flare ejection -> Earth magnetic shield funnel -> polar ionosphere collision -> green oxygen vs crimson altitude layers -> polar curtains.",
            97, 97, 95, 96, 89,
            ["NASA Heliophysics", "NOAA Space Weather Prediction Center", "ESA Space Weather"],
            "emerging",
        ),
        _entry(
            "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
            "You aren't hallucinating in the desert—your eyes are seeing real light from the blue sky bent upward by superheated air.",
            "Demonstrate refractive-index temperature gradients near hot sand curving light rays smoothly upward so your brain projects a sky-colored puddle onto the road.",
            "Clean optical ray-bending cross-section dispelling the hallucination myth.",
            "Shimmering highway puddle -> vertical air-temperature layers -> curving Snell's law light ray -> brain straight-line projection -> superior Fata Morgana.",
            94, 96, 94, 95, 90,
            ["Optical Society of America", "American Meteorological Society", "MIT Physics Optics"],
            "evergreen",
        ),
        _entry(
            "How Do Rogue Waves Rise 30 Meters Tall Out of a Calm Open Ocean?",
            "For centuries sailors' tales of sudden vertical walls of water were dismissed as myth—until an oil rig laser measured one in 1995.",
            "Show constructive wave-train superposition, opposing ocean currents focusing wave energy, and nonlinear modulational instability creating 'monsters of the sea'.",
            "Dramatic maritime scale visuals + crisp overlapping wave-interference curves.",
            "1995 Draupner North Sea platform -> normal swell spectrum -> constructive crest stacking -> Agulhas current focusing -> satellite wave alerts.",
            95, 95, 94, 94, 93,
            ["NOAA Ocean Service", "Nature Scientific Reports", "ESA Earth Observation"],
            "emerging",
        ),
        _entry(
            "Why Do Glowing Bioluminescent Waves Light Up Beaches at Night?",
            "Step into dark surf and electric-blue sparks burst around your ankles—triggered by trillions of microscopic ocean defenders.",
            "Reveal dinoflagellates (Noctiluca / Lingulodinium) flashing mechanosensitive bioluminescent 'burglar alarms' when wave shear distorts their cell membranes.",
            "Electric cyan-on-midnight aesthetic with captivating predator-decoy ecological twist.",
            "Midnight glowing shoreline -> droplet microscope zoom -> shear stress membrane ion flash -> luciferin glow -> 'burglar alarm' predator strategy.",
            96, 94, 93, 95, 92,
            ["Scripps Institution of Oceanography", "MBARI Bioluminescence", "Annual Review of Marine Science"],
            "evergreen",
        ),
        _entry(
            "How Do Starling Murmurations Move Like One Liquid Mind?",
            "Tens of thousands of birds twist and split in midair without a single leader and almost zero collisions.",
            "Unpack scale-free correlation rules discovered by physicists: each bird tracks only its 6 to 7 nearest neighbors so turn signals ripple across the flock in milliseconds.",
            "Mesmerizing collective-motion physics connecting biology and phase transitions.",
            "Dusk sky ribbon swarm -> falcon dive trigger -> 7-neighbor local rule inset -> scale-free ripple wave -> emergent liquid silhouette.",
            95, 95, 94, 93, 93,
            ["PNAS (Cavagna et al. StarFlag Project)", "Nature Physics", "Cornell Lab of Ornithology"],
            "emerging",
        ),
        _entry(
            "Why Does a Double Rainbow Reverse the Order of Its Colors?",
            "Look closely at the faint outer arc of a double rainbow and you'll notice red is on the inside instead of the outside.",
            "Trace single vs double internal reflections inside spherical raindrops, the 42-degree vs 51-degree exit angles, and Alexander's dark sky band between them.",
            "Precision geometric ray-tracing inside a glowing water droplet.",
            "Post-storm sky double arc -> raindrop 1-bounce ray (42 deg) -> raindrop 2-bounce flip (51 deg) -> Alexander's dark band -> full-circle view.",
            95, 97, 94, 96, 90,
            ["Atmospheric Optics", "NOAA SciJinks", "American Journal of Physics"],
            "evergreen",
        ),
        _entry(
            "Why Do Giant Glowing Rings Called 'Sprites' Flash Above Thunderstorms?",
            "High above lightning clouds at the edge of space, brief crimson jellyfish wider than a city flicker for just milliseconds.",
            "Explain mesospheric electrical breakdown triggered when massive positive cloud-to-ground strokes strip charge from the storm top and ignite nitrogen airglow.",
            "Rare, awe-inspiring upper-atmospheric phenomenon filmed from the ISS.",
            "ISS horizon view -> cloud-to-ground positive bolt -> quasi-electrostatic pulse upward -> 80km nitrogen red sprite bloom -> blue jets & elves.",
            96, 95, 94, 94, 95,
            ["NASA Spritacular Citizen Science", "ESA ASIM Observatory", "AGU Geophysical Research Letters"],
            "emerging",
        ),
        _entry(
            "How Do 'Sailing Stones' Glide Across Death Valley's Dry Lakebed?",
            "For 70 years, boulders weighing 300 kilograms left mysterious winding trails across flat desert mud—with nobody ever seeing them move.",
            "Show the 2014 GPS breakthrough: rare winter rain freezes into paper-thin windowpane ice sheets that break under gentle sun and push rocks with light wind.",
            "Classic real-world detective mystery solved by patient scientific instrumentation.",
            "Racetrack Playa stone trails -> 2014 GPS rock tracker -> shallow winter rain freeze -> sun-cracked ice panes -> steady wind-driven glide.",
            93, 96, 94, 94, 92,
            ["PLOS ONE (Norris et al., 2014)", "Scripps Institution of Oceanography", "National Park Service"],
            "evergreen",
        ),
        _entry(
            "Why Do Fire Tornadoes Spin Out of Extreme Wildfires?",
            "When an intense wildfire superheats dry air, rising updrafts can stretch ambient wind shear into a towering vortex of flame.",
            "Illustrate angular momentum conservation (ice-skater spin), buoyant pyro-convection columns, and why fire whirls jump firebreaks.",
            "High-impact fluid-dynamics explanation with clear vortex-stretching vectors.",
            "Wildfire front -> buoyant thermal updraft column -> crosswind shear curl -> vortex stretching spin-up -> pyrocumulonimbus plume.",
            93, 94, 93, 92, 91,
            ["PNAS Fire-Atmosphere Physics", "US Forest Service Fire Lab", "NOAA"],
            "emerging",
        ),
        _entry(
            "How Do Perfectly Hexagonal Basalt Columns Form Without Human Tools?",
            "Northern Ireland's Giant's Causeway looks carved by giant stonemasons—yet physics built all 40,000 hexagons purely by cooling lava.",
            "Demonstrate thermal contraction stress in thick cooling basalt flows, where 120-degree Y-junctions release the maximum fracture energy per crack length.",
            "Striking geometric nature explainer connecting lava thermodynamics to minimal-energy math.",
            "Giant's Causeway coast -> thick cooling lava flow -> shrinkage tension surface -> 90-to-120 deg crack evolution -> 3D hexagonal column stack.",
            95, 96, 94, 95, 92,
            ["Nature Communications (Goehring / Lamur)", "Geological Society of London", "UNESCO"],
            "evergreen",
        ),
        _entry(
            "Why Do Singing Sand Dunes Hum Like Low-Flying Airplanes?",
            "Walk down certain dry desert dunes and the entire slope begins booming in a pure musical note audible kilometers away.",
            "Explain synchronized grain-avalanche resonance: uniform round quartz sand grains shearing together generate coherent acoustic waveguides inside the dune.",
            "Sensory desert phenomenon turned into crystal-clear granular-physics animation.",
            "Sunlit desert ridge -> slipping sand avalanche -> uniform quartz grain collisions -> resonant frequency lock -> booming acoustic wave.",
            92, 94, 92, 93, 94,
            ["Physics of Fluids", "Caltech Granular Physics (Melany Hunt)", "PNAS"],
            "emerging",
        ),
        _entry(
            "How Do Underwater 'Brinicles' Freeze Seafloor Life in Seconds?",
            "Beneath Antarctic sea ice, an eerie icy finger of death grows downward toward the seabed, freezing everything it touches.",
            "Show how freezing sea ice rejects ultra-salty, sub-zero brine that sinks rapidly and freezes the warmer surrounding seawater around its outer sheath.",
            "Chilling polar-ocean documentary visuals with clear salinity-density physics.",
            "Antarctic ice shelf cutaway -> salt rejection pockets -> supercooled brine plume sinking -> hollow ice stalactite growth -> seabed frost web.",
            95, 94, 93, 94, 93,
            ["British Antarctic Survey", "NOAA Polar Oceanography", "Langmuir / Nature"],
            "evergreen",
        ),
        _entry(
            "Why Can a Tiny Moon Completely Cover the Massive Sun During a Total Solar Eclipse?",
            "The Sun is 400 times wider than the Moon—yet by cosmic coincidence it is also about 400 times farther away.",
            "Compare angular-diameter geometry, why annular vs total eclipses happen on elliptical orbits, and why tidal drift means future Earth will lose total eclipses.",
            "Breathtaking orbital geometry + diamond-ring corona showcase.",
            "Total eclipse corona -> 400x width vs 400x distance ratio -> Moon elliptical apogee/perigee -> umbra shadow path -> drifting lunar future.",
            96, 97, 95, 96, 89,
            ["NASA Eclipse Web Site", "ESA Astronomy", "Royal Astronomical Society"],
            "evergreen",
        ),
        _entry(
            "How Do Lenticular Clouds Hover Motionless Above Mountains in 100 km/h Winds?",
            "Smooth saucer-shaped clouds often mistaken for UFOs stay parked above mountain peaks even while fierce winds race straight through them.",
            "Animate standing mountain lee waves where moist air rises, cools past dew point to condense into droplets at the crest, and instantly evaporates descending.",
            "Clean aerodynamic standing-wave animation revealing why the cloud stands still while air flies through.",
            "Mountain saucer cloud -> laminar wind hitting peak -> standing wave crest condensation -> leeward evaporation -> continuous droplet conveyor.",
            94, 96, 94, 95, 91,
            ["NOAA National Weather Service", "UK Met Office", "American Meteorological Society"],
            "evergreen",
        ),
        _entry(
            "Why Do Some Lakes Explode With Invisible Clouds of Carbon Dioxide?",
            "In rare deep volcanic crater lakes, millions of tons of carbon dioxide stay quietly dissolved under water pressure like a sealed soda bottle.",
            "Explain limnic eruptions (Lake Nyos 1986), density stratification in tropical crater lakes, and the simple degassing fountain pipes engineers built to make them safe.",
            "Dramatic scientific mystery with a reassuring engineering-solution payoff.",
            "Quiet tropical crater lake -> deep CO2 volcanic seepage -> stratified pressure trap -> landslide trigger bubble cascade -> degassing pipe solution.",
            93, 95, 95, 93, 94,
            ["USGS Volcano Hazards / Lake Nyos", "Journal of Volcanology and Geothermal Research", "Smithsonian"],
            "emerging",
        ),
    ],
}


# ---------------------------------------------------------------------------
# Scoring, Deduplication, Live Discovery (Optional), and Lifecycle Manager
# ---------------------------------------------------------------------------

def collect_existing_topics(db: DatabaseManager, jobs_dir: Path | None = None) -> list[str]:
    """Gather every existing produced/started/historical topic from disk + SQLite."""
    seen: list[str] = []
    # 1. SQLite production_jobs & episodes & topic_history
    try:
        with db.transaction() as conn:
            for row in conn.execute("SELECT topic FROM production_jobs;").fetchall():
                if row["topic"]:
                    seen.append(str(row["topic"]))
            for row in conn.execute("SELECT title FROM episodes;").fetchall():
                if row["title"]:
                    seen.append(str(row["title"]))
            for row in conn.execute(
                "SELECT normalized_title, event_type FROM topic_history WHERE event_type IN ('PRODUCED', 'REJECTED', 'PRODUCING');"
            ).fetchall():
                if row["normalized_title"]:
                    seen.append(str(row["normalized_title"]))
    except Exception:
        pass

    # 2. Existing job directories on disk (in case any job hasn't been synced to DB yet)
    if jobs_dir and Path(jobs_dir).is_dir():
        for jdir in Path(jobs_dir).iterdir():
            if not jdir.is_dir():
                continue
            for fname in ("episode.json", "status.json", "production_report.json"):
                fp = jdir / fname
                if fp.is_file():
                    try:
                        data = json.loads(fp.read_text(encoding="utf-8"))
                        t = data.get("topic")
                        if t:
                            seen.append(str(t))
                            break
                    except Exception:
                        continue
    return seen


def _probe_crossref_scholarly_hits(topic: str, timeout: float = 2.5) -> int | None:
    """Optional lightweight live check against Crossref public metadata API (no API key needed)."""
    try:
        q = urllib.parse.urlencode({"query": topic, "rows": 2, "select": "DOI,title"})
        req = urllib.request.Request(
            f"https://api.crossref.org/works?{q}",
            headers={"User-Agent": "TerraMind-TopicRadar/4.0 (educational research)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return int((data.get("message") or {}).get("total-results") or 0)
    except Exception:
        return None


def score_topic_candidate(
    candidate: dict[str, Any],
    *,
    existing_topics: list[str],
    live_trend_score: float | None = None,
    live_scholarly_hits: int | None = None,
) -> dict[str, Any]:
    """Compute transparent 7-dimension weighted score without ever fabricating unavailable signals."""
    title = str(candidate["title"])
    max_sim = 0.0
    closest_existing = None
    for ex in existing_topics:
        sim = compute_topic_similarity(title, ex)
        if sim > max_sim:
            max_sim = sim
            closest_existing = ex

    historical_distinctness = round(max(0.0, (1.0 - max_sim) * 100.0), 1)
    visual_potential = round(float(candidate.get("visual_potential") or 85.0), 1)
    source_quality = round(float(candidate.get("source_quality") or 88.0), 1)
    source_avail = "CURATED_SCHOLARLY_REFS"
    if live_scholarly_hits is not None:
        if live_scholarly_hits >= 50:
            source_quality = min(99.0, round(source_quality + 2.0, 1))
            source_avail = f"LIVE_CROSSREF_VERIFIED ({live_scholarly_hits:,} works)"
        elif live_scholarly_hits > 0:
            source_avail = f"LIVE_CROSSREF_VERIFIED ({live_scholarly_hits} works)"

    novelty = round(max(10.0, float(candidate.get("novelty_base") or 85.0) - max_sim * 45.0), 1)
    educational_value = round(float(candidate.get("educational_value") or 90.0), 1)
    feasibility = round(float(candidate.get("production_feasibility") or 90.0), 1)
    source_refs = list(candidate.get("source_refs") or [])
    evidence_known = bool(source_refs) or (live_scholarly_hits is not None and live_scholarly_hits > 0)
    # 90-second single-mechanism narrative feasibility & general-audience clarity
    angle_text = str(candidate.get("narrative_angle") or "")
    beat_count = len([b for b in angle_text.split("->") if b.strip()]) if angle_text else 4
    duration_90s_feasibility = round(
        max(55.0, min(99.0, feasibility - max(0, beat_count - 5) * 4.0)),
        1,
    )
    general_audience_appeal = round(
        min(99.0, (visual_potential * 0.45 + educational_value * 0.55)),
        1,
    )
    production_ready = bool(evidence_known and duration_90s_feasibility >= 75.0)

    dims: dict[str, dict[str, Any]] = {
        "visual_potential": {
            "score": visual_potential,
            "base_weight": BASE_WEIGHTS["visual_potential"],
            "available": True,
            "reason": "Evaluated against Water 4.0 layered 2D storytelling, cutaways, and scale transitions.",
        },
        "source_quality": {
            "score": source_quality,
            "base_weight": BASE_WEIGHTS["source_quality"],
            "available": True,
            "reason": f"Backed by {len(source_refs)} reputable institutional/scholarly references ({source_avail}).",
        },
        "novelty": {
            "score": novelty,
            "base_weight": BASE_WEIGHTS["novelty"],
            "available": True,
            "reason": f"{str(candidate.get('bucket') or 'evergreen').title()} curiosity angle adjusted for catalog freshness.",
        },
        "trend_signals": {
            "score": round(float(live_trend_score), 1) if live_trend_score is not None else None,
            "base_weight": BASE_WEIGHTS["trend_signals"],
            "available": live_trend_score is not None,
            "status": "AVAILABLE" if live_trend_score is not None else "UNAVAILABLE",
            "reason": (
                "Verified live trend signal supplied."
                if live_trend_score is not None
                else "No live external trend/search-volume API configured; excluded from weighted sum (never fabricated)."
            ),
        },
        "educational_value": {
            "score": educational_value,
            "base_weight": BASE_WEIGHTS["educational_value"],
            "available": True,
            "reason": "Clear cause-and-effect explanation suited for curious general viewers without specialist jargon.",
        },
        "production_feasibility": {
            "score": duration_90s_feasibility,
            "base_weight": BASE_WEIGHTS["production_feasibility"],
            "available": True,
            "duration_90s_feasibility": duration_90s_feasibility,
            "general_audience_appeal": general_audience_appeal,
            "production_ready": production_ready,
            "reason": "Fits strict <=90s (75–85s target) vertical 9:16 general-audience explainer format on local CPU/Ollama/Pocket TTS.",
        },
        "historical_distinctness": {
            "score": historical_distinctness,
            "base_weight": BASE_WEIGHTS["historical_distinctness"],
            "available": True,
            "historical_similarity": max_sim,
            "closest_existing": closest_existing,
            "reason": (
                f"Distinct from all prior episodes (max similarity {max_sim:.2f})."
                if max_sim < 0.35
                else f"Moderate overlap ({max_sim:.2f}) with '{closest_existing}'."
            ),
        },
    }

    avail_weight_sum = sum(d["base_weight"] for d in dims.values() if d["available"])
    overall = 0.0
    for d in dims.values():
        if d["available"] and d["score"] is not None:
            eff_w = d["base_weight"] / max(1e-9, avail_weight_sum)
            d["effective_weight"] = round(eff_w, 4)
            overall += d["score"] * eff_w
        else:
            d["effective_weight"] = 0.0

    return {
        "overall_score": round(overall, 2),
        "visual_potential": visual_potential,
        "novelty_score": novelty,
        "historical_similarity": max_sim,
        "source_availability": source_avail,
        "trend_status": "AVAILABLE" if live_trend_score is not None else "UNAVAILABLE",
        "duration_90s_feasibility": duration_90s_feasibility,
        "general_audience_appeal": general_audience_appeal,
        "production_ready": production_ready,
        "suggested_angle_90s": angle_text or "Single focused mechanism explained clearly in <=90 seconds.",
        "score_breakdown": dims,
    }


class TopicRadarManager:
    """Persistent Topic Radar engine managing suggestion batches, refreshes, and One-Click Produce."""

    NEAR_DUPLICATE_THRESHOLD = 0.55

    def __init__(self, db: DatabaseManager, jobs_dir: Path | None = None):
        self.db = db
        self.jobs_dir = Path(jobs_dir) if jobs_dir else None

    def _excluded_titles(self, *, include_currently_suggested: bool = False) -> list[str]:
        titles = collect_existing_topics(self.db, self.jobs_dir)
        all_rows = self.db.list_topic_suggestions(include_archived=True, limit=1000)
        for row in all_rows:
            st = str(row.get("status") or "").upper()
            if st in ("PRODUCED", "PRODUCING", "REJECTED", "SAVED"):
                titles.append(str(row.get("title") or ""))
            elif include_currently_suggested and st in ("SUGGESTED", "ARCHIVED"):
                titles.append(str(row.get("title") or ""))
        return titles

    def _make_suggestion_id(self, category: str, title: str, batch_id: str) -> str:
        digest = hashlib.sha1(f"{category}:{normalize_topic(title)}:{batch_id}".encode("utf-8")).hexdigest()[:10]
        return f"tr_{category[:3]}_{digest}"

    def ensure_initial_suggestions(self, *, probe_live_sources: bool = False) -> list[dict[str, Any]]:
        """Guarantee 5 active suggestions per category (25 total) on first load."""
        existing = self.db.list_topic_suggestions(include_archived=False, limit=500)
        active_by_cat: dict[str, int] = {c: 0 for c in CATEGORIES}
        for row in existing:
            if row["status"] in ("SUGGESTED", "SAVED"):
                cat = str(row.get("category") or "")
                if cat in active_by_cat:
                    active_by_cat[cat] += 1

        missing_cats = [c for c in CATEGORIES if active_by_cat[c] < 5]
        if missing_cats:
            self.generate_batch(
                categories=missing_cats,
                per_category=5,
                replace_unsaved=False,
                probe_live_sources=probe_live_sources,
                target_fill=active_by_cat,
            )
        return self.list_active_suggestions()

    def generate_batch(
        self,
        *,
        categories: list[str] | tuple[str, ...] = CATEGORIES,
        per_category: int = 5,
        replace_unsaved: bool = True,
        probe_live_sources: bool = False,
        target_fill: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """Generate a genuinely fresh, non-duplicate batch of scored suggestions."""
        cats = [c.lower().strip() for c in categories if c.lower().strip() in CATEGORIES]
        if not cats:
            cats = list(CATEGORIES)

        # Record titles we must exclude BEFORE archiving current unsaved batch so Refresh
        # produces genuinely NEW suggestions rather than recycling the exact same 5 cards!
        excluded = self._excluded_titles(include_currently_suggested=replace_unsaved)
        prior_existing_for_scoring = collect_existing_topics(self.db, self.jobs_dir)

        archived_count = 0
        if replace_unsaved:
            for c in cats:
                archived_count += self.db.archive_unsaved_suggestions(category=c)

        batch_id = f"batch_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
        created_items: list[dict[str, Any]] = []
        now = _utc_now()

        for cat in cats:
            needed = per_category
            if target_fill is not None:
                needed = max(0, per_category - int(target_fill.get(cat, 0)))
            if needed <= 0:
                continue

            pool = list(TOPIC_CANDIDATE_POOL.get(cat) or [])
            chosen_for_cat: list[dict[str, Any]] = []
            # Pass 1: strictly exclude produced, rejected, saved, AND previously shown/archived suggestions
            for cand in pool:
                if len(chosen_for_cat) >= needed:
                    break
                title = cand["title"]
                if any(compute_topic_similarity(title, ex) >= self.NEAR_DUPLICATE_THRESHOLD for ex in excluded):
                    continue
                if any(compute_topic_similarity(title, ch["title"]) >= self.NEAR_DUPLICATE_THRESHOLD for ch in chosen_for_cat):
                    continue
                chosen_for_cat.append(cand)

            # Pass 2 (only if user has refreshed through the ENTIRE 15-topic category pool):
            # allow unproduced/unrejected archived evergreen ideas ONLY after excluding produced/rejected/saved
            if len(chosen_for_cat) < needed:
                hard_excluded = self._excluded_titles(include_currently_suggested=False)
                for cand in pool:
                    if len(chosen_for_cat) >= needed:
                        break
                    title = cand["title"]
                    if any(compute_topic_similarity(title, ex) >= self.NEAR_DUPLICATE_THRESHOLD for ex in hard_excluded):
                        continue
                    if any(compute_topic_similarity(title, ch["title"]) >= self.NEAR_DUPLICATE_THRESHOLD for ch in chosen_for_cat):
                        continue
                    chosen_for_cat.append(cand)

            for cand in chosen_for_cat:
                live_hits = _probe_crossref_scholarly_hits(cand["title"]) if probe_live_sources else None
                scored = score_topic_candidate(
                    cand,
                    existing_topics=prior_existing_for_scoring,
                    live_trend_score=None,
                    live_scholarly_hits=live_hits,
                )
                item = {
                    "suggestion_id": self._make_suggestion_id(cat, cand["title"], batch_id),
                    "batch_id": batch_id,
                    "category": cat,
                    "title": cand["title"],
                    "normalized_title": normalize_topic(cand["title"]),
                    "hook": cand["hook"],
                    "synopsis": cand["synopsis"],
                    "why_interesting": cand["why_interesting"],
                    "visual_potential": scored["visual_potential"],
                    "source_availability": scored["source_availability"],
                    "source_refs": list(cand.get("source_refs") or []),
                    "novelty_score": scored["novelty_score"],
                    "overall_score": scored["overall_score"],
                    "score_breakdown": scored["score_breakdown"],
                    "narrative_angle": cand["narrative_angle"],
                    "trend_status": scored["trend_status"],
                    "status": "SUGGESTED",
                    "job_id": None,
                    "created_at": now,
                    "updated_at": now,
                }
                created_items.append(item)
                excluded.append(cand["title"])

        if created_items:
            self.db.upsert_topic_suggestions(created_items)
            for item in created_items:
                self.db.record_topic_history(
                    suggestion_id=item["suggestion_id"],
                    normalized_title=item["normalized_title"],
                    category=item["category"],
                    event_type="SUGGESTED",
                    details={"batch_id": batch_id, "overall_score": item["overall_score"]},
                )

        return {
            "batch_id": batch_id,
            "categories_refreshed": cats,
            "archived_previous_count": archived_count,
            "generated_count": len(created_items),
            "suggestions": created_items,
            "trend_signal_note": (
                "Live external trend/search-volume API is not configured; trend_signals is marked "
                "UNAVAILABLE and excluded from score weights (never fabricated)."
            ),
        }

    def list_active_suggestions(
        self,
        *,
        category: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = self.db.list_topic_suggestions(category=category, status=status, include_archived=False, limit=300)
        return rows

    def set_status(self, suggestion_id: str, new_status: str, *, job_id: str | None = None) -> dict[str, Any]:
        st = str(new_status or "").upper().strip()
        if st not in VALID_STATUSES:
            raise ValueError(f"Unsupported topic suggestion status '{st}'.")
        existing = self.db.get_topic_suggestion(suggestion_id)
        if not existing:
            raise KeyError(f"Topic suggestion '{suggestion_id}' not found.")
        updated = self.db.update_topic_suggestion_status(suggestion_id, st, job_id=job_id)
        assert updated is not None
        self.db.record_topic_history(
            suggestion_id=suggestion_id,
            normalized_title=updated["normalized_title"],
            category=updated["category"],
            event_type=st,
            job_id=job_id or updated.get("job_id"),
            details={"previous_status": existing["status"], "new_status": st},
        )
        return updated

    def claim_for_production(self, suggestion_id: str) -> tuple[bool, dict[str, Any] | None, str]:
        """Atomically claim a SUGGESTED or SAVED topic for One-Click Produce (duplicate-click safe)."""
        existing = self.db.get_topic_suggestion(suggestion_id)
        if not existing:
            return False, None, "Topic suggestion not found."
        if existing["status"] == "PRODUCING":
            return False, existing, "This topic is already in production."
        if existing["status"] == "PRODUCED":
            return False, existing, "This topic has already been produced."
        if existing["status"] == "REJECTED":
            return False, existing, "Rejected topics cannot be sent directly to production."

        claimed = self.db.update_topic_suggestion_status(
            suggestion_id,
            "PRODUCING",
            expected_statuses=("SUGGESTED", "SAVED"),
        )
        if claimed is None:
            latest = self.db.get_topic_suggestion(suggestion_id)
            return False, latest, "Topic status changed concurrently; duplicate production blocked."

        self.db.record_topic_history(
            suggestion_id=suggestion_id,
            normalized_title=claimed["normalized_title"],
            category=claimed["category"],
            event_type="PRODUCING",
            details={"trigger": "one_click_produce", "auto_publish_allowed": False},
        )
        return True, claimed, "Claimed for production."

    def mark_produced(self, suggestion_id: str, job_id: str) -> dict[str, Any]:
        return self.set_status(suggestion_id, "PRODUCED", job_id=job_id)

    def revert_failed_production(self, suggestion_id: str, error: str) -> dict[str, Any] | None:
        existing = self.db.get_topic_suggestion(suggestion_id)
        if not existing or existing["status"] != "PRODUCING":
            return existing
        updated = self.db.update_topic_suggestion_status(suggestion_id, "SAVED")
        if updated:
            self.db.record_topic_history(
                suggestion_id=suggestion_id,
                normalized_title=updated["normalized_title"],
                category=updated["category"],
                event_type="PRODUCTION_FAILED",
                details={"error": str(error)[:300]},
            )
        return updated
