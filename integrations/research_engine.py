"""Lightweight scholarly search for Curiosity Lab."""

import json
import logging
import random
import time
import urllib.parse
import urllib.request
import urllib.error
from html.parser import HTMLParser

logger = logging.getLogger(__name__)


USER_AGENT = "CuriosityLabResearch/1.0 (educational research assistant)"


def _parse_retry_after(value, default=None):
    """Parse a Retry-After header (delay-seconds or HTTP-date)."""
    if not value:
        return default
    try:
        return max(0.0, float(str(value).strip()))
    except (TypeError, ValueError):
        pass
    try:
        from datetime import datetime, timezone
        from email.utils import parsedate_to_datetime

        parsed = parsedate_to_datetime(str(value).strip())
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return max(
            0.0,
            (parsed - datetime.now(timezone.utc)).total_seconds(),
        )
    except Exception:
        return default


class ResearchRateLimited(RuntimeError):
    """A research provider kept returning 429 after all retries."""

    def __init__(self, message, status=429, retry_after=None, provider=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.provider = provider


class _TextExtractor(HTMLParser):
    """Remove HTML/XML markup while preserving readable text."""

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())

    def get_text(self):
        return " ".join(self.parts)


def _clean_abstract(value):
    if not value:
        return None

    parser = _TextExtractor()
    try:
        parser.feed(value)
        parser.close()
        result = parser.get_text()
    except Exception:
        return None

    return result or None


def _reconstruct_openalex_abstract(inverted_index):
    """Reconstruct OpenAlex abstract from its inverted index."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return None

    positions = {}

    for word, indexes in inverted_index.items():
        if not isinstance(indexes, list):
            continue

        for index in indexes:
            if isinstance(index, int) and index >= 0:
                positions[index] = word

    if not positions:
        return None

    words = [
        positions.get(index, "")
        for index in range(max(positions) + 1)
    ]

    result = " ".join(word for word in words if word)
    return result or None


class ResearchEngine:
    """Scholarly search with bounded per-provider retries.

    Retries are capped (``max_retries``), respect the ``Retry-After``
    header when present, and back off exponentially with jitter
    otherwise, so a rate-limited provider can never stall a production
    run. A provider that still fails is isolated: the other provider's
    results are kept, and only a total failure raises.
    """

    def __init__(
        self,
        timeout=20,
        mailto=None,
        max_retries=2,
        backoff_base=1.0,
        max_sleep=8.0,
        sleep=time.sleep,
        rng=None,
    ):
        self.timeout = timeout
        self.mailto = mailto
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = float(backoff_base)
        self.max_sleep = float(max_sleep)
        self._sleep = sleep
        self._rng = rng if rng is not None else random.Random()

    def _get_json(self, url):
        provider = urllib.parse.urlparse(url).netloc or "research-api"
        attempt = 0

        while True:
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            )

            try:
                with urllib.request.urlopen(
                    request, timeout=self.timeout
                ) as response:
                    if response.status != 200:
                        raise RuntimeError(
                            f"HTTP status {response.status} from {provider}"
                        )
                    return json.loads(response.read().decode("utf-8"))

            except urllib.error.HTTPError as exc:
                code = exc.code
                retryable = code == 429 or 500 <= code < 600
                retry_after = _parse_retry_after(
                    exc.headers.get("Retry-After") if exc.headers else None,
                    None,
                )

                if retryable and attempt < self.max_retries:
                    if retry_after is not None:
                        delay = min(retry_after, 30.0)
                    else:
                        delay = min(
                            self.max_sleep,
                            self.backoff_base * (2**attempt),
                        ) + self._rng.uniform(0, 0.5)
                    logger.warning(
                        "Research provider %s returned HTTP %s; "
                        "retrying in %.2fs (attempt %d/%d)",
                        provider,
                        code,
                        delay,
                        attempt + 1,
                        self.max_retries,
                    )
                    self._sleep(delay)
                    attempt += 1
                    continue

                if code == 429:
                    raise ResearchRateLimited(
                        f"Research API HTTP error 429 from {provider} "
                        f"(rate limited after {attempt + 1} attempt(s); "
                        f"Retry-After: "
                        f"{retry_after if retry_after is not None else 'not provided'})",
                        status=code,
                        retry_after=retry_after,
                        provider=provider,
                    ) from exc

                raise RuntimeError(
                    f"Research API HTTP error {code} from {provider}"
                ) from exc
            except urllib.error.URLError as exc:
                raise RuntimeError(
                    f"Research API connection failed ({provider}): {exc.reason}"
                ) from exc

    def search_openalex(self, query, limit=5):
        params = {
            "search": query,
            "per_page": min(max(int(limit), 1), 10),
        }

        if self.mailto:
            params["mailto"] = self.mailto

        url = (
            "https://api.openalex.org/works?"
            + urllib.parse.urlencode(params)
        )

        data = self._get_json(url)
        results = []

        for item in data.get("results", []):
            open_access = item.get("open_access")
            if not isinstance(open_access, dict):
                open_access = {}

            best_location = item.get("best_oa_location")
            if not isinstance(best_location, dict):
                best_location = {}

            raw_locations = item.get("locations", [])
            if not isinstance(raw_locations, list):
                raw_locations = []

            oa_locations = [
                {
                    "landing_page_url": location.get("landing_page_url"),
                    "pdf_url": location.get("pdf_url"),
                }
                for location in raw_locations
                if isinstance(location, dict)
                and (
                    location.get("landing_page_url")
                    or location.get("pdf_url")
                )
            ]

            results.append({
                "provider": "OpenAlex",
                "is_oa": bool(open_access.get("is_oa", False)),
                "oa_status": open_access.get("oa_status"),
                "oa_url": open_access.get("oa_url"),
                "pdf_url": best_location.get("pdf_url"),
                "oa_locations": oa_locations,
                "title": item.get("title"),
                "doi": item.get("doi"),
                "publication_year": item.get("publication_year"),
                "publication_date": item.get("publication_date"),
                "authors": [
                    author.get("author", {}).get("display_name")
                    for author in item.get("authorships", [])[:5]
                ],
                "journal": (
                    item.get("primary_location", {})
                    .get("source", {})
                    or {}
                ).get("display_name"),
                "landing_page": (
                    item.get("primary_location", {})
                    .get("landing_page_url")
                ),
                "openalex_id": item.get("id"),
                "abstract": _reconstruct_openalex_abstract(
                    item.get("abstract_inverted_index")
                ),
                "abstract_status": (
                    "AVAILABLE" if item.get("abstract_inverted_index")
                    else "NOT_AVAILABLE"
                ),
                "retrieval_status": "METADATA_RETRIEVED",
                "evidence_status": "NOT_YET_CHECKED",
            })

        return results

    def search_crossref(self, query, limit=5):
        params = {
            "query": query,
            "rows": min(max(int(limit), 1), 10),
        }

        if self.mailto:
            params["mailto"] = self.mailto

        url = (
            "https://api.crossref.org/works?"
            + urllib.parse.urlencode(params)
        )

        data = self._get_json(url)
        results = []

        for item in data.get("message", {}).get("items", []):
            authors = []

            for author in item.get("author", [])[:5]:
                name = " ".join(
                    part for part in [
                        author.get("given"),
                        author.get("family"),
                    ] if part
                )
                if name:
                    authors.append(name)

            results.append({
                "provider": "Crossref",
                "title": (
                    item.get("title") or [None]
                )[0],
                "doi": item.get("DOI"),
                "publication_year": (
                    (item.get("published", {}).get("date-parts")
                     or [[None]])[0][0]
                ),
                "authors": authors,
                "journal": (
                    item.get("container-title") or [None]
                )[0],
                "landing_page": item.get("URL"),
                "abstract": _clean_abstract(item.get("abstract")),
                "abstract_status": (
                    "AVAILABLE" if item.get("abstract")
                    else "NOT_AVAILABLE"
                ),
                "retrieval_status": "METADATA_RETRIEVED",
                "evidence_status": "NOT_YET_CHECKED",
            })

        return results

    def search(self, query, limit=5):
        result = {
            "query": query,
            "openalex": [],
            "crossref": [],
            "source_status": "candidate_not_checked",
            "provider_errors": {},
            "warning": (
                "Publication metadata is not proof that a source "
                "supports a scientific claim."
            ),
        }

        provider_errors = {}

        try:
            result["openalex"] = self.search_openalex(query, limit)
        except Exception as exc:
            logger.warning("OpenAlex search failed: %s", exc)
            provider_errors["openalex"] = str(exc)

        try:
            result["crossref"] = self.search_crossref(query, limit)
        except Exception as exc:
            logger.warning("Crossref search failed: %s", exc)
            provider_errors["crossref"] = str(exc)

        if len(provider_errors) == 2:
            raise RuntimeError(
                "Literature search failed for all providers: "
                + "; ".join(
                    f"{provider}: {error}"
                    for provider, error in sorted(provider_errors.items())
                )
            )

        result["provider_errors"] = provider_errors
        return result
