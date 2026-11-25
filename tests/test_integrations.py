import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from integrations.transcribe_audio import format_srt_time


class IntegrationTests(unittest.TestCase):
    def test_srt_time_format(self):
        self.assertEqual(format_srt_time(0), "00:00:00,000")
        self.assertEqual(format_srt_time(61.234), "00:01:01,234")
        self.assertEqual(format_srt_time(3661.999), "01:01:01,999")

    def test_github_registry_has_unique_ids(self):
        registry = json.loads((ROOT / "integrations" / "github_repos.json").read_text(encoding="utf-8"))
        ids = [repo["id"] for repo in registry["repositories"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("pocket-tts", ids)
        self.assertIn("faster-whisper", ids)
        self.assertIn("google-api-python-client", ids)


if __name__ == "__main__":
    unittest.main()
