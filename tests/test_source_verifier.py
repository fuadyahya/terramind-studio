import unittest
from unittest.mock import patch

from integrations.source_verifier import (
    SourceVerifier,
    normalize_doi,
)


class SourceVerifierTests(unittest.TestCase):

    def setUp(self):
        self.verifier = SourceVerifier()

    def test_normalize_doi(self):
        self.assertEqual(
            normalize_doi("https://doi.org/10.1234/Example"),
            "10.1234/example",
        )
        self.assertEqual(
            normalize_doi("doi:10.1234/example"),
            "10.1234/example",
        )

    def test_invalid_doi(self):
        result = self.verifier.verify_doi("not-a-doi")
        self.assertEqual(result["status"], "INVALID_DOI")

    def test_metadata_match(self):
        candidate = {
            "title": "Earthquake Rupture Mechanisms",
            "authors": ["Jane Smith"],
            "publication_year": 2024,
        }
        registered = {
            "title": "Earthquake Rupture Mechanisms",
            "authors": ["Jane Smith"],
            "publication_year": 2024,
        }

        result = self.verifier.compare_metadata(
            candidate, registered
        )

        self.assertEqual(result["status"], "MATCH")
        self.assertEqual(result["title_similarity"], 1.0)
        self.assertTrue(result["author_match"])
        self.assertTrue(result["year_match"])

    def test_metadata_mismatch(self):
        candidate = {
            "title": "Ocean Chemistry",
            "authors": ["Jane Smith"],
            "publication_year": 2024,
        }
        registered = {
            "title": "Earthquake Rupture Mechanisms",
            "authors": ["John Doe"],
            "publication_year": 2020,
        }

        result = self.verifier.compare_metadata(
            candidate, registered
        )

        self.assertEqual(result["status"], "MISMATCH")
        self.assertIn("TITLE_MISMATCH", result["mismatches"])
        self.assertIn("AUTHOR_MISMATCH", result["mismatches"])
        self.assertIn("YEAR_MISMATCH", result["mismatches"])

    @patch.object(SourceVerifier, "_get_json")
    def test_doi_registered(self, mock_get_json):
        mock_get_json.return_value = {
            "message": {
                "DOI": "10.1234/example",
                "title": ["Example Paper"],
                "author": [
                    {"given": "Jane", "family": "Smith"}
                ],
                "published": {"date-parts": [[2024, 1, 1]]},
                "container-title": ["Example Journal"],
                "publisher": "Example Publisher",
            }
        }

        result = self.verifier.verify_doi("10.1234/example")

        self.assertEqual(result["status"], "DOI_REGISTERED")
        self.assertEqual(
            result["metadata"]["title"], "Example Paper"
        )
        self.assertEqual(
            result["metadata"]["publication_year"], 2024
        )

    @patch.object(SourceVerifier, "_get_json")
    def test_doi_api_failure(self, mock_get_json):
        from urllib.error import URLError

        mock_get_json.side_effect = URLError("connection failed")

        result = self.verifier.verify_doi("10.1234/example")

        self.assertEqual(result["status"], "API_UNAVAILABLE")

    def test_landing_page_rejects_invalid_scheme(self):
        result = self.verifier.check_landing_page(
            "file:///etc/passwd"
        )
        self.assertEqual(result["status"], "UNKNOWN")

    @patch.object(SourceVerifier, "check_landing_page")
    @patch.object(SourceVerifier, "verify_doi")
    def test_source_verification_never_verifies_evidence(
        self, mock_doi, mock_landing
    ):
        mock_doi.return_value = {
            "doi": "10.1234/example",
            "status": "DOI_REGISTERED",
            "metadata": {
                "title": "Example Paper",
                "authors": ["Jane Smith"],
                "publication_year": 2024,
            },
            "error": None,
        }
        mock_landing.return_value = {
            "status": "ACCESSIBLE",
            "http_status": 200,
            "error": None,
        }

        source = {
            "source_id": "doi:10.1234/example",
            "doi": "10.1234/example",
            "title": "Example Paper",
            "authors": ["Jane Smith"],
            "publication_year": 2024,
            "source_url": "https://example.org/paper",
        }

        result = self.verifier.verify_source(source)

        self.assertEqual(
            result["identity_verification"]["status"],
            "IDENTITY_VERIFIED",
        )
        self.assertEqual(result["evidence_status"], "NOT_YET_CHECKED")
        self.assertEqual(
            result["source_status"], "candidate_not_checked"
        )


if __name__ == "__main__":
    unittest.main()
