# Story Engine Implementation (`core/story_engine.py`, `agents/story_architect.py`)

## Overview
TerraMind Phase 2 introduces a first-class **Story Engine** supporting narrative and drama-driven vertical shorts (`pillar == "story"`) alongside science, history, space, psychology, and phenomena.

## 7 Supported Story Subtypes
1. `folk_tale` — Folklore / Oral Tradition (`TRADITIONAL_ACCOUNT`)
2. `myth_legend` — Myth / Legend (`TRADITIONAL_ACCOUNT`)
3. `historical_narrative` — Historical Narrative (`VERIFIED_FACT` anchored + `HISTORICAL_INTERPRETATION`)
4. `biography` — Biography / Human Profile (`VERIFIED_FACT` anchored + primary citations)
5. `moral_parable` — Moral Parable (`TRADITIONAL_ACCOUNT`)
6. `cultural_fable` — Cultural Fable (`TRADITIONAL_ACCOUNT`)
7. `original_drama` — Original Fictional Drama (`FICTIONAL_RECONSTRUCTION`)

## Epistemic Classifications
Every beat and `story_claims` entry carries one canonical classification:
- `VERIFIED_FACT`
- `TRADITIONAL_ACCOUNT`
- `HISTORICAL_INTERPRETATION`
- `FICTIONAL_RECONSTRUCTION`

## Fail-Closed Story QA (`evaluate_story_qa`)
- Rejects unverified historical or biographical claims when `scholarly_sources` are absent (`REJECT_UNVERIFIED_HISTORY`).
- Rejects deceptive framing that claims folklore or original drama is "100% scientifically proven" or literal documentary footage (`REJECT_DECEPTIVE_FRAMING`).
- Enforces 4–6 beat narrative arc completion and `<= 90s` target duration.
- Integrated into `production/water/pipeline.py` (`04a_story_blueprint.json` + `story_qa.json`).
