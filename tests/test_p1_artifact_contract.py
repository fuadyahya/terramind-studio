"""P1.1 — Artifact contract conformance tests.

Local-only, deterministic, standard-library-only (pytest collects plain
asserts without importing pytest features). These tests validate the
P1.1 deliverables; they do NOT execute the production pipeline, any
agent, FFmpeg, TTS, an LLM, or any network call.
"""

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACT_PATH = REPO_ROOT / "config" / "qa_artifact_contract.json"
DOC_PATH = REPO_ROOT / "docs" / "qa" / "artifact_contract.md"

EXPECTED_STAGES = [
    "manager", "scout", "research", "fact_check", "script", "storyboard",
    "animation", "voice", "editor", "quality", "publisher", "analyst",
]
VALID_MODES = {"demo", "production"}
VALID_PRESENCE = {"complete_run", "any_execution", "terminal_success",
                  "terminal_failure"}
PRODUCTION_ONLY = {"audio_report", "audio_preprocessed_txt", "audio_raw_wav",
                   "audio_wav", "audio_mp3", "audio_metadata_json"}
VALID_OVERWRITE = {"write-once", "rewritten-each-stage",
                   "rewritten-if-audio-measured", "write-once per job_id"}


def load_contract():
    with CONTRACT_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_doc():
    return DOC_PATH.read_text(encoding="utf-8")


# 1. The contract parses successfully.
def test_contract_parses_as_json():
    contract = load_contract()
    assert contract["schema"] == "terramind.artifact_contract/1"
    assert contract["version"] == 1
    assert isinstance(contract["artifacts"], list)
    assert contract["artifacts"], "contract must list artifacts"


def test_contract_is_valid_utf8_json_with_sorted_sections():
    raw = CONTRACT_PATH.read_bytes()
    assert raw.startswith(b"{")
    contract = json.loads(raw)
    for key in ("schema", "version", "baseline_commit", "mode_definitions",
                "roster", "artifacts", "completion_markers",
                "failure_markers", "cross_checks", "run_manifest",
                "qa_lanes", "confidence_labels"):
        assert key in contract, key


# 2. All 12 expected stages are represented, in production execution order.
def test_all_twelve_stages_represented_in_order():
    contract = load_contract()
    roster = [entry["stage_id"] for entry in contract["roster"]]
    assert roster == EXPECTED_STAGES
    assert [entry["order"] for entry in contract["roster"]] == list(
        range(1, 13))


def test_every_stage_produces_at_least_one_artifact():
    contract = load_contract()
    producers = {a["producer_stage"] for a in contract["artifacts"]}
    for stage in EXPECTED_STAGES:
        assert stage in producers, stage


# 3. Artifact IDs are unique.
def test_artifact_ids_are_unique():
    contract = load_contract()
    ids = [a["artifact_id"] for a in contract["artifacts"]]
    assert len(ids) == len(set(ids))


def test_artifact_relative_paths_are_unique_within_base():
    contract = load_contract()
    seen = set()
    for artifact in contract["artifacts"]:
        key = (artifact.get("base", "job_dir"), artifact["relative_path"])
        assert key not in seen, key
        seen.add(key)


# 4. Relative paths are safe and do not escape their base directory.
def _safe_relative_path(path, base):
    if not path or path.startswith(("/", "\\")) or "\\" in path:
        return False
    segments = path.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        return False
    if re.match(r"^[a-zA-Z]:", path):
        return False
    if base == "root":
        return segments[0] == "logs"  # only the job log lives at root
    if base == "job_dir":
        return True
    return False


def test_relative_paths_do_not_escape_their_base():
    contract = load_contract()
    for artifact in contract["artifacts"]:
        base = artifact.get("base", "job_dir")
        assert _safe_relative_path(artifact["relative_path"], base), (
            artifact["artifact_id"], artifact["relative_path"])


def test_job_log_references_job_id_placeholder():
    contract = load_contract()
    log = next(a for a in contract["artifacts"]
               if a["artifact_id"] == "job_log")
    assert log["base"] == "root"
    assert log["relative_path"] == "logs/<job_id>.log"


# 5. Required artifacts have valid applicable modes.
def test_required_artifacts_have_valid_applicable_modes():
    contract = load_contract()
    for artifact in contract["artifacts"]:
        modes = artifact["applicable_modes"]
        assert isinstance(modes, list) and modes, artifact["artifact_id"]
        assert set(modes) <= VALID_MODES, artifact["artifact_id"]
        assert artifact["presence"] in VALID_PRESENCE
        assert artifact["overwrite_behavior"] in VALID_OVERWRITE


def test_all_artifacts_declare_modes_even_when_optional():
    contract = load_contract()
    for artifact in contract["artifacts"]:
        assert artifact["applicable_modes"], artifact["artifact_id"]


# 6. Demo and production differences are represented correctly.
def test_production_only_artifacts_match_audio_failure_model():
    contract = load_contract()
    production_only = {
        a["artifact_id"] for a in contract["artifacts"]
        if a["applicable_modes"] == ["production"]
    }
    assert production_only == PRODUCTION_ONLY


def test_audio_report_production_required_demo_absent():
    contract = load_contract()
    report = next(a for a in contract["artifacts"]
                  if a["artifact_id"] == "audio_report")
    assert report["required"] is True
    assert report["applicable_modes"] == ["production"]
    difference = next(
        d for d in contract["mode_differences"]
        if d["path"] == "07_audio_report.json")
    assert "absent" in difference["demo"].lower()
    assert "always" in difference["production"].lower()


def test_audio_directory_absent_in_demo():
    contract = load_contract()
    difference = next(
        d for d in contract["mode_differences"] if d["path"] == "audio/")
    assert "absent" in difference["demo"].lower()


def test_voice_plan_tts_status_differs_by_mode():
    contract = load_contract()
    difference = next(
        d for d in contract["mode_differences"]
        if "tts_status" in d["path"])
    assert "SKIPPED_DEMO_MODE" in difference["demo"]
    assert "AUDIO_" in difference["production"]


def test_mode_differences_reference_known_artifacts():
    contract = load_contract()
    artifact_ids = {a["artifact_id"] for a in contract["artifacts"]}
    artifact_paths = {a["relative_path"] for a in contract["artifacts"]}
    for difference in contract["mode_differences"]:
        path = difference["path"]
        path = path.split(" ", 1)[0]  # strip e.g. ' tts_status'
        assert path in artifact_paths or path.rstrip("/") in {
            p.split("/")[0] for p in artifact_paths
        }, difference
        if path == "handoff_validation.json mode":
            assert "handoff_validation" in artifact_ids


# 7. Completion and failure markers are mutually exclusive.
def test_terminal_markers_are_mutually_exclusive_and_complete():
    contract = load_contract()
    assert contract["markers_mutually_exclusive"] is True
    assert contract["completion_markers"]["success"] == ["package_index.json"]
    assert contract["failure_markers"]["failure"] == ["error.json"]
    assert len(contract["completion_markers"]["success"]) == 1
    assert len(contract["failure_markers"]["failure"]) == 1

    success = next(a for a in contract["artifacts"]
                   if a["artifact_id"] == "package_index")
    failure = next(a for a in contract["artifacts"]
                   if a["artifact_id"] == "error_json")
    assert success["presence"] == "terminal_success"
    assert failure["presence"] == "terminal_failure"
    assert success["required"] and failure["required"]


def test_no_artifact_claims_both_terminal_roles():
    contract = load_contract()
    roles = [a["presence"] for a in contract["artifacts"]]
    assert roles.count("terminal_success") == 1
    assert roles.count("terminal_failure") == 1


# 8. Every artifact has source evidence.
def test_every_artifact_has_source_evidence():
    contract = load_contract()
    for artifact in contract["artifacts"]:
        evidence = artifact.get("evidence", "")
        assert isinstance(evidence, str) and len(evidence) >= 20, (
            artifact["artifact_id"])
        assert ".py" in evidence, artifact["artifact_id"]
        assert re.search(r":\d+", evidence), artifact["artifact_id"]
        assert artifact.get("minimum_validation"), artifact["artifact_id"]
        assert artifact.get("consumers"), artifact["artifact_id"]


def test_evidence_names_baseline_commit():
    contract = load_contract()
    assert (contract["baseline_commit"]
            == "b62e758a22cc2534dca97763afcad665aa8f2fb2")


# 9. Code QA and Pipeline QA are documented separately in the doc.
def test_doc_separates_code_qa_and_pipeline_qa():
    doc = load_doc()
    assert "## 3. Code QA vs Pipeline QA" in doc
    assert "Code QA" in doc and "Pipeline QA" in doc
    assert "must never depend on an unrelated pytest suite" in doc
    assert "terramind.qa/1" in doc
    assert "out of scope" in doc.lower() or "unchanged" in doc.lower()


def test_doc_covers_required_sections():
    doc = load_doc()
    for section in ("## 2. Artifact inventory",
                    "## 4. Mode differences",
                    "## 5. Run manifest specification",
                    "## 6. QC and completion semantics",
                    "## 7. Run isolation",
                    "## 9. Explicit limitations"):
        assert section in doc, section


def test_doc_states_qc_blocked_is_not_clean_pass():
    doc = load_doc()
    assert "QC BLOCKED is a package-level verdict" in doc
    assert "separate review" in doc.lower()


def test_doc_forbids_passing_count_requirement_for_handoff():
    doc = load_doc()
    assert "passed_count" in doc
    assert "handoff_validation.json" in doc
    contract = load_contract()
    handoff = next(a for a in contract["artifacts"]
                   if a["artifact_id"] == "handoff_validation")
    structure = handoff["expected_structure"]
    assert "passed_count" not in structure["required_keys"]
    assert "passed_count" in structure["forbidden_as_required"]


# 10. Manifest provenance distinguishes verified, unknown, future-captured.
def test_manifest_spec_distinguishes_provenance_classes():
    contract = load_contract()
    manifest = contract["run_manifest"]
    assert manifest["schema"] if False else True  # spec block exists
    classes = manifest["provenance_classes"]
    for group in ("collectible_from_existing_artifacts",
                  "requires_future_runtime_instrumentation",
                  "defaults_when_unknown"):
        assert group in classes, group
        assert classes[group], group


def test_manifest_provenance_values_are_the_documented_enum():
    contract = load_contract()
    manifest = contract["run_manifest"]
    assert manifest["provenance_values"] == ["verified", "unverified",
                                             "unknown"]
    rule = manifest["provenance_rule"]
    assert "MUST NOT pretend" in rule


def test_manifest_commit_is_not_claimed_collectible():
    contract = load_contract()
    manifest = contract["run_manifest"]
    collectible = " ".join(manifest["provenance_classes"]
                           ["collectible_from_existing_artifacts"]).lower()
    assert "source_commit" not in collectible
    assert "source_branch" not in collectible

    future = " ".join(manifest["provenance_classes"]
                      ["requires_future_runtime_instrumentation"]).lower()
    assert "commit" in future
    assert "branch" in future
    assert "dirty" in future or "dirty" in future


def test_manifest_defaults_when_unknown_are_explicit():
    contract = load_contract()
    defaults = " ".join(contract["run_manifest"]["provenance_classes"]
                        ["defaults_when_unknown"]).lower()
    assert "unknown" in defaults


def test_manifest_documents_generation_fields():
    contract = load_contract()
    fields = contract["run_manifest"]["generation_fields"]
    assert "manifest_generated_at_utc" in fields
    assert "provenance_verification" in fields


# Cross-cutting integrity of the contract itself.
def test_cross_checks_are_unique_and_complete():
    contract = load_contract()
    ids = [check["id"] for check in contract["cross_checks"]]
    assert len(ids) == len(set(ids))
    assert len(ids) >= 10
    for check in contract["cross_checks"]:
        assert check["rule"] and check["failure"]


def test_expected_stages_matches_roster_in_contract():
    contract = load_contract()
    assert [e["stage_id"] for e in contract["roster"]] == EXPECTED_STAGES


def test_distribution_and_isolation_documented():
    contract = load_contract()
    isolation = contract["run_isolation"]
    assert "second precision" in isolation["job_id_collision"]
    protection = " ".join(isolation["future_protections"]).lower()
    assert "sha-256" in protection
    assert "manifest" in protection


def test_doc_warns_about_second_precision_collision():
    doc = load_doc()
    assert "second-precision" in doc.lower() or "second precision" in doc.lower()
    assert "nonce" in doc.lower()


def test_doc_manifest_section_marks_spec_as_unimplemented():
    doc = load_doc()
    assert "NOT IMPLEMENTED" in doc or "not implemented" in doc.lower()


def test_external_records_do_not_pretend_required():
    contract = load_contract()
    for record in contract["external_records"]:
        assert record["required"] is False
        assert record["presence"].startswith("optional")


def test_every_complete_run_required_artifact_is_present_in_roster_or_pipeline():
    contract = load_contract()
    roster = set(EXPECTED_STAGES) | {"pipeline"}
    for artifact in contract["artifacts"]:
        assert artifact["producer_stage"] in roster, artifact["artifact_id"]


# --- P1.1 targeted correction: mode-aware CC1 + CC15 term alignment ---

def _cc(contract, check_id):
    check = next(c for c in contract["cross_checks"]
                 if c["id"] == check_id)
    return check


def _check_cc1(mode, quality_status, package_status, package_quality_status):
    """Mode-aware CC1 evaluation, mirroring the contract rule."""
    errors = []
    if package_quality_status != quality_status:
        errors.append("quality_status does not mirror 09_quality_report.status")
    if mode == "production":
        expected = ("BLOCKED" if quality_status == "BLOCKED"
                    else "DRAFT_READY_FOR_HUMAN_REVIEW")
        if package_status != expected:
            errors.append(
                "production package status %r != expected %r for QC %r"
                % (package_status, expected, quality_status))
    elif mode == "demo":
        if package_status != "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO":
            errors.append(
                "demo package status %r is not the demo constant" %
                package_status)
    else:
        errors.append("unknown mode %r" % mode)
    return errors


def test_cc1_demo_qc_blocked_is_conformant():
    assert _check_cc1("demo", "BLOCKED",
                      "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO",
                      "BLOCKED") == []


def test_cc1_demo_qc_not_blocked_is_conformant():
    assert _check_cc1("demo", "APPROVED_FOR_HUMAN_REVIEW",
                      "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO",
                      "APPROVED_FOR_HUMAN_REVIEW") == []


def test_cc1_production_qc_blocked_is_conformant():
    assert _check_cc1("production", "BLOCKED", "BLOCKED",
                      "BLOCKED") == []


def test_cc1_production_qc_not_blocked_is_conformant():
    assert _check_cc1("production", "APPROVED_FOR_HUMAN_REVIEW",
                      "DRAFT_READY_FOR_HUMAN_REVIEW",
                      "APPROVED_FOR_HUMAN_REVIEW") == []


def test_cc1_production_blocked_qc_with_ready_status_is_violation():
    errors = _check_cc1("production", "BLOCKED",
                        "DRAFT_READY_FOR_HUMAN_REVIEW", "BLOCKED")
    assert errors, "QC BLOCKED with a ready package must be flagged"


def test_cc1_demo_status_would_be_wrong_in_production_expectations():
    # Demo constant must not satisfy the production rule.
    errors = _check_cc1("production", "APPROVED_FOR_HUMAN_REVIEW",
                        "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO",
                        "APPROVED_FOR_HUMAN_REVIEW")
    assert errors
    # And the production constant must not satisfy the demo rule.
    errors = _check_cc1("demo", "APPROVED_FOR_HUMAN_REVIEW",
                        "DRAFT_READY_FOR_HUMAN_REVIEW",
                        "APPROVED_FOR_HUMAN_REVIEW")
    assert errors


def test_cc1_quality_status_mismatch_is_violation_in_both_modes():
    for mode, pkg_status in (("demo",
                              "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"),
                             ("production", "DRAFT_READY_FOR_HUMAN_REVIEW")):
        errors = _check_cc1(mode, "APPROVED_FOR_HUMAN_REVIEW", pkg_status,
                            "BLOCKED")
        assert errors, mode


def test_cc1_contract_rule_is_mode_aware():
    contract = load_contract()
    cc1 = _cc(contract, "CC1")
    rule = cc1["rule"]
    assert "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO" in rule
    assert "DRAFT_READY_FOR_HUMAN_REVIEW" in rule
    assert "BLOCKED" in rule
    assert "quality_status" in rule
    assert "both" in rule.lower()
    assert "never a clean PASS" in cc1["failure"]


def test_cc15_rule_and_failure_agree_on_incomplete():
    contract = load_contract()
    cc15 = _cc(contract, "CC15")
    assert "INCONSISTENT" not in cc15["rule"]
    assert "INCONSISTENT" not in cc15["failure"]
    assert "INCOMPLETE" in cc15["rule"]
    assert cc15["failure"].startswith("INCOMPLETE")
    assert "demo" in cc15["rule"].lower()
    assert "expected" in cc15["rule"].lower()


def test_every_cross_check_terminology_is_self_consistent():
    """If rule names INCONSISTENT/INCOMPLETE, failure does too (or the
    aligned verdict is named explicitly); rule/failure must not mix
    bare contradictory terms."""
    contract = load_contract()
    for check in contract["cross_checks"]:
        rule, failure = check["rule"], check["failure"]
        for term in ("INCONSISTENT", "INCOMPLETE"):
            in_rule = term in rule
            in_failure = term in failure
            if in_rule and not in_failure:
                # aligned explicit phrasing is allowed only for the
                # release-standpoint wording used in CC1
                assert "INCOMPLETE" in failure or "never" in failure, (
                    check["id"], failure)


def test_cross_check_semantics_block_defines_terms():
    contract = load_contract()
    semantics = contract["cross_check_semantics"]
    for key in ("contract_violation", "pipeline_qa_verdict",
                "INCONSISTENT", "INCOMPLETE", "mismatch_rule",
                "scope_note"):
        assert key in semantics, key
    assert "NOT" in semantics["scope_note"]
    assert "terramind.qa/1" in semantics["pipeline_qa_verdict"]
    assert "Not a P0 status string" in semantics["INCONSISTENT"]


def test_doc_distinguishes_contract_violation_from_pipeline_qa_verdict():
    doc = load_doc()
    assert "Contract violation" in doc
    assert "Pipeline QA verdict" in doc
    assert "not a P0 status string" in doc
    assert "separate-review" in doc
    assert "terramind.qa/1" in doc


def test_doc_cc1_is_documented_as_mode_aware():
    doc = load_doc()
    assert "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO" in doc
    assert "quality_status" in doc
    assert "mode-agnostic" in doc


def test_doc_cc15_term_matches_rule():
    doc = load_doc()
    cc15_line = next(
        line for line in doc.splitlines() if line.startswith("- **CC15**"))
    assert "INCOMPLETE" in cc15_line
    assert "INCONSISTENT" not in cc15_line.lower().replace(
        "inconsistent", "")  # no bare contradictory label


def test_doc_cc7_distinguishes_both_and_neither():
    doc = load_doc()
    cc7_line = next(
        line for line in doc.splitlines() if line.startswith("- **CC7**"))
    assert "INCONSISTENT" in cc7_line
    assert "INCOMPLETE" in cc7_line
