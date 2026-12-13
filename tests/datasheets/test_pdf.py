import hashlib
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from catalog.datasheets import pdf
from catalog.web import client


def serve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, handler: Callable[[httpx.Request], httpx.Response]) -> None:
    monkeypatch.setattr(pdf, "CACHE", tmp_path)
    monkeypatch.setattr(pdf, "client", lambda: client(httpx.MockTransport(handler)))


class Broken(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield b"%PDF-1.7 part"
        raise httpx.ReadError("connection reset")


def test_a_sheet_is_saved_by_sha256_and_reused_without_another_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url = "https://example.test/a.pdf"
    data = b"%PDF-1.7"
    digest = hashlib.sha256(data).hexdigest()
    requests: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url)
        return httpx.Response(200, content=data)

    serve(monkeypatch, tmp_path, handler)
    assert not pdf.cached(digest)
    assert pdf.fetch_sheet(url, known=digest) == data
    assert pdf.cached(digest)
    assert (tmp_path / f"{digest}.pdf").read_bytes() == data
    assert pdf.fetch_sheet(url, known=digest) == data
    assert requests == [httpx.URL(url)]


def test_a_redirect_with_nowhere_to_go_is_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(302))
    assert pdf.fetch_sheet("https://example.com/a.pdf") == "HTTP 302"
    assert list(tmp_path.iterdir()) == []


def test_a_redirect_to_the_sheet_is_followed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old.pdf":
            return httpx.Response(302, headers={"location": "https://example.com/a.pdf"})
        return httpx.Response(200, content=b"%PDF-1.7")

    serve(monkeypatch, tmp_path, handler)
    assert pdf.fetch_sheet("https://example.com/old.pdf") == b"%PDF-1.7"


def test_a_redirect_is_not_followed_when_asked_not_to(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(301, headers={"location": "https://example.com/elsewhere"})

    serve(monkeypatch, tmp_path, handler)
    assert pdf.fetch_sheet("https://example.com/page", redirects=False) == (
        "HTTP 301, a redirect to <https://example.com/elsewhere> not followed"
    )
    assert asked == ["/page"]
    assert list(tmp_path.iterdir()) == []
    # A redirect that says nowhere is unavailable as its status alone.
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(302))
    assert pdf.fetch_sheet("https://example.com/page", redirects=False) == "HTTP 302"


@pytest.mark.parametrize(("message", "expected"), [("cannot connect", "cannot connect"), ("", "ConnectError")])
def test_a_connection_failure_before_the_response_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, message: str, expected: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(message, request=request)

    serve(monkeypatch, tmp_path, handler)
    assert pdf.fetch_sheet("https://example.test/a.pdf") == expected
    assert list(tmp_path.iterdir()) == []


def test_a_transfer_that_breaks_raises_instead_of_reading_as_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, stream=Broken()))
    with pytest.raises(httpx.ReadError):
        pdf.fetch_sheet("https://example.com/a.pdf")
    assert list(tmp_path.iterdir()) == []
