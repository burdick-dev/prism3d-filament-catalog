from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from catalog import sheets


def serve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, handler: Callable[[httpx.Request], httpx.Response]) -> None:
    monkeypatch.setattr(sheets, "CACHE", tmp_path)
    made = sheets.client
    monkeypatch.setattr(sheets, "client", lambda: made(httpx.MockTransport(handler)))


class Broken(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield b"%PDF-1.7 part"
        raise httpx.ReadError("connection reset")


def test_a_sheet_the_maker_serves_is_kept_by_its_sha256(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, content=b"%PDF-1.7"))
    assert sheets.fetch_sheet("https://example.com/a.pdf") == b"%PDF-1.7"
    assert (tmp_path / f"{sheets.sha256(b'%PDF-1.7')}.pdf").exists()


def test_a_redirect_with_nowhere_to_go_is_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(302))
    assert sheets.fetch_sheet("https://example.com/a.pdf") == "HTTP 302"
    assert list(tmp_path.iterdir()) == []


def test_a_redirect_to_the_sheet_is_followed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old.pdf":
            return httpx.Response(302, headers={"location": "https://example.com/a.pdf"})
        return httpx.Response(200, content=b"%PDF-1.7")

    serve(monkeypatch, tmp_path, handler)
    assert sheets.fetch_sheet("https://example.com/old.pdf") == b"%PDF-1.7"


def test_a_transfer_that_breaks_raises_instead_of_reading_as_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, stream=Broken()))
    with pytest.raises(httpx.ReadError):
        sheets.fetch_sheet("https://example.com/a.pdf")
    assert list(tmp_path.iterdir()) == []
