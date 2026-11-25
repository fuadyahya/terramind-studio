#!/usr/bin/env python3
"""Verify a screening-room job against the REAL production acceptance rules.

Usage (from the repo root, after a production run):
    python scripts/verify_production.py                     # newest job
    python scripts/verify_production.py delivery/jobs/<id>  # explicit job

Checks (exit 0 only when every check passes):
  * status.json      -> VERIFIED, no error
  * honest mode      -> mode.llm is NOT the demo brain; mode.tts == pocket_tts
  * independent probe-> film.mp4 re-probed with FFprobe (not trusting qa.json):
                         h264 + aac, 720x1280, 24/1 fps, duration inside the
                         delivery window (settings min/max +/- tolerance),
                         video/audio stream durations within 0.05 s (sync)
  * report integrity -> production_report duration matches the probe,
                         film_sha256 matches the actual file, audio audit
                         contains mean_volume and no silence_start
  * gates            -> fact-check verdict is an allowed human-gated value,
                         handoff_validation has zero blocked/failed reports
  * attribution      -> takes/ATTRIBUTION.txt present (Alba CC BY 4.0)
  * production record-> provenance.json exists AND classifies as LIVE under
                         core.production_record.classify_record: a real Deploy
                         call (fallback disabled), live retrieval with source
                         IDs, evidence actually assessed, pocket-tts narration
                         with real audio artifacts, a master whose hash matches,
                         and both QA gates passed. The record is RE-DERIVED from
                         the job's artifacts and compared field by field, so a
                         hand-written provenance.json cannot claim LIVE.

Never prints credentials. Stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.production_record import (  # noqa: E402
    LIVE,
    audio_record,
    classify_record,
    fact_check_record,
    load_record,
    qa_record,
    render_record,
    research_record,
)

ALLOWED_FACT_VERDICTS = {"PASS_WITH_SOURCES", "NEEDS_HUMAN_SOURCE_REVIEW"}


def _probe(film: Path, ffprobe: str) -> dict:
    out = subprocess.check_output(
        [ffprobe, "-v", "error",
         "-show_entries",
         "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames,duration",
         "-show_entries", "format=duration",
         "-of", "json", str(film)],
        timeout=120,
    )
    return json.loads(out)


def _newest_job(jobs_root: Path) -> Path | None:
    if not jobs_root.is_dir():
        return None
    dirs = sorted((p for p in jobs_root.iterdir() if p.is_dir()),
                  key=lambda p: p.name)
    return dirs[-1] if dirs else None


def _read(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def verify(job_dir: Path, settings: dict, ffprobe: str = "ffprobe") -> int:
    results: list[tuple[bool, str]] = []

    def check(ok: bool, label: str) -> None:
        results.append((bool(ok), label))

    status_path = job_dir / "status.json"
    report_path = job_dir / "production_report.json"
    handoff_path = job_dir / "handoff_validation.json"
    film = job_dir / "film.mp4"

    if not status_path.is_file():
        print(f"FAIL  {job_dir} has no status.json — not a screening-room job")
        return 1

    status = json.loads(status_path.read_text())
    mode = status.get("mode", {})

    check(status.get("status") == "VERIFIED",
          f"job status VERIFIED (actual: {status.get('status')})")
    check(status.get("error") in (None, {}),
          f"no recorded error (actual: {status.get('error')})")

    llm_mode = str(mode.get("llm", ""))
    check("demo" not in llm_mode.lower(),
          f"REAL LLM production, not the demo brain (mode.llm: {llm_mode!r})")
    check(mode.get("tts") == "pocket_tts",
          f"REAL Pocket TTS takes, not fixture files (mode.tts: {mode.get('tts')!r})")

    min_s = float(settings.get("target_duration_min_seconds", 100))
    max_s = float(settings.get("target_duration_max_seconds", 130))
    tol = float(settings.get("audio", {}).get("duration_tolerance_seconds", 5))
    window = (min_s - tol, max_s + tol)

    report: dict = {}
    if report_path.is_file():
        report = json.loads(report_path.read_text())
        check(report.get("status") == "VERIFIED_TECHNICAL_DELIVERY",
              f"production report status (actual: {report.get('status')})")
        check(report.get("fact_check_verdict") in ALLOWED_FACT_VERDICTS,
              f"fact-check verdict human-gated (actual: {report.get('fact_check_verdict')})")
        check("never publishes" in str(report.get("editorial_note", "")),
              "editorial note present (publication stays human-gated)")
        audit = " ".join(report.get("audio_audit", []))
        check("mean_volume" in audit, "audio audit contains mean_volume")
        check("silence_start" not in audit, "audio audit has no silence segments")
    else:
        check(False, "production_report.json exists")

    if handoff_path.is_file():
        handoff = json.loads(handoff_path.read_text())
        check(handoff.get("blocked_count", 1) == 0,
              f"handoff validation: 0 blocked (actual: {handoff.get('blocked_count')})")
        check(handoff.get("failed_count", 1) == 0,
              f"handoff validation: 0 failed (actual: {handoff.get('failed_count')})")
    else:
        check(False, "handoff_validation.json exists")

    check((job_dir / "takes" / "ATTRIBUTION.txt").is_file(),
          "voice attribution present (takes/ATTRIBUTION.txt)")

    if not film.is_file():
        check(False, "film.mp4 exists")
    else:
        try:
            probe = _probe(film, ffprobe)
        except Exception as exc:  # noqa: BLE001 — report and fail closed
            check(False, f"FFprobe readable ({exc})")
            probe = {}
        streams = probe.get("streams", []) if probe else []
        video = next((s for s in streams if s.get("codec_type") == "video"), {})
        audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
        duration = float((probe.get("format", {}) or {}).get("duration", 0) or 0)

        check(video.get("codec_name") == "h264",
              f"video codec h264 (actual: {video.get('codec_name')})")
        check(audio.get("codec_name") == "aac",
              f"audio codec aac (actual: {audio.get('codec_name')})")
        check((video.get("width"), video.get("height")) == (720, 1280),
              f"resolution 720x1280 (actual: {video.get('width')}x{video.get('height')})")
        check(video.get("avg_frame_rate") == "24/1",
              f"frame rate 24/1 (actual: {video.get('avg_frame_rate')})")
        nb_frames = int(video.get("nb_frames", 0) or 0)
        check(nb_frames > 0, f"frame count present (actual: {nb_frames})")
        check(window[0] <= duration <= window[1],
              f"duration {duration:.3f}s inside window "
              f"{window[0]:.0f}-{window[1]:.0f}s")
        audio_dur = float(audio.get("duration", 0) or 0)
        check(abs(audio_dur - duration) <= 0.05,
              f"audio/video sync |{audio_dur:.3f}-{duration:.3f}|<=0.05s")

        if report_path.is_file():
            report = json.loads(report_path.read_text())
            check(abs(float(report.get("duration_seconds", -1)) - duration) <= 0.05,
                  "report duration matches independent probe")
            digest = hashlib.sha256(film.read_bytes()).hexdigest()
            check(report.get("film_sha256") == digest,
                  f"film sha256 matches report ({digest[:12]}…)")

    # ---------------- production record (LIVE vs DEMO) ---------------------
    record = load_record(job_dir)
    check(bool(record), "provenance.json exists (the production record)")
    record_mode = None
    if record:
        record_mode, is_real, reasons = classify_record(record)
        check(is_real,
              f"production record classifies {LIVE} "
              f"(actual: {record_mode}, {len(reasons)} unmet requirement(s))")
        for reason in reasons:
            print(f"      · not live: {reason}")

        # the record must agree with the run's own mode labels
        check(str(record.get("llm", {}).get("mode_label")) == llm_mode,
              "record LLM label matches status.json "
              f"(record: {record.get('llm', {}).get('mode_label')!r})")
        check(record.get("audio", {}).get("backend") == mode.get("tts"),
              "record TTS backend matches status.json "
              f"(record: {record.get('audio', {}).get('backend')!r})")

        from core.llm import SUPPORTED_REAL_PROVIDERS
        llm = record.get("llm", {})
        active_provider = llm.get("active_provider") or llm.get("primary")
        check(active_provider in SUPPORTED_REAL_PROVIDERS,
              f"record LLM provider is an approved real provider "
              f"(actual: {active_provider!r})")
        check(llm.get("allow_fallback") is False,
              "record confirms allow_fallback is false (no silent model switch)")
        check(int(llm.get("real_calls_made") or 0) > 0,
              f"a real LLM call occurred (actual: {llm.get('real_calls_made')} calls, "
              f"providers: {llm.get('providers_used')})")
        if isinstance(report, dict) and report.get("llm_metrics_summary"):
            summary = report["llm_metrics_summary"]
            check(int(summary.get("total_calls") or 0)
                  == int(llm.get("real_calls_made") or 0),
                  "record call count matches the report's LLM metrics "
                  f"(report: {summary.get('total_calls')}, "
                  f"record: {llm.get('real_calls_made')})")

        # re-derive every non-LLM section from the artifacts on disk
        research_artifact = _read(job_dir / "02_research.json")
        fact_artifact = _read(job_dir / "03_fact_check.json")
        episode = _read(job_dir / "episode.json")
        creative = _read(job_dir / "creative_qa.json")
        demo_agents = bool(llm.get("demo_agents"))

        derived_research = research_record(research_artifact, demo=demo_agents)
        stored_research = record.get("research", {})
        check(derived_research["live_performed"]
              == bool(stored_research.get("live_performed")),
              "record research liveness re-derived from 02_research.json "
              f"(derived: {derived_research['live_performed']}, "
              f"record: {stored_research.get('live_performed')})")
        check(derived_research["source_ids"] == stored_research.get("source_ids"),
              "record source IDs re-derived from 02_research.json "
              f"(derived: {len(derived_research['source_ids'])}, "
              f"record: {len(stored_research.get('source_ids') or [])})")
        check(len(derived_research["source_ids"]) > 0,
              f"live retrieval produced traceable source IDs "
              f"(actual: {len(derived_research['source_ids'])})")

        derived_fact = fact_check_record(fact_artifact)
        check(derived_fact["claims_assessed_count"]
              == record.get("fact_check", {}).get("claims_assessed_count"),
              "record evidence accounting re-derived from 03_fact_check.json")
        check(derived_fact["real_evidence_assessed"],
              "real evidence was assessed "
              f"(claims_assessed_count={derived_fact['claims_assessed_count']})")

        derived_audio = audio_record(job_dir, episode, settings,
                                     mode.get("tts"), mode.get("takes_dir"))
        stored_audio = record.get("audio", {})
        check([take["sha256"] for take in derived_audio["takes"]]
              == [take["sha256"] for take in stored_audio.get("takes", [])],
              f"record narration hashes re-derived from disk "
              f"({derived_audio['take_count']} takes)")
        check(derived_audio["take_count"] > 0
              and derived_audio["all_takes_present"],
              "every narration take exists on disk "
              f"(actual: {derived_audio['take_count']} takes)")
        check(not derived_audio["fixture_audio_used"],
              "narration was synthesised, not lifted from a fixture folder")

        if isinstance(report, dict):
            derived_render = render_record(job_dir, report)
            check(derived_render["sha256"] == record.get("render", {}).get("sha256"),
                  "record master hash re-derived from film.mp4")
            check(derived_render["hash_matches_report"],
                  "record master hash matches production_report.json")
            derived_qa = qa_record(report, creative)
            stored_qa = record.get("qa", {})
            check(derived_qa["creative_status"] == stored_qa.get("creative_status"),
                  "record creative QA re-derived from creative_qa.json")
            check(derived_qa["technical_status"] == "PASSED",
                  f"technical QA passed (actual: {derived_qa['technical_status']})")
            check(derived_qa["creative_status"] == "PASSED",
                  f"TerraMind V2.1 creative QA passed "
                  f"(actual: {derived_qa['creative_status']} "
                  f"{derived_qa['creative_dimensions_passed']}/"
                  f"{derived_qa['creative_dimensions_total']})")

    width = max(len(label) for _, label in results) if results else 0
    failures = 0
    print(f"\nVerification: {job_dir}")
    print("-" * (width + 8))
    for ok, label in results:
        print(f"{'PASS' if ok else 'FAIL'}  {label}")
        failures += 0 if ok else 1
    print("-" * (width + 8))
    if not failures:
        verdict = (f"ALL CHECKS PASSED — real production verified "
                   f"(production_mode {record_mode or LIVE})")
    else:
        verdict = (f"{failures} CHECK(S) FAILED — NOT a verified real production"
                   + (f" (production_mode {record_mode})" if record_mode else ""))
    print(verdict)
    return 0 if not failures else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("job_dir", nargs="?", default=None,
                        help="job directory (default: newest under delivery/jobs)")
    parser.add_argument("--settings", default=str(ROOT / "config" / "settings.json"))
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args(argv)

    settings = json.loads(Path(args.settings).read_text())
    if args.job_dir:
        job_dir = Path(args.job_dir).resolve()
    else:
        job_dir = _newest_job(ROOT / "delivery" / "jobs")
        if job_dir is None:
            print("No jobs found under delivery/jobs — run a production first:")
            print('  python studio.py produce --topic "..."')
            return 1
    return verify(job_dir, settings, args.ffprobe)


if __name__ == "__main__":
    sys.exit(main())
