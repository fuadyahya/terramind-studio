"""Curated Viral Topic Bank & Gemini Idea Generator modeled on @ZelvaStudio's high-retention formula.

Selection criteria (all topics must satisfy all 4 viral hooks):
  1. Instant 1-second physical or shocking hook (zero slow encyclopedia intro)
  2. High-contrast caricature-friendly characters (underdog vs tyrant / system / nature)
  3. Rapid escalation with an unforgettable twist or reversal
  4. Concrete real-world payoff number that triggers comments & shares
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

CURATED_VIRAL_TOPICS: list[dict[str, Any]] = [
    {
        "id": "zelva_01_hideyoshi",
        "title": "How a Peasant Sandal-Bearer Unified All of Japan",
        "pillar": "history",
        "category": "Underdog & Empire",
        "hook_preview": "A terrifying warlord catches his peasant servant stuffing his sandals inside his shirt—and draws his sword.",
        "twist": "The sandals are warm; years later the servant avenges his lord in 11 days and rules all of Japan.",
        "visual_palette": "Cobalt samurai courtyards, crimson temple fire, golden Osaka Castle",
    },
    {
        "id": "zelva_02_zheng_yi_sao",
        "title": "The Pirate Queen Who Forced an Empire to Surrender",
        "pillar": "history",
        "category": "Underdog & Empire",
        "hook_preview": "A Qing imperial fleet corners a pirate flagship—only to realize they are surrounded by 1,800 pirate ships.",
        "twist": "A former boatwoman commands 70,000+ pirates, beats the navy, negotiates a full pardon, and retires rich.",
        "visual_palette": "Deep cobalt stormy sea, glowing red dragon sails, golden lanterns",
    },
    {
        "id": "zelva_03_juliane_koepcke",
        "title": "The 17-Year-Old Who Fell 3 Kilometers Into the Amazon and Walked Out",
        "pillar": "phenomena",
        "category": "Extreme Survival",
        "hook_preview": "Lightning rips a passenger plane apart mid-air, and a teenager plunges 10,000 feet still strapped to her seat.",
        "twist": "Using her biologist father's survival rule, she follows a stream for 11 days and becomes the sole survivor.",
        "visual_palette": "Electric midnight storm sky, emerald jungle canopy, sunlit river gold",
    },
    {
        "id": "zelva_04_victor_lustig",
        "title": "The Con Man Who Sold the Eiffel Tower Twice",
        "pillar": "psychology",
        "category": "Heist & Deception",
        "hook_preview": "Five scrap metal billionaires meet in a luxury Paris hotel to buy the Eiffel Tower in secret.",
        "twist": "The seller is a fake government official who pockets a suitcase of cash—and comes back months later to do it again.",
        "visual_palette": "1920s Parisian cobalt twilight, warm brass hotel lamps, towering iron lattice",
    },
    {
        "id": "zelva_05_vasili_arkhipov",
        "title": "The One Man Who Refused to Launch a Nuclear Torpedo",
        "pillar": "history",
        "category": "High-Stakes Tension",
        "hook_preview": "Depth charges rock a Soviet submarine in 1962. The captain screams: 'We're going to blast them now!'",
        "twist": "Two of three officers agree to fire a nuclear torpedo—only Vasili Arkhipov says 'No' and prevents World War III.",
        "visual_palette": "Claustrophobic steel-blue submarine hull, flashing crimson warning lights, sweat-streaked faces",
    },
    {
        "id": "zelva_06_tarrare",
        "title": "The 18th-Century Spy Who Could Swallow Almost Anything Alive",
        "pillar": "science",
        "category": "Bizarre Medical Mystery",
        "hook_preview": "A skinny French soldier eats a meal for 15 men in one sitting—and is still starving.",
        "twist": "Generals try using him as a living courier to swallow secret wooden boxes across enemy lines, until he gets caught.",
        "visual_palette": "Candlelit baroque tavern gold, dusty cobalt French uniforms, exaggerated comic expressions",
    },
    {
        "id": "zelva_07_emu_war",
        "title": "The Time Australia Sent Machine Guns Against 20,000 Emus—And Lost",
        "pillar": "history",
        "category": "Absurd History",
        "hook_preview": "Royal Australian Artillery trucks race across the outback firing machine guns at giant flightless birds.",
        "twist": "The emus split into guerrilla squads, outrun the trucks, and force the army to retreat after 9,860 rounds.",
        "visual_palette": "Burnt orange outback dust, cobalt sky, comical wide-eyed giant emus",
    },
    {
        "id": "zelva_08_frank_abagnale_escape",
        "title": "The Prisoner Who Escaped Alcatraz With Spoons and Paper-Mache Heads",
        "pillar": "psychology",
        "category": "Heist & Deception",
        "hook_preview": "A night guard shines his flashlight into a prison bunk—and realizes the sleeping inmate's head is made of soap and hair.",
        "twist": "Three inmates carved concrete with spoons, built a raincoat raft, and vanished into San Francisco Bay forever.",
        "visual_palette": "Cold slate-blue prison bars, harsh yellow flashlight cone, foggy bay waters",
    },
    {
        "id": "zelva_09_simo_hayha",
        "title": "The Tiny Farmer Who Terrified an Entire Army Without a Scope",
        "pillar": "history",
        "category": "Underdog & Survival",
        "hook_preview": "At minus 40 degrees, a 5-foot-3 Finnish farmer packs snow into his mouth so his breath won't give him away.",
        "twist": "Using iron sights so sunlight never glints off a lens, 'The White Death' stops division after division in 100 days.",
        "visual_palette": "Icy cobalt winter forest, blinding snow white, warm muzzle flash amber",
    },
    {
        "id": "zelva_10_chimpanzee_memory",
        "title": "Why a Chimpanzee Can Beat Every Human Genius in 0.2 Seconds",
        "pillar": "science",
        "category": "Mind-Blowing Science",
        "hook_preview": "Numbers 1 to 9 flash on a touchscreen for one-fifth of a second, then vanish into white squares.",
        "twist": "Human memory champions fail—while a young chimp named Ayumu taps every number in order effortlessly.",
        "visual_palette": "Crisp teal lab backdrop, glowing golden number tiles, expressive cartoon chimp vs stressed professor",
    },
    {
        "id": "zelva_11_mansa_musa",
        "title": "The King Who Accidentally Crashed Egypt's Economy by Being Too Generous",
        "pillar": "history",
        "category": "Underdog & Empire",
        "hook_preview": "A caravan of 60,000 people and 12,000 servants carrying solid gold bars marches straight into Cairo.",
        "twist": "Mansa Musa hands out so much free gold that prices explode for a decade—forcing him to borrow gold back at high interest.",
        "visual_palette": "Blazing Sahara gold dust, cobalt desert sky, sparkling mountains of coins",
    },
    {
        "id": "zelva_12_byford_dolphin",
        "title": "The Real-Life Ghost Ship Found With Warm Coffee Still on the Table",
        "pillar": "phenomena",
        "category": "Unsolved Mystery",
        "hook_preview": "Sailors board a drifting ship in the Atlantic: the sails are set, food is untouched, and not a single soul is aboard.",
        "twist": "Inside the Mary Celeste's cargo hold, leaking alcohol fumes may have triggered a panic that sealed the crew's fate.",
        "visual_palette": "Eerie midnight indigo ocean, warm lantern-lit wooden cabin, swirling mist",
    },
]


def get_curated_topics(pillar: str | None = None) -> list[dict[str, Any]]:
    """Return curated viral topics, optionally filtered by content pillar."""
    if not pillar or pillar.lower() in {"all", "semua"}:
        return list(CURATED_VIRAL_TOPICS)
    p = pillar.strip().lower()
    return [t for t in CURATED_VIRAL_TOPICS if t["pillar"] == p]


def generate_fresh_viral_topics_via_gemini(count: int = 6, focus: str = "any") -> list[dict[str, Any]]:
    """Ask Gemini API for fresh @ZelvaStudio-style high-retention viral topics."""
    from production.water.gemini_studio_api import _post_gemini_json

    prompt = f"""Generate {count} ultra-engaging, 100% real-world verified viral short-form video topic ideas
modeled on @ZelvaStudio's retro 2.5D animated storytelling shorts (bold caricature characters,
instant 1-second physical/shocking hook, crazy escalation/twist, unforgettable real number payoff).
Topic scope: {focus} (can mix crazy history, extreme survival, mind-blowing science, historic heists, or psychology).

Return ONLY a JSON array of objects, each with:
- "id": short snake_case id
- "title": punchy viral title (8-13 words)
- "pillar": one of "history", "science", "phenomena", "psychology", "technology"
- "category": short 2-3 word label (e.g. "Extreme Survival", "Heist & Deception")
- "hook_preview": 1-sentence 0:00-0:04 instant action hook
- "twist": 1-sentence crazy reversal or payoff number
- "visual_palette": concise 2.5D color/environment cue
"""
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.85,
            "responseMimeType": "application/json",
        },
    }
    model = os.environ.get("GEMINI_LITE_MODEL", "gemini-3.5-flash-lite")
    resp = _post_gemini_json(model, payload, timeout=60)
    parts = (((resp.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    raw = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
    data = json.loads(cleaned)
    if isinstance(data, dict) and isinstance(data.get("topics"), list):
        data = data["topics"]
    if not isinstance(data, list):
        raise RuntimeError("Gemini tidak mengembalikan daftar topik JSON.")
    return data[:count]
