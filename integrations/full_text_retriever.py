"""Safe retrieval and optional text extraction for open-access PDFs."""

import io
import http.client
import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request


USER_AGENT = "CuriosityLabResearch/1.0 (educational research assistant)"


def _resolve_public_https_url(url):
    """Resolve an HTTPS URL and return only validated public destination IPs."""
    try:
        parsed = urllib.parse.urlsplit(url)

        if parsed.scheme.lower() != "https":
            return None

        if not parsed.hostname or parsed.username or parsed.password:
            return None

        if parsed.port not in (None, 443):
            return None

        host = parsed.hostname
        if host.lower() == "localhost" or host.lower().endswith(".localhost"):
            return None

        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not records:
            return None

        addresses = []
        for record in records:
            ip = ipaddress.ip_address(record[4][0])
            # Reject the entire hostname if even one answer is not globally routable.
            if not ip.is_global:
                return None
            if str(ip) not in addresses:
                addresses.append(str(ip))

        return host, 443, addresses

    except (ValueError, OSError, UnicodeError):
        return None


def _validate_public_https_url(url):
    """Return whether the URL resolves exclusively to globally routable IPs."""
    return _resolve_public_https_url(url) is not None


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to a previously validated IP address."""

    def __init__(self, host, pinned_ip, **kwargs):
        self._pinned_ip = pinned_ip
        super().__init__(host, **kwargs)

    def connect(self):
        # Connect to the validated IP, not by resolving the hostname again.
        sock = socket.create_connection(
            (self._pinned_ip, self.port),
            self.timeout,
            self.source_address,
        )
        self.sock = self._context.wrap_socket(
            sock,
            server_hostname=self.host,
        )


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    """Resolve, validate, and pin each HTTPS request, including redirects."""

    def https_open(self, req):
        resolved = _resolve_public_https_url(req.full_url)
        if resolved is None:
            raise urllib.error.URLError("Unsafe HTTPS destination")

        host, port, addresses = resolved
        pinned_ip = addresses[0]

        def connection_factory(request_host, **kwargs):
            return _PinnedHTTPSConnection(
                request_host,
                pinned_ip=pinned_ip,
                **kwargs,
            )

        return self.do_open(connection_factory, req)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject redirects to non-public or non-HTTPS destinations."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _validate_public_https_url(newurl):
            raise urllib.error.URLError("Unsafe redirect destination")
        return super().redirect_request(
            req, fp, code, msg, headers, newurl
        )


class FullTextRetriever:
    MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024
    MAX_PAGES = 30
    MAX_TEXT_CHARS = 200_000

    def __init__(self, timeout=20):
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _SafeRedirectHandler(),
            _PinnedHTTPSHandler(),
        )

    @staticmethod
    def _candidate_urls(source):
        urls = []

        if not isinstance(source, dict):
            return urls

        if source.get("pdf_url"):
            urls.append(source["pdf_url"])

        for location in source.get("oa_locations", []):
            if isinstance(location, dict) and location.get("pdf_url"):
                urls.append(location["pdf_url"])

        # Preserve order and remove duplicates.
        return list(dict.fromkeys(url for url in urls if isinstance(url, str)))

    def _download_pdf(self, url):
        if not _validate_public_https_url(url):
            return None, "UNSAFE_URL"

        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/pdf",
            },
        )

        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if response.status != 200:
                    return None, "HTTP_ERROR"

                content_length = response.headers.get("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > self.MAX_DOWNLOAD_BYTES:
                            return None, "FILE_TOO_LARGE"
                    except ValueError:
                        pass

                content_type = (
                    response.headers.get("Content-Type", "")
                    .split(";")[0].strip().lower()
                )
                data = response.read(self.MAX_DOWNLOAD_BYTES + 1)

                if len(data) > self.MAX_DOWNLOAD_BYTES:
                    return None, "FILE_TOO_LARGE"

                if not data.startswith(b"%PDF-"):
                    return None, "NOT_A_PDF"

                if content_type not in (
                    "", "application/pdf", "application/octet-stream"
                ):
                    return None, "INVALID_CONTENT_TYPE"

                return data, "PDF_DOWNLOADED"

        except urllib.error.HTTPError as exc:
            return None, f"HTTP_ERROR_{exc.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return None, "DOWNLOAD_FAILED"

    def _extract_text(self, pdf_bytes):
        try:
            from pypdf import PdfReader
        except ImportError:
            return None, "PARSER_UNAVAILABLE"

        try:
            reader = PdfReader(io.BytesIO(pdf_bytes), strict=True)
            parts = []

            for page in reader.pages[:self.MAX_PAGES]:
                text = page.extract_text() or ""
                if text:
                    parts.append(text)

                if sum(len(part) for part in parts) >= self.MAX_TEXT_CHARS:
                    break

            extracted = "\n".join(parts).strip()
            if not extracted:
                return None, "NO_EXTRACTABLE_TEXT"

            return extracted[:self.MAX_TEXT_CHARS], "TEXT_EXTRACTED"

        except Exception:
            return None, "EXTRACTION_FAILED"

    def retrieve(self, source):
        """Retrieve one legal OA PDF candidate and optionally extract text."""
        result = {
            "retrieval_status": "FULL_TEXT_UNAVAILABLE",
            "download_status": "NOT_ATTEMPTED",
            "text_extraction_status": "NOT_ATTEMPTED",
            "full_text": None,
            "full_text_length": 0,
            "retrieved_url": None,
        }

        urls = self._candidate_urls(source)
        if not urls:
            result["download_status"] = "NO_OPEN_ACCESS_PDF"
            return result

        last_status = "DOWNLOAD_FAILED"

        for url in urls:
            pdf_bytes, status = self._download_pdf(url)
            last_status = status

            if pdf_bytes is None:
                continue

            text, extraction_status = self._extract_text(pdf_bytes)
            result.update({
                "download_status": "PDF_DOWNLOADED",
                "text_extraction_status": extraction_status,
                "retrieved_url": url,
                "full_text": text,
                "full_text_length": len(text or ""),
            })

            if text:
                result["retrieval_status"] = "FULL_TEXT_AVAILABLE"
            else:
                result["retrieval_status"] = "FULL_TEXT_UNAVAILABLE"

            return result

        result["download_status"] = last_status
        return result
