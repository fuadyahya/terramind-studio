# Multi-Agent Creative Architecture (`core/creative_orchestrator.py`)

## 21-Role Logical DAG
TerraMind formalizes 21 logical production, story, visual, audio, and governance roles in `LOGICAL_AGENT_GRAPH`, mapped cleanly onto the repository's existing modular runtime files without duplicating heavy orchestrators:
- **Discovery & Intake:** `TopicDiscoveryScout`, `TopicNoveltyDedupEvaluator`, `StudioDirectorBrief`, `TrendResearcher`
- **Research & Epistemic Verification:** `ScholarlyRetriever`, `SourceIntegrityVerifier`, `EvidenceGateEvaluator`, `FactChecker`, `PostScriptFactCheckQA`
- **Story Engine:** `StoryClassifier`, `StoryArchitect`, `EpistemicComplianceReviewer`
- **Script & Direction:** `Scriptwriter`, `VisualConceptMapper`, `AssetIntelligenceCurator`, `CreativeDirector`
- **Animation, Voice & Governance:** `AnimationModePlanner`, `LowPoly3DRenderer`, `VoiceDirector`, `PronunciationAudioQA`, `PublicationGatekeeper`

## CapabilityModelRouter
- Lightweight tasks (`topic_scoring`, `subtitle_timing`, `pronunciation_prep`, `metadata_packaging`, `claim_extraction_light`) route preferentially to local quantized Ollama (`qwen2.5:1.5b`) to preserve cloud quota.
- Complex synthesis/verification tasks (`research_synthesis`, `fact_verification`, `scriptwriting`, `story_architecture`, `storyboard_direction`) route through `MultiProviderManager` (`gemini -> groq -> openai -> ollama`).

## Post-Script Fact-Check QA (`verify_script_against_dossier`)
Runs automatically after `04_script.json` generation in `production/water/pipeline.py`, persisting `04b_post_script_fact_check.json` and blocking contradicted claim leakage (`CONTRADICTED_CLAIM_LEAK`) or severe research drift (`SCRIPT_DRIFTED_FROM_RESEARCH`).
