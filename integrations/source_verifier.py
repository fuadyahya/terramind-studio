"""Publication identity verification for Curiosity Lab.

This module verifies publication identity metadata, not scientific claims.
It never marks a source as evidence-verified.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher


USER_AGENT = "CuriosityLabSourceVerifier/1.0 (educational research assistant)"
CROSSREF_API = "https://api.crossref.org/works/"


def normalize_doi(value):
    """Normalize common DOI representations."""
    doi = str(value or "").strip().lower()

    prefixes = (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    )

    for prefix in prefixes:
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
            break

    doi = doi.rstrip(" .,;")
    if not re.match(r"^10\.\d{4,9}/\S+$", doi):
        return None

    return doi


def _normalize_text(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _title_similarity(candidate, registered):
    left = _normalize_text(candidate)
    right = _normalize_text(registered)

    if not left or not right:
        return None

    return round(SequenceMatcher(None, left, right).ratio(), 3)


def _author_match(candidate_authors, registered_authors):
    if not candidate_authors or not registered_authors:
        return None

    candidate_names = [
        _normalize_text(name) for name in candidate_authors if name
    ]
    registered_names = [
        _normalize_text(name) for name in registered_authors if name
    ]

    if not candidate_names or not registered_names:
        return None

    for candidate in candidate_names:
        for registered in registered_names:
            if candidate == registered:
                return True
            if len(candidate) > 5 and len(registered) > 5:
                if candidate in registered or registered in candidate:
                    return True

    return False


class SourceVerifier:
    def __init__(self, timeout=10):
        self.timeout = timeout

    def _get_json(self, url):
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
        )

        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP status {response.status}")
            return json.loads(response.read().decode("utf-8"))

    def verify_doi(self, doi):
        normalized = normalize_doi(doi)

        if not normalized:
            return {
                "doi": None,
                "status": "INVALID_DOI",
                "metadata": None,
                "error": "DOI format is invalid or missing.",
            }

        encoded_doi = urllib.parse.quote(normalized, safe="/()")
        url = CROSSREF_API + encoded_doi

        try:
            payload = self._get_json(url)
            message = payload.get("message", {})

            if not isinstance(message, dict) or not message:
                return {
                    "doi": normalized,
                    "status": "INVALID_RESPONSE",
                    "metadata": None,
                    "error": "Crossref returned no publication metadata.",
                }

            authors = []
            for author in message.get("author", []):
                name = " ".join(
                    part for part in (
                        author.get("given"),
                        author.get("family"),
                    ) if part
                ).strip()
                if name:
                    authors.append(name)

            titles = message.get("title") or []
            container_titles = message.get("container-title") or []
            date_parts = (
                message.get("published", {}).get("date-parts")
                or message.get("created", {}).get("date-parts")
                or [[None]]
            )

            return {
                "doi": normalized,
                "status": "DOI_REGISTERED",
                "metadata": {
                    "title": titles[0] if titles else None,
                    "authors": authors,
                    "publication_year": (
                        date_parts[0][0]
                        if date_parts and date_parts[0]
                        else None
                    ),
                    "journal": (
                        container_titles[0] if container_titles else None
                    ),
                    "publisher": message.get("publisher"),
                    "registered_doi": normalize_doi(message.get("DOI")),
                },
                "error": None,
            }

        except urllib.error.HTTPError as exc:
            status = "DOI_NOT_FOUND" if exc.code == 404 else "API_ERROR"
            return {
                "doi": normalized,
                "status": status,
                "metadata": None,
                "error": f"Crossref HTTP error: {exc.code}",
            }
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {
                "doi": normalized,
                "status": "API_UNAVAILABLE",
                "metadata": None,
                "error": str(exc),
            }
        except (ValueError, TypeError, KeyError) as exc:
            return {
                "doi": normalized,
                "status": "INVALID_RESPONSE",
                "metadata": None,
                "error": str(exc),
            }

    def compare_metadata(self, candidate, registered):
        candidate = candidate if isinstance(candidate, dict) else {}
        registered = registered if isinstance(registered, dict) else {}

        title_score = _title_similarity(
            candidate.get("title"),
            registered.get("title"),
        )

        author_match = _author_match(
            candidate.get("authors"),
            registered.get("authors"),
        )

        candidate_year = candidate.get("publication_year")
        registered_year = registered.get("publication_year")

        year_match = None
        if candidate_year is not None and registered_year is not None:
            try:
                year_match = int(candidate_year) == int(registered_year)
            except (TypeError, ValueError):
                year_match = False

        mismatches = []

        if title_score is not None and title_score < 0.50:
            mismatches.append("TITLE_MISMATCH")

        if author_match is False:
            mismatches.append("AUTHOR_MISMATCH")

        if year_match is False:
            mismatches.append("YEAR_MISMATCH")

        if mismatches:
            status = "MISMATCH"
        elif title_score is not None and title_score >= 0.85:
            status = "MATCH"
        else:
            status = "PARTIAL_MATCH"

        return {
            "status": status,
            "title_similarity": title_score,
            "author_match": author_match,
            "year_match": year_match,
            "mismatches": mismatches,
        }

    def check_landing_page(self, url):
        if not url:
            return {
                "status": "UNKNOWN",
                "http_status": None,
                "error": "No landing page URL supplied.",
            }

        try:
            parsed = urllib.parse.urlparse(str(url))

            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError("Only valid HTTP/HTTPS URLs are allowed.")

            request = urllib.request.Request(
                str(url),
                headers={"User-Agent": USER_AGENT},
                method="HEAD",
            )

            with urllib.request.urlopen(
                request, timeout=self.timeout
            ) as response:
                status_code = response.status

            return {
                "status": (
                    "ACCESSIBLE" if 200 <= status_code < 400
                    else "INACCESSIBLE"
                ),
                "http_status": status_code,
                "error": None,
            }

        except urllib.error.HTTPError as exc:
            return {
                "status": "INACCESSIBLE",
                "http_status": exc.code,
                "error": str(exc),
            }
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {
                "status": "UNKNOWN",
                "http_status": None,
                "error": str(exc),
            }
        except ValueError as exc:
            return {
                "status": "UNKNOWN",
                "http_status": None,
                "error": str(exc),
            }

    def verify_source(self, source, check_landing_page=True):
        source = source if isinstance(source, dict) else {}

        doi_result = self.verify_doi(source.get("doi"))

        if doi_result["status"] != "DOI_REGISTERED":
            identity = {
                "status": "IDENTITY_UNVERIFIED",
                "metadata_comparison": None,
            }
        else:
            comparison = self.compare_metadata(
                source,
                doi_result["metadata"],
            )

            if comparison["status"] == "MATCH":
                identity_status = "IDENTITY_VERIFIED"
            elif comparison["status"] == "MISMATCH":
                identity_status = "IDENTITY_MISMATCH"
            else:
                identity_status = "IDENTITY_PARTIAL"

            identity = {
                "status": identity_status,
                "metadata_comparison": comparison,
            }

        landing = (
            self.check_landing_page(
                source.get("source_url") or source.get("landing_page")
            )
            if check_landing_page
            else {
                "status": "NOT_CHECKED",
                "http_status": None,
                "error": None,
            }
        )

        return {
            "source_id": source.get("source_id"),
            "doi_verification": doi_result,
            "identity_verification": identity,
            "landing_page_check": landing,
            "evidence_status": "NOT_YET_CHECKED",
            "source_status": "candidate_not_checked",
            "limitations": [
                "DOI registration verifies publication identity metadata only.",
                "Landing page accessibility does not establish full-text access.",
                "Metadata matching does not establish claim-level evidence.",
                "Scientific evidence still requires independent review.",
            ],
        }
