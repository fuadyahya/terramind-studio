# P0 — Production Audio Duration Gate Fix

## Scope
Fix the production audio QC path so explicit minimum/maximum duration settings are authoritative. The Director already forwards both configured bounds and the tolerance to `AudioEngine.run_full_pipeline`; the audio engine previously ignored those endpoints during Stage 5 QC and fell back to the legacy 5–120 second defaults.

## Behavior after fix
- Explicit min/max bounds are resolved once before TTS starts.
- The configured tolerance expands both endpoints. With configured bounds 100–130 seconds and tolerance 5 seconds, the measured final WAV must be within **95–135 seconds inclusive**.
- The same resolved bounds are passed to `quality_check`.
- `audio_metadata.json` records the requested values and effective QC bounds at the root and inside the quality-check report.
- `07_audio_report.json` continues to persist the AudioEngine result unchanged through the existing Director save path.
- Legacy single-target duration behavior and the default 5–120 second behavior remain supported.
- Invalid, partial, non-finite, zero/negative target values, inverted bounds, and negative/non-finite tolerances fail closed before TTS generation.

## Files
- `integrations/audio_engine.py`: strict bound resolution, single source of truth for the QC window, and persisted effective bounds.
- `tests/test_audio_duration_range.py`: boundary, compatibility, invalid-config, production-path, and metadata-persistence tests.

## Non-goals
No changes to P1 QA semantics, TTS provider/model selection, script generation, episode content, visual rendering, publishing, or existing audit artifacts.
