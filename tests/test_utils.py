import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.utils import parse_json_response, slugify, word_count


class UtilityTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("Why is Space Silent?"), "why-is-space-silent")

    def test_word_count(self):
        self.assertEqual(word_count("Sound travels through air, water, and rock."), 7)

    def test_parse_json_fenced(self):
        self.assertEqual(parse_json_response('```json\n{"ok": true}\n```'), {"ok": True})


    def test_parse_json_with_commentary(self):
        response = 'Here is the result:\n{"topic": "Earthquake", "valid": true}\nDone.'
        expected = {"topic": "Earthquake", "valid": True}
        self.assertEqual(parse_json_response(response), expected)

    def test_parse_json_malformed_object(self):
        response = '{"topic": "Earthquake", "valid": }'
        with self.assertRaisesRegex(ValueError, "malformed JSON"):
            parse_json_response(response)

    def test_parse_json_rejects_array(self):
        response = '[{"topic": "Earthquake"}]'
        with self.assertRaisesRegex(ValueError, "JSON object"):
            parse_json_response(response)

    def test_parse_json_rejects_empty_response(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            parse_json_response("   ")

    def test_parse_json_rejects_non_string(self):
        with self.assertRaisesRegex(ValueError, "must be a string"):
            parse_json_response(None)


if __name__ == "__main__":
    unittest.main()
