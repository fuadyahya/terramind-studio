"""Production readiness: a live job must be impossible to start by accident.

Covers `core/production_readiness.py` and the two places that enforce it:
`POST /api/episodes` (409 **before** any job state exists) and
`studio.py produce` (exit 3, nothing created). Also covers the read-only
`GET /api/production-readiness` route.

Everything runs offline: the provider probes and binary lookups are patched, so
these tests assert the *decision logic*, never a live endpoint. No credential
value is ever asserted on or printed — only its presence and length.
"""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import production_readiness as readiness  # noqa: E402
from core.production_readiness import check_readiness  # noqa: E402
from production.water import site  # noqa: E402

FAKE_KEY = "readiness-test-key-not-a-credential"
BINARIES = {"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe",
            "pocket-tts": "/usr/local/bin/pocket-tts"}
REACHABLE = {"gemini": (True, "reachable (HTTP 200)"),
             "deploy": (True, "reachable (HTTP 200)"),
             "ollama": (True, "reachable (HTTP 200)"),
             "openalex": (True, "reachable (HTTP 200)"),
             "crossref": (True, "reachable (HTTP 200)"),
             "hf_hub": (True, "reachable (HTTP 200)")}


def _settings(**overrides):
    from core.utils import load_settings
    settings = load_settings(ROOT / "config" / "settings.json")
    settings.update(overrides)
    return settings


class _ReadyEnvironment:
    """Patch binaries + probes so a production check can actually pass."""

    def __init__(self, binaries=None, probes=None, env=None):
        self.binaries = BINARIES if binaries is None else binaries
        self.probes = REACHABLE if probes is None else probes
        self.env = {"GEMINI_API_KEY": FAKE_KEY, "DEPLOY_API_KEY": FAKE_KEY} if env is None else env

    def __enter__(self):
        self._patches = [
            patch.object(readiness.shutil, "which",
                         side_effect=lambda name: self.binaries.get(name)),
            patch.object(readiness, "_probe_all",
                         side_effect=lambda urls, timeout: {
                             name: self.probes.get(name, (False, "unreachable"))
                             for name in urls}),
            patch.dict(readiness.os.environ, self.env, clear=False),
        ]
        for patcher in self._patches:
            patcher.start()
        return self

    def __exit__(self, *exc):
        for patcher in reversed(self._patches):
            patcher.stop()
        return False


class ReadinessModuleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_a_fully_provisioned_host_is_ready(self):
        with _ReadyEnvironment():
            report = check_readiness(_settings(), self.root)
        self.assertEqual(report.mode, "production")
        self.assertTrue(report.ready, report.blockers)
        self.assertEqual(report.blockers, [])
        self.assertTrue(report.network_checked)
        for key in ("llm_policy", "gemini_api_key", "pocket_tts", "tts_backend",
                    "no_fixture_takes", "demo_off", "gemini_endpoint",
                    "openalex_reachable", "jobs_dir_writable"):
            self.assertIn(key, report.satisfied_keys)

    def test_the_sandbox_host_is_not_ready_and_says_why(self):
        """No key, no pocket-tts, no outbound route: refused, with reasons."""
        with patch.object(readiness.shutil, "which",
                          side_effect=lambda name: BINARIES.get(name)
                          if name in ("ffmpeg", "ffprobe") else None), \
             patch.object(readiness, "_probe_all",
                          side_effect=lambda urls, timeout: {
                              name: (False, "unreachable (URLError)")
                              for name in urls}), \
             patch.dict(readiness.os.environ, {"GEMINI_API_KEY": "", "DEPLOY_API_KEY": ""},
                        clear=False):
            report = check_readiness(_settings(), self.root)
        self.assertFalse(report.ready)
        self.assertIn("gemini_api_key", report.missing_keys)
        self.assertIn("pocket_tts", report.missing_keys)
        self.assertIn("gemini_endpoint", report.missing_keys)
        self.assertIn("research_evidence_possible", report.missing_keys)
        # per-provider results are reported but informational
        self.assertNotIn("openalex_reachable", report.missing_keys)
        self.assertNotIn("tts_weights_available", report.missing_keys)
        self.assertFalse([r for r in report.requirements
                          if r.key == "openalex_reachable"][0].satisfied)
        # policy itself is satisfied by the shipped configuration
        self.assertIn("llm_policy", report.satisfied_keys)

    def test_a_missing_key_is_reported_without_leaking_anything(self):
        with _ReadyEnvironment(env={"GEMINI_API_KEY": FAKE_KEY}):
            report = check_readiness(_settings(), self.root)
        payload = json.dumps(report.to_dict())
        self.assertNotIn(FAKE_KEY, payload)
        self.assertNotIn(FAKE_KEY, report.render_text())
        self.assertIn("GEMINI_API_KEY set", payload)
        self.assertIn(str(len(FAKE_KEY)), payload)

    def test_fixture_audio_or_demo_agents_refuse_a_production_run(self):
        with _ReadyEnvironment():
            fixture_takes = check_readiness(_settings(), self.root,
                                            voice_backend="file",
                                            takes_dir="delivery/fixture_takes")
        self.assertFalse(fixture_takes.ready)
        self.assertIn("tts_backend", fixture_takes.missing_keys)
        self.assertIn("no_fixture_takes", fixture_takes.missing_keys)

    def test_a_fallback_enabling_configuration_refuses_production(self):
        settings = _settings()
        settings["llm"] = dict(settings["llm"])
        settings["llm"]["allow_fallback"] = True
        with _ReadyEnvironment():
            report = check_readiness(settings, self.root)
        self.assertFalse(report.ready)
        self.assertIn("llm_policy", report.missing_keys)
        self.assertIn("allow_fallback=True",
                      [r.detail for r in report.requirements
                       if r.key == "llm_policy"][0])

    def test_auto_publish_enabled_refuses_production(self):
        settings = _settings()
        settings["safety"] = dict(settings["safety"])
        settings["safety"]["auto_publish_enabled"] = True
        with _ReadyEnvironment():
            report = check_readiness(settings, self.root)
        self.assertFalse(report.ready)
        self.assertIn("safety_policy", report.missing_keys)

    def test_crossref_alone_is_enough_but_neither_provider_is_not(self):
        """One scholarly provider answering is enough to research an episode —
        the same rule scripts/live_research_probe.py applies."""
        settings = _settings()
        with _ReadyEnvironment(probes={**REACHABLE,
                                       "openalex": (False, "unreachable")}):
            one_provider = check_readiness(settings, self.root)
        self.assertTrue(one_provider.ready, one_provider.blockers)
        self.assertIn("research_evidence_possible",
                      one_provider.satisfied_keys)
        # the individual provider is reported, but it does not block
        openalex = [requirement for requirement in one_provider.requirements
                    if requirement.key == "openalex_reachable"][0]
        self.assertFalse(openalex.satisfied)
        self.assertFalse(openalex.blocking)
        self.assertNotIn("openalex_reachable", one_provider.missing_keys)
        detail = [requirement for requirement in one_provider.requirements
                  if requirement.key == "research_evidence_possible"][0].detail
        self.assertEqual(detail, "providers answering: crossref")

        with _ReadyEnvironment(probes={"gemini": REACHABLE["gemini"],
                                       "openalex": (False, "unreachable"),
                                       "crossref": (False, "unreachable")}):
            no_provider = check_readiness(settings, self.root)
        self.assertFalse(no_provider.ready)
        self.assertIn("research_evidence_possible", no_provider.missing_keys)

    def test_network_probe_can_be_skipped_and_is_recorded(self):
        with _ReadyEnvironment(binaries=BINARIES):
            report = check_readiness(_settings(), self.root,
                                     check_network=False)
        self.assertFalse(report.network_checked)
        self.assertTrue(report.ready, report.blockers)
        self.assertNotIn("gemini_endpoint", report.satisfied_keys)

    def test_demo_mode_reports_the_render_chain_only(self):
        takes = self.root / "takes"
        takes.mkdir()
        for index in range(1, 7):
            (takes / f"take{index}.wav").write_bytes(b"RIFF")
        with patch.object(readiness.shutil, "which",
                          side_effect=lambda name: BINARIES.get(name)):
            report = check_readiness(_settings(), self.root, demo=True,
                                     voice_backend="file", takes_dir="takes")
        self.assertEqual(report.mode, "demo")
        self.assertTrue(report.ready, report.blockers)
        self.assertFalse(report.network_checked)
        self.assertIn("fixture_takes_present", report.satisfied_keys)
        # a demo report never claims production dependencies
        self.assertNotIn("deploy_api_key",
                         [requirement.key
                          for requirement in report.requirements])

    def test_demo_mode_with_an_empty_takes_folder_is_not_ready(self):
        with patch.object(readiness.shutil, "which",
                          side_effect=lambda name: BINARIES.get(name)):
            report = check_readiness(_settings(), self.root, demo=True,
                                     voice_backend="file", takes_dir="takes")
        self.assertEqual(report.mode, "demo")
        self.assertFalse(report.ready)
        self.assertIn("fixture_takes_present", report.missing_keys)

    def test_the_tts_model_source_is_reported_but_does_not_block(self):
        """pocket-tts downloads weights from Hugging Face on first use; a host
        without them is warned, not refused (they may already be cached)."""
        with _ReadyEnvironment(probes={**REACHABLE,
                                       "hf_hub": (False, "unreachable")}):
            report = check_readiness(_settings(), self.root)
        self.assertTrue(report.ready, report.blockers)
        source = [requirement for requirement in report.requirements
                  if requirement.key == "tts_model_source_reachable"][0]
        self.assertFalse(source.satisfied)
        self.assertFalse(source.blocking)
        self.assertIn("huggingface.co/kyutai/pocket-tts", source.detail)

    def test_cached_weights_satisfy_the_weights_check_without_network(self):
        with _ReadyEnvironment(probes={**REACHABLE,
                                       "hf_hub": (False, "unreachable")}), \
             patch.object(readiness, "tts_weights_cached",
                          return_value=(True, "cached: models--kyutai--pocket-tts")):
            report = check_readiness(_settings(), self.root)
        weights = [requirement for requirement in report.requirements
                   if requirement.key == "tts_weights_available"][0]
        self.assertTrue(weights.satisfied)
        self.assertFalse(weights.blocking)
        self.assertIn("models--kyutai--pocket-tts", weights.detail)

    def test_no_weights_and_no_source_is_flagged_as_a_takes_stage_failure(self):
        with _ReadyEnvironment(probes={**REACHABLE,
                                       "hf_hub": (False, "unreachable")}), \
             patch.object(readiness, "tts_weights_cached",
                          return_value=(False, "/root/.cache/huggingface/hub absent")):
            report = check_readiness(_settings(), self.root)
        weights = [requirement for requirement in report.requirements
                   if requirement.key == "tts_weights_available"][0]
        self.assertFalse(weights.satisfied)
        self.assertIn("the takes stage would fail", weights.detail)
        self.assertIn("pocket-tts generate", weights.fix)
        # informational only: it never becomes a blocker on its own
        self.assertTrue(report.ready, report.blockers)

    def test_render_text_and_payload_are_operator_readable(self):
        with _ReadyEnvironment():
            report = check_readiness(_settings(), self.root)
        text = report.render_text()
        self.assertIn("PRODUCTION READINESS", text)
        self.assertIn("READY — a real production job may be created", text)
        payload = report.to_dict()
        self.assertEqual(payload["mode"], "production")
        self.assertTrue(payload["ready"])
        self.assertEqual(payload["configuration"]["primary"], "gemini")
        self.assertFalse(payload["configuration"]["allow_fallback"])
        self.assertEqual(payload["configuration"]["model"], "gemini-3.8-flash")


class WebsiteEnforcementTests(unittest.TestCase):
    """`POST /api/episodes` must refuse a production job before creating it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.root = tmp
        self.jobs = tmp / "delivery" / "jobs"
        self.jobs.mkdir(parents=True)
        # the site resolves config/settings.json from its ROOT: ship the real
        # configuration into the temporary root so the shipped policy is what
        # gets enforced, not a stub
        (tmp / "config").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "config" / "settings.json",
                        tmp / "config" / "settings.json")
        self._patches = [
            patch.object(site, "ROOT", tmp),
            patch.object(site, "DELIVERY", tmp / "delivery"),
            patch.object(site, "JOBS", self.jobs),
            patch.object(site, "DB_ENABLED", False),
            patch.object(site, "DB_MANAGER", None),
        ]
        for patcher in self._patches:
            patcher.start()
        site.app.config["TESTING"] = True
        self.client = site.app.test_client()
        if site.lock.locked():
            site.lock.release()
        site.status = "Ready"
        site.active_job = None
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for patcher in reversed(self._patches):
            patcher.stop()
        if site.lock.locked():
            site.lock.release()
        self._tmp.cleanup()

    def _post(self, **payload):
        body = {"topic": "Why Do Octopuses Have Three Hearts?"}
        body.update(payload)
        return self.client.post("/api/episodes", json=body)

    def test_a_production_request_is_refused_with_409_and_creates_nothing(self):
        with patch.object(readiness.shutil, "which",
                          side_effect=lambda name: BINARIES.get(name)
                          if name in ("ffmpeg", "ffprobe") else None), \
             patch.object(readiness, "_probe_all",
                          side_effect=lambda urls, timeout: {
                              name: (False, "unreachable") for name in urls}), \
             patch.dict(readiness.os.environ, {"GEMINI_API_KEY": "", "DEPLOY_API_KEY": ""},
                        clear=False):
            resp = self._post()                      # demo defaults to False
        self.assertEqual(resp.status_code, 409)
        body = resp.get_json()
        self.assertEqual(body["error_type"], "PRODUCTION_DEPENDENCIES_UNAVAILABLE")
        self.assertEqual(body["mode"], "production")
        self.assertIs(body["job_created"], False)
        self.assertIs(body["auto_publish_allowed"], False)
        self.assertIn("gemini_api_key", body["missing"])
        self.assertIn("pocket_tts", body["missing"])
        self.assertIn("research_evidence_possible", body["missing"])
        self.assertNotIn("openalex_reachable", body["missing"])
        self.assertTrue(any("GEMINI_API_KEY" in blocker
                            for blocker in body["blockers"]))
        self.assertIn("Nothing was created", body["next_step"])
        # no job directory, no encoder lock held, no active job
        self.assertEqual(list(self.jobs.iterdir()), [])
        self.assertFalse(site.lock.locked())
        self.assertIsNone(site.active_job)
        # and the listing still reports zero episodes
        self.assertEqual(self.client.get("/api/episodes").get_json()["jobs"], [])

    def test_the_refusal_lists_every_requirement_with_its_category(self):
        with patch.object(readiness.shutil, "which", return_value=None), \
             patch.object(readiness, "_probe_all",
                          side_effect=lambda urls, timeout: {
                              name: (False, "unreachable") for name in urls}), \
             patch.dict(readiness.os.environ, {"DEPLOY_API_KEY": ""},
                        clear=False):
            body = self._post().get_json()
        requirements = {item["key"]: item for item in body["requirements"]}
        self.assertIn("llm_policy", requirements)
        self.assertEqual(requirements["llm_policy"]["category"], "policy")
        self.assertTrue(requirements["llm_policy"]["satisfied"])
        self.assertEqual(requirements["pocket_tts"]["category"], "binaries")
        self.assertFalse(requirements["pocket_tts"]["satisfied"])
        self.assertIn("pip install pocket-tts", requirements["pocket_tts"]["fix"])
        self.assertNotIn(FAKE_KEY, json.dumps(body))

    def test_fixture_takes_are_refused_for_a_production_request(self):
        with _ReadyEnvironment():
            resp = self._post(voice_backend="file",
                              takes_dir="delivery/fixture_takes")
        self.assertEqual(resp.status_code, 409)
        body = resp.get_json()
        self.assertIn("tts_backend", body["missing"])
        self.assertIn("no_fixture_takes", body["missing"])
        self.assertEqual(list(self.jobs.iterdir()), [])

    def test_a_provisioned_host_starts_the_production_job(self):
        started = {}

        class FakePipeline:
            def __init__(self, root, settings, **kwargs):
                started.update(kwargs)
                started["root"] = root

            def run(self, topic, pillar=None, job_id=None):
                folder = self_jobs_root / job_id
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "status.json").write_text(json.dumps({
                    "job_id": job_id, "topic": topic, "status": "VERIFIED",
                    "mode": {"llm": "hybrid/deploy (no fallback — deploy only)",
                             "tts": "pocket_tts", "takes_dir": None},
                    "stages": [], "artifacts": {},
                    "created_at": "2026-11-21T08:00:00+00:00",
                    "updated_at": "2026-11-21T08:05:00+00:00"}),
                    encoding="utf-8")
                return {"job_id": job_id, "status": "VERIFIED",
                        "duration_seconds": 102.25,
                        "creative_qa_status": "PASSED",
                        "creative_dimensions_passed": 8}

        self_jobs_root = self.jobs
        with _ReadyEnvironment(), \
             patch.object(site, "ScreeningRoomPipeline", FakePipeline):
            resp = self._post()
            self.assertEqual(resp.status_code, 202, resp.get_json())
            body = resp.get_json()
            self.assertEqual(body["status"], "RUNNING")
            deadline = 5.0
            import time
            while site.lock.locked() and deadline > 0:
                time.sleep(0.02)
                deadline -= 0.02
        self.assertFalse(started["demo"])
        self.assertEqual(started["voice_backend"], "pocket_tts")
        self.assertIsNone(started["takes_dir"])
        listing = self.client.get("/api/episodes").get_json()["jobs"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["job_id"], body["job_id"])

    def test_demo_requests_are_not_blocked_by_the_production_preflight(self):
        """Demo stays available offline — and stays labelled demo."""
        started = {}

        class FakePipeline:
            def __init__(self, root, settings, **kwargs):
                started.update(kwargs)

            def run(self, topic, pillar=None, job_id=None):
                return {"job_id": job_id, "status": "VERIFIED"}

        with patch.object(readiness.shutil, "which", return_value=None), \
             patch.object(site, "ScreeningRoomPipeline", FakePipeline):
            resp = self._post(demo=True, voice_backend="file",
                              takes_dir="delivery/fixture_takes")
        self.assertEqual(resp.status_code, 202, resp.get_json())
        self.assertTrue(started["demo"])
        self.assertEqual(started["voice_backend"], "file")

    def test_check_dependencies_false_still_enforces_key_binary_and_policy(self):
        with patch.object(readiness.shutil, "which",
                          side_effect=lambda name: BINARIES.get(name)
                          if name in ("ffmpeg", "ffprobe") else None), \
             patch.dict(readiness.os.environ, {"GEMINI_API_KEY": "", "DEPLOY_API_KEY": ""},
                        clear=False):
            resp = self._post(check_dependencies=False)
        self.assertEqual(resp.status_code, 409)
        body = resp.get_json()
        self.assertIn("gemini_api_key", body["missing"])
        self.assertIn("pocket_tts", body["missing"])
        # the network probes were skipped, so they are not reported as missing
        self.assertNotIn("gemini_endpoint", body["missing"])
        self.assertNotIn("openalex_reachable", body["missing"])


class ReadinessRouteTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.jobs = tmp / "delivery" / "jobs"
        self.jobs.mkdir(parents=True)
        (tmp / "config").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "config" / "settings.json",
                        tmp / "config" / "settings.json")
        self._patches = [
            patch.object(site, "ROOT", tmp),
            patch.object(site, "DELIVERY", tmp / "delivery"),
            patch.object(site, "JOBS", self.jobs),
            patch.object(site, "DB_ENABLED", False),
            patch.object(site, "DB_MANAGER", None),
        ]
        for patcher in self._patches:
            patcher.start()
        site.app.config["TESTING"] = True
        self.client = site.app.test_client()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for patcher in reversed(self._patches):
            patcher.stop()
        self._tmp.cleanup()

    def test_route_reports_503_and_the_blockers_when_not_ready(self):
        with patch.object(readiness.shutil, "which", return_value=None), \
             patch.object(readiness, "_probe_all",
                          side_effect=lambda urls, timeout: {
                              name: (False, "unreachable") for name in urls}), \
             patch.dict(readiness.os.environ, {"DEPLOY_API_KEY": ""},
                        clear=False):
            resp = self.client.get("/api/production-readiness")
        self.assertEqual(resp.status_code, 503)
        body = resp.get_json()
        self.assertEqual(body["mode"], "production")
        self.assertFalse(body["ready"])
        self.assertEqual(body["endpoint"], "/api/production-readiness")
        self.assertIn("409 before job creation", body["enforced_by"])
        self.assertTrue(body["blockers"])
        self.assertEqual(list(self.jobs.iterdir()), [])

    def test_route_reports_200_when_provisioned(self):
        with _ReadyEnvironment():
            resp = self.client.get("/api/production-readiness")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body["ready"])
        self.assertEqual(body["configuration"]["primary"], "gemini")
        self.assertFalse(body["configuration"]["allow_fallback"])
        self.assertFalse(body["configuration"]["api_key_present"] is None)
        self.assertNotIn("api_key", body["configuration"])

    def test_route_can_skip_the_network_probe(self):
        with _ReadyEnvironment():
            resp = self.client.get("/api/production-readiness?network=0")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertFalse(body["network_checked"])
        self.assertTrue(body["ready"])

    def test_route_describes_demo_readiness_without_claiming_production(self):
        with patch.object(readiness.shutil, "which",
                          side_effect=lambda name: BINARIES.get(name)):
            resp = self.client.get(
                "/api/production-readiness?demo=1&voice_backend=file"
                "&takes_dir=delivery/fixture_takes")
        body = resp.get_json()
        self.assertEqual(body["mode"], "demo")
        self.assertIn("not real production", body["note"])
        self.assertFalse(body["network_checked"])


class CommandLineEnforcementTests(unittest.TestCase):
    """`studio.py produce` refuses a production run before creating a job."""

    def test_production_run_is_refused_with_exit_3_and_no_job_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "jobs"
            env = {"PATH": str(ROOT / ".venv" / "bin"),
                   "GEMINI_API_KEY": "", "DEPLOY_API_KEY": "", "HOME": str(Path.home())}
            proc = subprocess.run(
                [sys.executable, "studio.py", "produce",
                 "--topic", "Why Do Octopuses Have Three Hearts?",
                 "--out", str(out)],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                timeout=300)
            self.assertEqual(proc.returncode, 3, proc.stdout[-1500:])
            self.assertIn("PRODUCTION READINESS", proc.stdout)
            self.assertIn("REFUSED_BEFORE_JOB_CREATION", proc.stdout)
            self.assertIn("GEMINI_API_KEY not set", proc.stdout)
            self.assertNotIn(FAKE_KEY, proc.stdout)
            self.assertFalse(out.exists() and any(out.iterdir()),
                             "a refused run must not create a job directory")

    def test_skip_network_probe_still_requires_key_and_pocket_tts(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty_bin = Path(tmp) / "empty_bin"
            empty_bin.mkdir()
            env = {"PATH": str(empty_bin),
                   "GEMINI_API_KEY": "", "DEPLOY_API_KEY": "", "HOME": str(Path.home())}
            proc = subprocess.run(
                [sys.executable, "studio.py", "produce",
                 "--topic", "Test", "--out", str(Path(tmp) / "jobs"),
                 "--skip-network-probe"],
                cwd=str(ROOT), env=env, capture_output=True, text=True,
                timeout=300)
        self.assertEqual(proc.returncode, 3, proc.stdout[-1200:])
        payload = json.loads(proc.stdout[proc.stdout.index("{"):])
        self.assertEqual(payload["status"], "REFUSED_BEFORE_JOB_CREATION")
        self.assertFalse(payload["network_checked"])
        self.assertIn("gemini_api_key", payload["missing"])
        self.assertIn("pocket_tts", payload["missing"])
        self.assertNotIn("gemini_endpoint", payload["missing"])
        self.assertNotIn("research_evidence_possible", payload["missing"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
