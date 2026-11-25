#!/usr/bin/env python3
"""P1.2 - Read-only Artifact Collector and Run Manifest Builder.

Inspects an existing TerraMind/Curiosity Lab job directory and builds a
``terramind.runmanifest/1`` manifest. This is an OFFLINE QA utility. It
never executes, imports or modifies the production pipeline; it never
calls an LLM, TTS, FFmpeg, the network, or any external service; and it
never writes to the inspected job directory.

Scope and non-goals
-------------------
The manifest is a collector product, NOT a Pipeline QA verdict. It:

  * never issues PASS/FAIL and never promotes a run to release-ready;
  * never fabricates provenance: the source commit, branch and worktree
    dirty flag are recorded as ``unknown`` / ``unverified`` because the
    production pipeline records none of them; the current git checkout
    is NEVER used as evidence of which code produced historical
    artifacts (see docs/qa/run_manifest.md and
    docs/qa/artifact_contract.md section 5.2);
  * collects artifact metadata, hashes and cross-check findings only.

Evidence vocabulary (mirrors terramind.artifact_contract/1):

  * ``INCONSISTENT`` - required evidence exists but contradicts other
    evidence (an artifact-level finding; not a P0 verdict string);
  * ``INCOMPLETE``   - evidence required to determine consistency is
    absent, unparseable or unusable (also not a P0 verdict string);
  * ``contract_violation`` - a finding label for non-conformance to the
    artifact contract; never, by itself, a terramind.qa/1 verdict.

Usage
-----
  python scripts/run_manifest.py --job-dir outputs/<job_directory> \\
      --output qa_reports/<job_id>/run_manifest.json [--overwrite]

Exit codes
----------
  0  a manifest was produced and written (findings are data, not exits)
  2  usage / I/O error (missing job directory, unreadable contract,
     output already exists without --overwrite, output would be written
     inside the source job directory, unwritable output path)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "terramind.runmanifest/1"
MANIFEST_VERSION = 1
GENERATOR = {"name": "scripts/run_manifest.py", "version": "1.0.0"}

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_DEFAULT = REPO_ROOT / "config" / "qa_artifact_contract.json"

CHUNK_SIZE = 64 * 1024
_PARSE_CAP_BYTES = 32 * 1024 * 1024   # JSON artifacts larger than this are not parsed
_TEXT_CAP_BYTES = 8 * 1024 * 1024     # text artifacts larger than this are not read for checks

# Terminal marker artifacts (contract completion_markers / failure_markers).
_SUCCESS_MARKER = "package_index.json"
_FAILURE_MARKER = "error.json"

_KNOWN_HANDOFF_STATUSES = {"PASS", "WARNING", "BLOCKED", "FAILED"}
_DEMO_STATUS_CONSTANT = "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"
_PRODUCTION_READY_STATUS = "DRAFT_READY_FOR_HUMAN_REVIEW"
_QC_BLOCKED = "BLOCKED"
_QC_APPROVED = "APPROVED_FOR_HUMAN_REVIEW"
_TTS_DEMO = "SKIPPED_DEMO_MODE"


class ManifestError(Exception):
    """Fatal collector error (usage / I/O). Maps to exit code 2."""


# ---------------------------------------------------------------------------
# Contract loading
# ---------------------------------------------------------------------------

def load_contract(path: Path | None = None) -> dict:
    contract_path = Path(path) if path is not None else CONTRACT_DEFAULT
    try:
        text = contract_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot read contract {contract_path}: {exc}")
    try:
        contract = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ManifestError(f"contract {contract_path} is not valid JSON: {exc}")
    if not isinstance(contract, dict):
        raise ManifestError(f"contract {contract_path} must be a JSON object")
    if contract.get("schema") != "terramind.artifact_contract/1":
        raise ManifestError(
            "contract schema is not terramind.artifact_contract/1: "
            + repr(contract.get("schema")))
    if not isinstance(contract.get("artifacts"), list) or not contract["artifacts"]:
        raise ManifestError("contract lists no artifacts")
    return contract


def _stage_order(contract: dict) -> dict:
    order = {}
    for entry in contract.get("roster", []):
        try:
            order[entry["stage_id"]] = int(entry["order"])
        except (KeyError, TypeError, ValueError):
            continue
    order.setdefault("pipeline", 99)
    return order


def ordered_artifacts(contract: dict) -> list[dict]:
    order = _stage_order(contract)
    return sorted(
        contract["artifacts"],
        key=lambda a: (order.get(a.get("producer_stage"), 98),
                       str(a.get("artifact_id", ""))),
    )


# ---------------------------------------------------------------------------
# Safe filesystem helpers
# ---------------------------------------------------------------------------

def _within(base: Path, candidate: Path) -> bool:
    """True iff candidate is base itself or contained in base (symlinks resolved)."""
    try:
        base_real = base.resolve(strict=False)
        cand_real = candidate.resolve(strict=False)
        return cand_real == base_real or base_real in cand_real.parents
    except OSError:
        return False


def _check_relative_path(rel: str) -> str | None:
    """Return an error string when the contract-relative path itself is unsafe."""
    if not rel or not isinstance(rel, str):
        return "empty path"
    if rel.startswith(("/", "\\")) or "\\" in rel:
        return "absolute or backslash path"
    if len(rel) >= 2 and rel[1] == ":":
        return "drive-letter path"
    parts = rel.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return "empty, dot or dot-dot segment"
    return None


def _sanitize_job_id(raw: str) -> tuple[str, bool]:
    cleaned = "".join(c for c in raw if (c.isalnum() or c in "._-"))
    return cleaned, cleaned != raw


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _safe_stat(path: Path):
    """Stat that follows symlinks (containment already verified by caller).

    Returns (stat_result, None) on success, (None, "missing") when the
    path is absent (including dangling symlinks), or (None, exc) on
    other I/O failure.
    """
    try:
        return path.stat(), None
    except FileNotFoundError:
        return None, "missing"
    except OSError as exc:
        return None, exc


def _read_capped(path: Path, cap: int) -> bytes | None:
    try:
        with path.open("rb") as handle:
            return handle.read(cap + 1)[:cap]
    except OSError:
        return None


def _utc_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_json_object(path: Path) -> tuple[dict | None, str | None]:
    raw = _read_capped(path, _PARSE_CAP_BYTES)
    if raw is None:
        return None, "unreadable"
    try:
        data = json.loads(raw)
    except Exception:
        return None, "malformed JSON"
    if not isinstance(data, dict):
        return None, "not a JSON object"
    return data, None


# ---------------------------------------------------------------------------
# Artifact collection
# ---------------------------------------------------------------------------

def _artifact_entry(spec: dict, job_dir: Path, root_dir: Path,
                    job_id: str | None) -> dict:
    entry = {
        "artifact_id": spec["artifact_id"],
        "producer_stage": spec.get("producer_stage"),
        "base": spec.get("base", "job_dir"),
        "relative_path": spec["relative_path"],
        "format": spec.get("format"),
        "contract_required": bool(spec.get("required", False)),
        "required": False,          # filled in by caller (mode-aware)
        "applicable_modes": list(spec.get("applicable_modes", [])),
        "presence": spec.get("presence"),
        "present": False,
        "status": "missing",
        "size_bytes": None,
        "sha256": None,
        "mtime_utc": None,
        "parse_ok": None,
        "zero_byte": False,
        "is_symlink": False,
        "reason": None,
    }

    rel = spec["relative_path"]
    base = entry["base"]

    if "<job_id>" in rel:
        if not job_id:
            entry["status"] = "skipped"
            entry["reason"] = "job_id could not be determined; log path not resolvable"
            return entry
        safe_id, was_changed = _sanitize_job_id(job_id)
        if was_changed:
            entry["reason"] = "job_id contained unsafe characters; sanitized for path resolution"
        rel = rel.replace("<job_id>", safe_id)
        entry["relative_path"] = rel

    path_error = _check_relative_path(rel)
    if path_error:
        entry["status"] = "unsafe_path"
        entry["reason"] = f"contract path rejected: {path_error}"
        return entry

    if base == "job_dir":
        base_dir = job_dir
    elif base == "root":
        base_dir = root_dir
    else:
        entry["status"] = "unsafe_path"
        entry["reason"] = f"unknown base {base!r}"
        return entry

    target = base_dir / rel
    entry["is_symlink"] = target.is_symlink()

    if not _within(base_dir, target):
        entry["status"] = "unsafe_path"
        entry["reason"] = "path resolves outside the permitted base directory"
        return entry

    st, stat_error = _safe_stat(target)
    if stat_error is not None:
        if stat_error == "missing":
            if entry["is_symlink"]:
                entry["status"] = "unreadable"
                entry["reason"] = "dangling symlink"
            else:
                entry["status"] = "missing"
                entry["reason"] = "absent"
        else:
            entry["status"] = "unreadable"
            entry["reason"] = f"stat failed: {stat_error}"
        return entry

    import stat as _stat
    if not _stat.S_ISREG(st.st_mode):
        entry["status"] = "unsupported_type"
        entry["reason"] = "not a regular file (directory, fifo, socket or device)"
        return entry

    entry["present"] = True
    entry["size_bytes"] = int(st.st_size)
    entry["zero_byte"] = st.st_size == 0
    entry["mtime_utc"] = _utc_from_ts(st.st_mtime)

    try:
        entry["sha256"] = _sha256_file(target)
    except OSError as exc:
        entry["status"] = "unreadable"
        entry["reason"] = f"hash failed: {exc}"
        return entry

    if entry["format"] == "json":
        if entry["zero_byte"]:
            entry["parse_ok"] = False
            entry["status"] = "zero_byte"
            entry["reason"] = "zero-byte file"
            return entry
        if entry["size_bytes"] and entry["size_bytes"] > _PARSE_CAP_BYTES:
            entry["parse_ok"] = None
            entry["reason"] = "exceeds parse size cap; existence/hash only"
            entry["status"] = "present"
            return entry
        raw = _read_capped(target, _PARSE_CAP_BYTES)
        if raw is None:
            entry["parse_ok"] = False
            entry["status"] = "unreadable"
            entry["reason"] = "unreadable for JSON parse"
            return entry
        try:
            json.loads(raw)
            entry["parse_ok"] = True
        except Exception:
            entry["parse_ok"] = False
            entry["status"] = "parse_error"
            entry["reason"] = "malformed JSON"
            return entry

    if entry["zero_byte"]:
        entry["status"] = "zero_byte"
        entry["reason"] = "zero-byte file"
        return entry

    entry["status"] = "present"
    return entry


# ---------------------------------------------------------------------------
# Run identity and provenance (never fabricated)
# ---------------------------------------------------------------------------

def _detect_mode(handoff: dict | None, package: dict | None) -> tuple[str, str]:
    """Return (mode_class, raw_mode). Production modes are provider strings."""
    raw = None
    if isinstance(handoff, dict):
        raw = handoff.get("mode")
    if (not isinstance(raw, str) or not raw.strip()) and isinstance(package, dict):
        raw = package.get("mode")
    if not isinstance(raw, str) or not raw.strip():
        return "unknown", "unknown"
    raw = raw.strip()
    return ("demo" if raw == "demo" else "production"), raw


def _derive_job_id(job_dir: Path, package: dict | None,
                   error: dict | None) -> tuple[str | None, str | None]:
    """job_id from artifacts when possible, else from the directory name."""
    for source in (package, error):
        if isinstance(source, dict):
            value = source.get("job_id")
            if isinstance(value, str) and value.strip():
                return value.strip(), "artifact"
    name = job_dir.name
    if "_" in name:
        head = name.split("_", 1)[0]
        if head:
            return head, "directory-name (INFERRED)"
    elif name:
        return name, "directory-name (INFERRED)"
    return None, None


# ---------------------------------------------------------------------------
# Cross-checks (artifact-level findings; never P0 verdicts)
# ---------------------------------------------------------------------------

def _check_result(check_id, outcome, detail, evidence=None):
    entry = {"id": check_id, "result": outcome, "detail": detail}
    if evidence:
        entry["evidence"] = evidence
    return entry


def _parsed_inputs(entries: list[dict], job_dir: Path, root_dir: Path) -> dict:
    """Parse safe text/JSON artifacts for cross-checks.

    Reads ONLY artifacts already validated as safe (status 'present'),
    so an unsafe symlink target is never followed here.
    """
    parsed: dict[str, object] = {}
    for entry in entries:
        if entry["status"] != "present":
            continue
        base = job_dir if entry["base"] == "job_dir" else root_dir
        target = base / entry["relative_path"]
        fmt = entry["format"]
        if fmt == "json":
            data, _error = _load_json_object(target)
            parsed[entry["relative_path"]] = data
        elif fmt in ("text", "srt", "text-log"):
            raw = _read_capped(target, _TEXT_CAP_BYTES)
            parsed[entry["relative_path"]] = (
                raw.decode("utf-8", errors="replace") if raw is not None else None)
    return parsed


def run_cross_checks(contract: dict, job_dir: Path,
                     parsed: dict, entries: list[dict],
                     mode_class: str) -> list[dict]:
    checks = []
    roster = [e["stage_id"] for e in contract.get("roster", [])]
    stage_set = set(roster)

    qc = parsed.get("09_quality_report.json")
    package = parsed.get("package_index.json")
    error = parsed.get("error.json")
    handoff = parsed.get("handoff_validation.json")
    script = parsed.get("04_script.json")
    voice_plan = parsed.get("07_voice_plan.json")
    audio_report = parsed.get("07_audio_report.json")
    storyboard = parsed.get("05_storyboard.json")
    subtitles_raw = parsed.get("subtitles_draft.srt")
    narration_txt = parsed.get("narration.txt")
    voiceover_txt = parsed.get("voiceover.txt")

    # ---- CC1: mode-aware QC/package consistency
    if qc is None and package is None:
        checks.append(_check_result(
            "CC1", "incomplete",
            "09_quality_report.json and package_index.json both absent/unparseable; cannot evaluate."))
    elif qc is None or package is None:
        missing = "09_quality_report.json" if qc is None else "package_index.json"
        checks.append(_check_result(
            "CC1", "incomplete", f"{missing} absent or unparseable; cannot evaluate."))
    else:
        problems = []
        qc_status = qc.get("status")
        pkg_status = package.get("status")
        pkg_quality = package.get("quality_status")
        if pkg_quality != qc_status:
            problems.append(
                f"package_index.quality_status ({pkg_quality!r}) != "
                f"quality_report.status ({qc_status!r})")
        if mode_class == "demo":
            if pkg_status != _DEMO_STATUS_CONSTANT:
                problems.append(
                    f"demo package status {pkg_status!r} is not "
                    f"{_DEMO_STATUS_CONSTANT!r}")
        elif mode_class == "production":
            expected = _QC_BLOCKED if qc_status == _QC_BLOCKED else _PRODUCTION_READY_STATUS
            if pkg_status != expected:
                problems.append(
                    f"production package status {pkg_status!r} != expected "
                    f"{expected!r} for QC status {qc_status!r}")
        else:
            problems.append("run mode unknown; mode-aware status rule not evaluable")
        if mode_class == "unknown":
            checks.append(_check_result(
                "CC1", "incomplete",
                "quality_status/QC compare only; mode unknown so package "
                "status rule was not evaluated. " + "; ".join(problems)))
        elif problems:
            checks.append(_check_result("CC1", "inconsistent", "; ".join(problems)))
        else:
            checks.append(_check_result(
                "CC1", "ok",
                f"mode={mode_class}; package status consistent with QC "
                f"({qc_status!r}); quality_status mirrors QC."))

    # ---- CC2: publishing safeguards
    if qc is None:
        checks.append(_check_result(
            "CC2", "incomplete",
            "09_quality_report.json absent/unparseable; cannot evaluate safeguards."))
    else:
        problems = []
        if qc.get("auto_publish_allowed") is not False:
            problems.append(
                f"auto_publish_allowed is {qc.get('auto_publish_allowed')!r}, must be false")
        blockers = qc.get("enforced_blockers")
        if not isinstance(blockers, list) or not blockers:
            problems.append("enforced_blockers is absent/empty; must be non-empty")
        elif mode_class in ("demo", "production"):
            minimum = 3 if mode_class == "demo" else 2
            if len(blockers) < minimum:
                problems.append(
                    f"enforced_blockers has {len(blockers)} entries; "
                    f"expected >= {minimum} in {mode_class}")
        if problems:
            checks.append(_check_result("CC2", "inconsistent", "; ".join(problems)))
        else:
            checks.append(_check_result(
                "CC2", "ok",
                "auto_publish_allowed is false; enforced_blockers non-empty."))

    # ---- CC3: handoff stage sequence
    if handoff is None:
        checks.append(_check_result(
            "CC3", "incomplete",
            "handoff_validation.json absent/unparseable; cannot evaluate stage sequence."))
    else:
        reports = handoff.get("reports")
        if not isinstance(reports, list):
            checks.append(_check_result(
                "CC3", "incomplete", "handoff reports is not a list; cannot evaluate."))
        else:
            stages = [r.get("stage") for r in reports if isinstance(r, dict)]
            problems = []
            unknown = [s for s in stages if s not in stage_set]
            if unknown:
                problems.append(f"unknown stage names: {sorted(set(map(str, unknown)))}")
            if stages != roster[:len(stages)]:
                problems.append("stage sequence is not a prefix of the 12-stage roster")
            statuses = [r.get("status") for r in reports if isinstance(r, dict)]
            bad_statuses = [s for s in statuses if s not in _KNOWN_HANDOFF_STATUSES]
            if bad_statuses:
                problems.append(f"unknown report statuses: {sorted(set(map(str, bad_statuses)))}")
            complete = package is not None
            if not problems and complete and stages != roster:
                problems.append("package_index.json present but handoff reports "
                                "do not cover the full roster")
            if problems:
                checks.append(_check_result("CC3", "inconsistent", "; ".join(problems)))
            else:
                detail = ("stage sequence covers the full 12-stage roster"
                          if complete else
                          "stage sequence is a prefix of the 12-stage roster")
                checks.append(_check_result("CC3", "ok", detail))

    # ---- CC4: handoff counters
    if handoff is None:
        checks.append(_check_result(
            "CC4", "incomplete",
            "handoff_validation.json absent/unparseable; cannot evaluate counters."))
    else:
        reports = handoff.get("reports")
        problems = []
        if not isinstance(reports, list):
            problems.append("reports is not a list")
        else:
            declared_count = handoff.get("agent_count")
            if isinstance(declared_count, bool) or not isinstance(declared_count, int):
                problems.append(f"agent_count {declared_count!r} is not an integer")
            elif declared_count != len(reports):
                problems.append(
                    f"agent_count ({declared_count}) != len(reports) ({len(reports)})")
            derived = {"PASS": 0, "WARNING": 0, "BLOCKED": 0, "FAILED": 0}
            for r in reports:
                if isinstance(r, dict) and r.get("status") in derived:
                    derived[r["status"]] += 1
            for key, derived_key in (("warning_count", "WARNING"),
                                     ("blocked_count", "BLOCKED"),
                                     ("failed_count", "FAILED")):
                declared = handoff.get(key)
                if isinstance(declared, bool) or not isinstance(declared, int):
                    problems.append(f"{key} {declared!r} is not an integer")
                elif declared != derived[derived_key]:
                    problems.append(
                        f"{key} ({declared}) != derived {derived[derived_key]}")
            if package is not None:
                total = sum(derived.values())
                if total != 12:
                    problems.append(
                        f"complete run but report status total is {total}, expected 12")
        if problems:
            checks.append(_check_result("CC4", "inconsistent", "; ".join(problems)))
        else:
            checks.append(_check_result("CC4", "ok", "handoff counters agree with reports."))

    # ---- CC5: error.json embedded snapshot vs standalone handoff
    if error is None:
        checks.append(_check_result(
            "CC5", "skipped",
            "error.json absent (no failure marker); nothing to cross-check."))
    elif handoff is None:
        checks.append(_check_result(
            "CC5", "incomplete",
            "error.json present but handoff_validation.json absent/unparseable."))
    else:
        embedded = error.get("handoff_validation")
        if not isinstance(embedded, dict):
            checks.append(_check_result(
                "CC5", "incomplete",
                "error.json carries no embedded handoff snapshot to compare."))
        else:
            problems = []

            def snapshot(reports):
                if not isinstance(reports, list):
                    return None
                return [(r.get("stage"), r.get("status"))
                        for r in reports if isinstance(r, dict)]

            standalone = snapshot(handoff.get("reports"))
            embedded_snap = snapshot(embedded.get("reports"))
            if standalone is None or embedded_snap is None:
                problems.append("reports missing or not a list in one of the files")
            elif standalone != embedded_snap:
                problems.append("embedded and standalone stage/status sequence differ")
            for key in ("warning_count", "blocked_count", "failed_count",
                        "revision_attempt_count", "execution_attempt_count"):
                if key in embedded and key in handoff:
                    if embedded.get(key) != handoff.get(key):
                        problems.append(
                            f"embedded {key} ({embedded.get(key)!r}) != "
                            f"standalone ({handoff.get(key)!r})")
            if problems:
                checks.append(_check_result("CC5", "inconsistent", "; ".join(problems)))
            else:
                checks.append(_check_result(
                    "CC5", "ok", "error.json embedded snapshot agrees with standalone handoff."))

    # ---- CC6: text artifacts mirror their JSON sources
    if parsed.get("narration.txt") is None or script is None \
            or parsed.get("voiceover.txt") is None or voice_plan is None:
        missing = [n for n, v in (("narration.txt", parsed.get("narration.txt")),
                                  ("04_script.json", script),
                                  ("voiceover.txt", parsed.get("voiceover.txt")),
                                  ("07_voice_plan.json", voice_plan)) if v is None]
        checks.append(_check_result(
            "CC6", "incomplete",
            "Cannot evaluate text/source equality; absent or unparseable: "
            + ", ".join(missing)))
    else:
        problems = []
        narration = script.get("narration")
        spoken = voice_plan.get("spoken_text")
        if isinstance(narration, str) and narration + "\n" != parsed["narration.txt"]:
            problems.append("narration.txt != 04_script.json narration + newline")
        if isinstance(spoken, str) and spoken + "\n" != parsed["voiceover.txt"]:
            problems.append("voiceover.txt != voice_plan.spoken_text + newline")
        if isinstance(narration, str) and isinstance(spoken, str):
            norm = lambda s: " ".join(s.split())
            if norm(narration) != norm(spoken):
                problems.append("normalized spoken_text differs from normalized narration")
        if problems:
            checks.append(_check_result("CC6", "inconsistent", "; ".join(problems)))
        else:
            checks.append(_check_result(
                "CC6", "ok", "narration.txt/voiceover.txt mirror their JSON sources."))

    # ---- CC7: terminal markers are mutually exclusive
    package_present = any(e["relative_path"] == _SUCCESS_MARKER and e["present"]
                          for e in entries)
    error_present = any(e["relative_path"] == _FAILURE_MARKER and e["present"]
                        for e in entries)
    if package_present and error_present:
        checks.append(_check_result(
            "CC7", "inconsistent",
            "Both package_index.json and error.json are present (contradictory "
            "terminal evidence)."))
    elif not package_present and not error_present:
        checks.append(_check_result(
            "CC7", "incomplete",
            "Neither package_index.json nor error.json is present (UNKNOWN "
            "terminal state from kill/crash; missing required marker)."))
    else:
        state = "complete" if package_present else "failed"
        checks.append(_check_result(
            "CC7", "ok", f"Exactly one terminal marker present ({state})."))

    # ---- CC8: QC BLOCKED is release-blocking (informational; P0 unchanged)
    if qc is not None and qc.get("status") == _QC_BLOCKED:
        checks.append(_check_result(
            "CC8", "informational",
            "QC status is BLOCKED: the run is release-blocked for publication "
            "even if all 12 handoff stages PASS. P0 verdict semantics are "
            "unchanged; this note never flips a verdict."))
    elif qc is None:
        checks.append(_check_result(
            "CC8", "incomplete",
            "09_quality_report.json absent/unparseable; QC release state unknown."))
    else:
        checks.append(_check_result(
            "CC8", "ok", "QC status is not BLOCKED."))

    # ---- CC10: subtitle cue count vs storyboard scenes
    scenes = None
    if isinstance(storyboard, dict):
        raw_scenes = storyboard.get("scenes")
        if isinstance(raw_scenes, list):
            scenes = [s for s in raw_scenes
                      if isinstance(s, dict)
                      and str(s.get("narration_segment", "")).strip()]
    if scenes is None or subtitles_raw is None:
        checks.append(_check_result(
            "CC10", "incomplete",
            "Storyboard scenes or subtitles_draft.srt absent/unparseable; "
            "cannot evaluate cue count."))
    else:
        cue_lines = sum(1 for line in str(subtitles_raw).splitlines() if "-->" in line)
        if cue_lines == len(scenes):
            checks.append(_check_result(
                "CC10", "ok", f"{cue_lines} SRT cues match {len(scenes)} narrated scenes."))
        else:
            checks.append(_check_result(
                "CC10", "inconsistent",
                f"{cue_lines} SRT cues != {len(scenes)} storyboard scenes with "
                "narration_segment."))

    # ---- CC11: embedded package summary completeness (complete runs only)
    if package is None:
        checks.append(_check_result(
            "CC11", "skipped", "No package_index.json (no complete run); not applicable."))
    else:
        summary = package.get("handoff_validation")
        if not isinstance(summary, dict):
            checks.append(_check_result(
                "CC11", "incomplete",
                "package_index.json carries no embedded handoff_validation summary."))
        else:
            problems = []
            agent_count = summary.get("agent_count")
            if agent_count != 12:
                problems.append(f"embedded agent_count is {agent_count!r}, expected 12")
            if "invalid_count" in summary and summary.get("invalid_count") != 0:
                problems.append(
                    f"embedded invalid_count is {summary.get('invalid_count')!r}; investigate")
            if problems:
                checks.append(_check_result("CC11", "inconsistent", "; ".join(problems)))
            else:
                checks.append(_check_result(
                    "CC11", "ok", "embedded summary reports 12 agents and invalid_count 0."))

    # ---- CC12: passed_count is never required from handoff (by construction)
    checks.append(_check_result(
        "CC12", "informational",
        "The collector never reads or requires passed_count from "
        "handoff_validation.json; that key is not part of the persisted "
        "structure (terramind.artifact_contract/1, cross_checks CC12)."))

    # ---- CC13: video/upload invariants
    if package is None:
        checks.append(_check_result(
            "CC13", "incomplete",
            "package_index.json absent; video_rendered/youtube_uploaded unverifiable."))
    else:
        problems = []
        if package.get("video_rendered") is not False:
            problems.append(f"video_rendered is {package.get('video_rendered')!r}, must be false")
        if package.get("youtube_uploaded") is not False:
            problems.append(f"youtube_uploaded is {package.get('youtube_uploaded')!r}, must be false")
        if problems:
            checks.append(_check_result("CC13", "inconsistent", "; ".join(problems)))
        else:
            checks.append(_check_result(
                "CC13", "ok",
                "video_rendered and youtube_uploaded are false (release invariant)."))

    # ---- CC14: log file association
    log_entry = next((e for e in entries if e["artifact_id"] == "job_log"), None)
    if log_entry is None:
        checks.append(_check_result("CC14", "skipped", "job_log artifact not in contract."))
    elif log_entry["status"] == "present":
        checks.append(_check_result(
            "CC14", "ok", f"job log located at {log_entry['relative_path']}."))
    else:
        checks.append(_check_result(
            "CC14", "incomplete",
            f"job log {log_entry['relative_path']} is "
            f"{log_entry['status']}: {log_entry.get('reason')}."))

    # ---- CC15: production audio report
    if mode_class == "demo":
        if audio_report is None:
            checks.append(_check_result(
                "CC15", "ok",
                "07_audio_report.json absent in demo mode (expected; "
                "tts_status must be SKIPPED_DEMO_MODE)."))
        else:
            checks.append(_check_result(
                "CC15", "informational",
                "07_audio_report.json present in demo mode; possible directory reuse."))
    elif mode_class == "production":
        if audio_report is None:
            checks.append(_check_result(
                "CC15", "incomplete",
                "07_audio_report.json absent in production; a required artifact "
                "is missing (engine never ran, file deleted, or a demo-origin "
                "directory reused)."))
        else:
            problems = []
            if not isinstance(audio_report.get("success"), bool):
                problems.append("audio report lacks boolean 'success'")
            if not isinstance(audio_report.get("quality_passed"), bool):
                problems.append("audio report lacks boolean 'quality_passed'")
            if problems:
                checks.append(_check_result("CC15", "incomplete", "; ".join(problems)))
            else:
                checks.append(_check_result(
                    "CC15", "ok",
                    "07_audio_report.json present with success/quality_passed."))
    else:
        checks.append(_check_result(
            "CC15", "incomplete",
            "Run mode unknown; production-only audio requirement not evaluable."))

    # ---- CC16: referenced audio artifact resolves inside the job dir
    if package is None:
        checks.append(_check_result(
            "CC16", "incomplete", "package_index.json absent; cannot resolve references."))
    else:
        ref = package.get("voiceover_audio_path")
        if not isinstance(ref, str) or not ref.strip():
            checks.append(_check_result(
                "CC16", "informational",
                "voiceover_audio_path absent; nothing referenced to resolve."))
        else:
            candidate = Path(ref)
            if not candidate.is_absolute():
                candidate = job_dir / ref
            if not _within(job_dir, candidate):
                checks.append(_check_result(
                    "CC16", "inconsistent",
                    f"voiceover_audio_path {ref!r} resolves outside the job directory."))
            else:
                st, exc = _safe_stat(candidate)
                if exc is not None or not candidate.is_file():
                    checks.append(_check_result(
                        "CC16", "incomplete",
                        f"voiceover_audio_path {ref!r} does not exist."))
                elif st.st_size == 0:
                    checks.append(_check_result(
                        "CC16", "incomplete",
                        f"voiceover_audio_path {ref!r} is zero bytes."))
                else:
                    checks.append(_check_result(
                        "CC16", "ok",
                        f"voiceover_audio_path resolves inside the job directory "
                        f"({st.st_size} bytes)."))

    # ---- CC9: nothing to verify (revision is legitimate)
    checks.append(_check_result(
        "CC9", "skipped",
        "05_storyboard.json may be written twice (duration refit); the final "
        "content is authoritative. Revision is legitimate, not an error."))

    return checks


# ---------------------------------------------------------------------------
# Manifest assembly
# ---------------------------------------------------------------------------

def collect_manifest(job_dir: Path | str,
                     contract_path: Path | str | None = None,
                     repo_root: Path | str | None = None,
                     now: str | None = None) -> dict:
    """Collect artifact metadata and build the manifest dict (not written)."""
    job_dir = Path(job_dir)
    if not job_dir.exists():
        raise ManifestError(f"job directory not found: {job_dir}")
    if not job_dir.is_dir():
        raise ManifestError(f"not a directory: {job_dir}")
    root_dir = Path(repo_root) if repo_root is not None else REPO_ROOT

    contract = load_contract(Path(contract_path) if contract_path else None)
    warnings: list[str] = []
    errors: list[str] = []

    # Pre-parse the small identity-bearing artifacts (safe, capped reads;
    # never follow paths that escape the job directory).
    def safe_pre_parse(name):
        path = job_dir / name
        if not _within(job_dir, path):
            return None
        if not path.exists() or not path.is_file():
            return None
        return _load_json_object(path)[0]

    handoff_pre = safe_pre_parse("handoff_validation.json")
    package_pre = safe_pre_parse("package_index.json")
    error_pre = safe_pre_parse("error.json")

    mode_class, mode_raw = _detect_mode(handoff_pre, package_pre)
    job_id, job_id_source = _derive_job_id(job_dir, package_pre, error_pre)
    if job_id_source and job_id_source.startswith("directory-name"):
        warnings.append(
            "job_id derived from the directory name (INFERRED); no artifact "
            "recorded a job_id")
    if mode_class == "unknown":
        warnings.append(
            "run mode could not be detected (handoff/package mode absent or "
            "unparseable); mode-specific requirements were not enforced")

    entries = []
    for spec in ordered_artifacts(contract):
        entry = _artifact_entry(spec, job_dir, root_dir, job_id)
        if entry["status"] in ("unreadable", "unsafe_path", "unsupported_type"):
            errors.append(f"{entry['artifact_id']}: {entry['status']}: "
                          f"{entry.get('reason')}")
        entries.append(entry)

    package_present = any(e["relative_path"] == _SUCCESS_MARKER and e["present"]
                          for e in entries)
    error_present = any(e["relative_path"] == _FAILURE_MARKER and e["present"]
                        for e in entries)
    if package_present and error_present:
        terminal_state = "conflict"
    elif package_present:
        terminal_state = "complete"
    elif error_present:
        terminal_state = "failed"
    else:
        terminal_state = "unknown"

    # Mode- and terminal-state-aware requirements. Terminal markers are
    # required only for the state they terminate; in 'unknown' state both
    # are treated as required (fail closed, mirrors CC7 INCOMPLETE).
    for entry in entries:
        modes = entry["applicable_modes"]
        if mode_class == "unknown":
            base = entry["contract_required"] and len(modes) > 1
        else:
            base = entry["contract_required"] and mode_class in modes
        presence = entry["presence"]
        if presence == "terminal_success":
            entry["required"] = base and terminal_state in ("complete", "unknown")
            if terminal_state == "failed" and entry["status"] == "missing":
                entry["status"] = "not_applicable"
                entry["reason"] = "absent (expected: run terminated as failed)"
        elif presence == "terminal_failure":
            entry["required"] = base and terminal_state in ("failed", "unknown")
            if terminal_state == "complete" and entry["status"] == "missing":
                entry["status"] = "not_applicable"
                entry["reason"] = "absent (expected: run completed)"
        else:
            entry["required"] = base
        if entry["status"] == "missing":
            entry["reason"] = ("absent (REQUIRED for this mode)" if entry["required"]
                               else "absent (optional for this mode/state)")

    parsed = _parsed_inputs(entries, job_dir, root_dir)
    cross_checks = run_cross_checks(contract, job_dir, parsed, entries, mode_class)

    counts = {
        "present": sum(1 for e in entries if e["status"] in ("present", "zero_byte", "parse_error")),
        "missing_required": sum(1 for e in entries if e["status"] == "missing" and e["required"]),
        "missing_optional": sum(1 for e in entries if e["status"] == "missing" and not e["required"]),
        "zero_byte": sum(1 for e in entries if e["status"] == "zero_byte"),
        "unreadable": sum(1 for e in entries if e["status"] == "unreadable"),
        "unsafe_path": sum(1 for e in entries if e["status"] == "unsafe_path"),
        "unsupported_type": sum(1 for e in entries if e["status"] == "unsupported_type"),
        "parse_error": sum(1 for e in entries if e["status"] == "parse_error"),
        "skipped": sum(1 for e in entries if e["status"] == "skipped"),
        "not_applicable": sum(1 for e in entries if e["status"] == "not_applicable"),
    }
    cc_counts = {}
    for check in cross_checks:
        cc_counts[check["result"]] = cc_counts.get(check["result"], 0) + 1
    findings = [c["id"] for c in cross_checks
                if c["result"] in ("inconsistent", "incomplete")]

    expected_ids = [e["artifact_id"] for e in entries if e["required"]]

    quality = package = error = None
    qc_obj = parsed.get("09_quality_report.json")
    pkg_obj = parsed.get("package_index.json")
    err_obj = parsed.get("error.json")
    handoff_obj = parsed.get("handoff_validation.json")
    if isinstance(qc_obj, dict):
        quality = {
            "status": qc_obj.get("status"),
            "auto_publish_allowed": qc_obj.get("auto_publish_allowed"),
            "enforced_blocker_count": (len(qc_obj["enforced_blockers"])
                                       if isinstance(qc_obj.get("enforced_blockers"), list)
                                       else None),
        }
    if isinstance(pkg_obj, dict):
        package = {
            "status": pkg_obj.get("status"),
            "quality_status": pkg_obj.get("quality_status"),
            "created_at_utc": pkg_obj.get("created_at_utc"),
            "duration_seconds": pkg_obj.get("duration_seconds"),
            "video_rendered": pkg_obj.get("video_rendered"),
            "youtube_uploaded": pkg_obj.get("youtube_uploaded"),
        }
    if isinstance(err_obj, dict):
        error = {
            "status": err_obj.get("status"),
            "error_type": err_obj.get("error_type"),
        }
    handoff = None
    if isinstance(handoff_obj, dict):
        handoff = {
            "agent_count": handoff_obj.get("agent_count"),
            "report_count": (len(handoff_obj["reports"])
                             if isinstance(handoff_obj.get("reports"), list) else None),
            "warning_count": handoff_obj.get("warning_count"),
            "blocked_count": handoff_obj.get("blocked_count"),
            "failed_count": handoff_obj.get("failed_count"),
            "revision_attempt_count": handoff_obj.get("revision_attempt_count"),
            "execution_attempt_count": handoff_obj.get("execution_attempt_count"),
        }

    manifest = {
        "schema": SCHEMA,
        "manifest_version": MANIFEST_VERSION,
        "generator": dict(GENERATOR),
        # Everything below EXCEPT manifest_generated_at_utc is a pure
        # function of the inspected filesystem; byte-identical inputs
        # produce identical output. The timestamp is the only field that
        # changes between repeated collections.
        "manifest_generated_at_utc": now or _now_utc(),
        "run": {
            "job_id": job_id,
            "job_id_source": job_id_source,
            "episode_id": (pkg_obj.get("episode_id") if isinstance(pkg_obj, dict)
                           else (err_obj.get("episode_id") if isinstance(err_obj, dict)
                                 else None)),
            "mode": mode_raw,
            "mode_class": mode_class,
            "topic": (pkg_obj.get("topic") if isinstance(pkg_obj, dict)
                      else (handoff_obj.get("topic") if isinstance(handoff_obj, dict)
                            else None)),
            "pillar": pkg_obj.get("pillar") if isinstance(pkg_obj, dict) else None,
            "job_directory": str(job_dir),
            "started_at_utc": None,   # never collectible post-hoc; INFERRED via log only
            "finished_at_utc": (pkg_obj.get("created_at_utc") if isinstance(pkg_obj, dict)
                                else None),
        },
        "source": {
            "commit": "unknown",
            "branch": "unknown",
            "worktree_dirty": None,
            "provenance_verification": "unverified",
            "provenance_source": "post-hoc-default",
            "note": ("The production pipeline records no git provenance. The current "
                     "checkout is NOT evidence of which code produced these artifacts. "
                     "Provenance is 'verified' only via future runtime instrumentation "
                     "or explicit operator supply (terramind.artifact_contract/1 "
                     "run_manifest.provenance_rule)."),
        },
        "job_directory": str(job_dir),
        "expected_artifacts": expected_ids,
        "artifacts": entries,
        "completion": {
            "package_index_present": package_present,
            "error_json_present": error_present,
            "terminal_state": terminal_state,
        },
        "qc": quality,
        "package": package,
        "error": error,
        "handoff": handoff,
        "cross_checks": cross_checks,
        "summary": {
            "artifacts_total": len(entries),
            "counts": counts,
            "cross_check_results": cc_counts,
            "findings": findings,
            "collection_status": "partial" if errors else "complete",
            "verdict": None,
            "verdict_note": ("A manifest is evidence, not a Pipeline QA verdict. "
                             "PASS/FAIL/INCOMPLETE are assigned solely by "
                             "terramind.qa/1 (P0, unchanged)."),
        },
        "warnings": warnings,
        "errors": errors,
    }
    return manifest


def render_manifest(manifest: dict) -> str:
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def write_manifest(manifest: dict, output: Path | str,
                   job_dir: Path | str,
                   overwrite: bool = False) -> Path:
    out = Path(output)
    job_dir_real = Path(job_dir).resolve(strict=False)
    out_real = out.resolve(strict=False)
    if out_real == job_dir_real or job_dir_real in out_real.parents:
        raise ManifestError(
            f"refusing to write the manifest inside the source job directory: {out}")
    if out.exists() and not overwrite:
        raise ManifestError(f"refusing to overwrite existing file: {out} (use --overwrite)")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_manifest(manifest), encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot write {out}: {exc}")
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _human_summary(manifest: dict) -> str:
    summary = manifest["summary"]
    counts = summary["counts"]
    lines = [
        f"run: job_id={manifest['run']['job_id']} mode={manifest['run']['mode']} "
        f"terminal={manifest['completion']['terminal_state']}",
        f"artifacts: {summary['artifacts_total']} total, "
        f"{counts['present']} present, "
        f"{counts['missing_required']} missing-required, "
        f"{counts['missing_optional']} missing-optional, "
        f"{counts['zero_byte']} zero-byte, "
        f"{counts['unreadable']} unreadable, "
        f"{counts['unsafe_path']} unsafe-path, "
        f"{counts['parse_error']} parse-error",
        f"cross-checks: " + (", ".join(
            f"{k}={v}" for k, v in sorted(summary["cross_check_results"].items())) or "none"),
    ]
    findings = summary["findings"]
    lines.append(f"findings: {', '.join(findings) if findings else 'none'}")
    qc = manifest.get("qc")
    if qc:
        lines.append(f"qc: status={qc['status']} "
                     f"auto_publish_allowed={qc['auto_publish_allowed']}")
    lines.append(f"provenance: {manifest['source']['provenance_verification']} "
                 f"(commit {manifest['source']['commit']})")
    lines.append("note: manifest is evidence, not a Pipeline QA verdict")
    for warning in manifest["warnings"]:
        lines.append(f"warning: {warning}")
    for error in manifest["errors"]:
        lines.append(f"error: {error}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a terramind.runmanifest/1 evidence manifest for an "
                    "existing job directory. Read-only; never runs the pipeline.")
    parser.add_argument("--job-dir", required=True,
                        help="path to the existing job directory (outputs/<job_id>_<slug>)")
    parser.add_argument("--output", required=True,
                        help="where to write the manifest (must NOT be inside the job directory)")
    parser.add_argument("--overwrite", action="store_true",
                        help="overwrite --output if it exists (default: refuse)")
    args = parser.parse_args(argv)

    job_dir = Path(args.job_dir)
    try:
        manifest = collect_manifest(job_dir)
        out = write_manifest(manifest, args.output, job_dir, overwrite=args.overwrite)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(_human_summary(manifest))
    print(f"manifest written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
