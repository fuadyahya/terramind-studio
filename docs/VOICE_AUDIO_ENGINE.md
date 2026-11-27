# Voice & Audio Engine (`config/pronunciation_dictionary.json`, `core/voice_audio_engine.py`)

## Features Delivered
1. **Pronunciation Dictionary (`config/pronunciation_dictionary.json`):** Word/unit-boundary natural English expansions for acronyms, units, scientific terminology, and historical proper nouns (`CO2`, `JWST`, `mRNA`, `pozzolana`, `Pompeii`, `Coriolis`, `thermohaline`, `LUFS`, etc.).
2. **Emotional Voice Profiles (`EMOTIONAL_PROFILES`):** Dedicated rate/temperature/pause profiles across pillars (`curious_explainer`, `dramatic_storyteller`, `historical_chronicle`, `calm_reflection`, `urgent_hook`).
3. **Checkpointed Segment Synthesis (`synthesize_segments_incremental`):** Content-hashed per-segment manifests (`segments_manifest.json`) allow regenerating any individual segment (`regenerate_indices={idx}`) cleanly without re-synthesizing unchanged segments.
4. **FFmpeg Audio QA (`evaluate_audio_qa`):** Automated FFprobe + FFmpeg `loudnorm` / `volumedetect` / `silencedetect` verification checking sample rate, duration, integrated loudness (`~-16 LUFS`), true peak, clipping, and excessive silence.
