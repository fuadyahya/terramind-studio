import pytest

from integrations.full_text_retriever import (
    FullTextRetriever,
    _validate_public_https_url,
)


def test_retriever_reports_no_pdf_candidate():
    result = FullTextRetriever().retrieve({
        "title": "Paper without OA PDF",
        "is_oa": False,
    })

    assert result["retrieval_status"] == "FULL_TEXT_UNAVAILABLE"
    assert result["download_status"] == "NO_OPEN_ACCESS_PDF"
    assert result["full_text"] is None


def test_retriever_rejects_unsafe_url():
    retriever = FullTextRetriever()

    result = retriever.retrieve({
        "pdf_url": "http://127.0.0.1/private.pdf",
    })

    assert result["download_status"] == "UNSAFE_URL"
    assert result["full_text"] is None


def test_retriever_rejects_non_pdf_response(monkeypatch):
    retriever = FullTextRetriever()

    monkeypatch.setattr(
        "integrations.full_text_retriever._validate_public_https_url",
        lambda url: True,
    )

    class FakeHeaders:
        def get(self, key, default=None):
            return "text/html" if key == "Content-Type" else default

    class FakeResponse:
        status = 200
        headers = FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return b"<html>Not a PDF</html>"

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    retriever.opener = FakeOpener()

    result = retriever.retrieve({
        "pdf_url": "https://example.org/not-a-pdf",
    })

    assert result["download_status"] == "NOT_A_PDF"
    assert result["full_text"] is None


def test_retriever_keeps_download_and_extraction_status_separate(monkeypatch):
    retriever = FullTextRetriever()

    monkeypatch.setattr(
        "integrations.full_text_retriever._validate_public_https_url",
        lambda url: True,
    )
    monkeypatch.setattr(
        retriever,
        "_download_pdf",
        lambda url: (b"%PDF-1.7 fake", "PDF_DOWNLOADED"),
    )
    monkeypatch.setattr(
        retriever,
        "_extract_text",
        lambda data: (None, "PARSER_UNAVAILABLE"),
    )

    result = retriever.retrieve({
        "pdf_url": "https://example.org/paper.pdf",
    })

    assert result["download_status"] == "PDF_DOWNLOADED"
    assert result["text_extraction_status"] == "PARSER_UNAVAILABLE"
    assert result["retrieval_status"] == "FULL_TEXT_UNAVAILABLE"
    assert result["full_text"] is None


def test_url_validator_rejects_non_https_and_localhost():
    assert not _validate_public_https_url("http://example.org/paper.pdf")
    assert not _validate_public_https_url("https://localhost/paper.pdf")
    assert not _validate_public_https_url("https://127.0.0.1/paper.pdf")


def _make_test_pdf(text):
    """Create a small valid PDF containing extractable text."""
    from io import BytesIO

    from pypdf import PdfWriter
    from pypdf.generic import (
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
    )

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)

    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)

    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): font_ref,
        })
    })
    page[NameObject("/Resources")] = resources

    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = DecodedStreamObject()
    stream.set_data(
        f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode("latin-1")
    )
    page[NameObject("/Contents")] = writer._add_object(stream)

    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_extracts_text_from_real_pdf():
    retriever = FullTextRetriever()
    pdf_bytes = _make_test_pdf(
        "TerraMind earthquake evidence extraction test"
    )

    text, status = retriever._extract_text(pdf_bytes)

    assert status == "TEXT_EXTRACTED"
    assert "TerraMind" in text
    assert "earthquake" in text
    assert len(text) > 0


def test_extracts_multiple_pages_from_real_pdf():
    from io import BytesIO
    from pypdf import PdfReader, PdfWriter

    retriever = FullTextRetriever()
    writer = PdfWriter()

    for page_text in ("First page evidence", "Second page evidence"):
        page_pdf = PdfReader(BytesIO(_make_test_pdf(page_text)))
        writer.add_page(page_pdf.pages[0])

    output = BytesIO()
    writer.write(output)

    text, status = retriever._extract_text(output.getvalue())

    assert status == "TEXT_EXTRACTED"
    assert "First page evidence" in text
    assert "Second page evidence" in text


def test_invalid_pdf_returns_extraction_failed():
    retriever = FullTextRetriever()

    text, status = retriever._extract_text(
        b"%PDF-1.7 this is not a valid PDF structure"
    )

    assert text is None
    assert status == "EXTRACTION_FAILED"


def test_pdf_without_text_layer_returns_no_extractable_text():
    retriever = FullTextRetriever()

    # A valid blank PDF has no extractable text.
    from pypdf import PdfWriter
    from io import BytesIO

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)

    output = BytesIO()
    writer.write(output)

    text, status = retriever._extract_text(output.getvalue())

    assert text is None
    assert status == "NO_EXTRACTABLE_TEXT"


def test_download_rejects_content_length_above_limit(monkeypatch):
    retriever = FullTextRetriever()
    monkeypatch.setattr(
        "integrations.full_text_retriever._validate_public_https_url",
        lambda url: True,
    )

    class FakeHeaders:
        def get(self, key, default=None):
            if key == "Content-Length":
                return str(retriever.MAX_DOWNLOAD_BYTES + 1)
            if key == "Content-Type":
                return "application/pdf"
            return default

    class FakeResponse:
        status = 200
        headers = FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            raise AssertionError("Oversized response should not be read.")

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    retriever.opener = FakeOpener()

    data, status = retriever._download_pdf(
        "https://example.org/large.pdf"
    )

    assert data is None
    assert status == "FILE_TOO_LARGE"


def test_download_rejects_actual_bytes_above_limit(monkeypatch):
    retriever = FullTextRetriever()
    monkeypatch.setattr(
        "integrations.full_text_retriever._validate_public_https_url",
        lambda url: True,
    )

    class FakeHeaders:
        def get(self, key, default=None):
            return "application/pdf" if key == "Content-Type" else default

    class FakeResponse:
        status = 200
        headers = FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            assert limit == retriever.MAX_DOWNLOAD_BYTES + 1
            return b"%PDF-" + b"x" * retriever.MAX_DOWNLOAD_BYTES

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    retriever.opener = FakeOpener()

    data, status = retriever._download_pdf(
        "https://example.org/large.pdf"
    )

    assert data is None
    assert status == "FILE_TOO_LARGE"


def test_extraction_respects_max_page_limit(monkeypatch):
    from io import BytesIO
    from pypdf import PdfReader, PdfWriter

    single_page = PdfReader(BytesIO(_make_test_pdf("PAGE_MARKER"))).pages[0]
    writer = PdfWriter()

    for _ in range(FullTextRetriever.MAX_PAGES + 5):
        writer.add_page(single_page)

    output = BytesIO()
    writer.write(output)

    retriever = FullTextRetriever()
    text, status = retriever._extract_text(output.getvalue())

    assert status == "TEXT_EXTRACTED"
    assert text.count("PAGE_MARKER") == FullTextRetriever.MAX_PAGES


def test_extraction_respects_max_text_characters():
    retriever = FullTextRetriever()
    long_text = "A" * (FullTextRetriever.MAX_TEXT_CHARS + 10_000)

    pdf_bytes = _make_test_pdf(long_text)
    text, status = retriever._extract_text(pdf_bytes)

    assert status == "TEXT_EXTRACTED"
    assert len(text) <= FullTextRetriever.MAX_TEXT_CHARS


def test_redirect_rejects_private_destination():
    from integrations.full_text_retriever import _SafeRedirectHandler
    import urllib.error

    handler = _SafeRedirectHandler()

    with pytest.raises(urllib.error.URLError):
        handler.redirect_request(
            None,
            None,
            302,
            "Found",
            {},
            "https://127.0.0.1/private.pdf",
        )


def test_dns_resolver_rejects_private_or_mixed_addresses(monkeypatch):
    import socket
    from integrations.full_text_retriever import _resolve_public_https_url

    private_record = (
        socket.AF_INET,
        socket.SOCK_STREAM,
        6,
        "",
        ("127.0.0.1", 443),
    )
    monkeypatch.setattr(
        "integrations.full_text_retriever.socket.getaddrinfo",
        lambda *args, **kwargs: [private_record],
    )

    assert _resolve_public_https_url("https://example.org/paper.pdf") is None


def test_dns_resolver_accepts_public_address(monkeypatch):
    import socket
    from integrations.full_text_retriever import _resolve_public_https_url

    public_record = (
        socket.AF_INET,
        socket.SOCK_STREAM,
        6,
        "",
        ("93.184.216.34", 443),
    )
    monkeypatch.setattr(
        "integrations.full_text_retriever.socket.getaddrinfo",
        lambda *args, **kwargs: [public_record],
    )

    result = _resolve_public_https_url("https://example.org/paper.pdf")

    assert result == ("example.org", 443, ["93.184.216.34"])


def test_pinned_connection_uses_validated_ip_and_original_tls_hostname(monkeypatch):
    from integrations.full_text_retriever import _PinnedHTTPSConnection

    calls = {}

    class FakeSocket:
        pass

    class FakeContext:
        import ssl

        verify_mode = ssl.CERT_REQUIRED
        check_hostname = True

        def wrap_socket(self, sock, server_hostname):
            calls["server_hostname"] = server_hostname
            calls["socket"] = sock
            return sock

    fake_socket = FakeSocket()

    def fake_create_connection(address, timeout, source_address):
        calls["address"] = address
        return fake_socket

    monkeypatch.setattr(
        "integrations.full_text_retriever.socket.create_connection",
        fake_create_connection,
    )

    connection = _PinnedHTTPSConnection(
        "example.org",
        pinned_ip="93.184.216.34",
        context=FakeContext(),
    )
    connection.connect()

    assert calls["address"] == ("93.184.216.34", 443)
    assert calls["server_hostname"] == "example.org"
    assert connection.sock is fake_socket


def test_https_handler_passes_validated_ip_to_connection_factory(monkeypatch):
    from integrations.full_text_retriever import _PinnedHTTPSHandler
    from urllib.request import Request

    handler = _PinnedHTTPSHandler()
    captured = {}

    monkeypatch.setattr(
        "integrations.full_text_retriever._resolve_public_https_url",
        lambda url: ("example.org", 443, ["93.184.216.34"]),
    )

    def fake_do_open(factory, request):
        connection = factory(request.host, timeout=10)
        captured["connection"] = connection
        return "mock-response"

    monkeypatch.setattr(handler, "do_open", fake_do_open)

    request = Request("https://example.org/paper.pdf")
    result = handler.https_open(request)

    assert result == "mock-response"
    assert captured["connection"]._pinned_ip == "93.184.216.34"
    assert captured["connection"].host == "example.org"
