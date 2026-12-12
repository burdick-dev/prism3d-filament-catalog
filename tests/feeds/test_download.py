"""Fetching each open source within its budget."""

import gzip
import io
import json
import tarfile
from collections.abc import Iterator

import httpx
import pytest

from catalog.feeds import download
from catalog.web import client


def tarball(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"openprinttag-database-main/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def test_the_openprinttag_tarball_is_read_folder_by_folder() -> None:
    data = tarball({"data/brands/acme.yaml": b"slug: acme\n", "data/materials/acme/pla.yaml": b"slug: acme-pla\n"})
    assert download.openprinttag_from_tarball(data) == {
        "brands": [{"slug": "acme"}],
        "materials": [{"slug": "acme-pla"}],
        "packages": [],
    }


@pytest.mark.parametrize(
    ("budget", "value", "message"),
    [
        ("MOST_ENTRIES", 2, "more than 2 entries"),
        ("MOST_EXTRACTED", 20, "holds more than"),
        ("MOST_FILE", 15, "is larger than"),
    ],
)
def test_an_openprinttag_tarball_over_budget_is_refused(
    monkeypatch: pytest.MonkeyPatch, budget: str, value: int, message: str
) -> None:
    monkeypatch.setattr(download, budget, value)
    data = tarball({f"data/brands/b{at}.yaml": b"slug: a-long-slug\n" for at in range(3)})
    with pytest.raises(download.TooLarge, match=message):
        download.openprinttag_from_tarball(data)


def test_a_download_over_budget_is_refused() -> None:
    http = client(httpx.MockTransport(lambda request: httpx.Response(200, content=b"x" * 100)))
    with http, pytest.raises(download.TooLarge, match="larger than"):
        download._get(http, "https://example.test/all.json.gz", most=10)


def test_a_snapshot_that_unpacks_over_budget_is_refused() -> None:
    packed = gzip.compress(json.dumps({"brands": ["x" * 1000]}).encode())
    assert json.loads(download._gunzip(packed)) == {"brands": ["x" * 1000]}
    with pytest.raises(download.TooLarge, match="unpacks to more than"):
        download._gunzip(packed, most=100)


def test_filamentcolors_paging_stops_past_its_page_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(download, "MOST_PAGES", 3)

    def page(request: httpx.Request) -> httpx.Response:
        at = int(request.url.params.get("page", "1"))
        next = f"https://filamentcolors.xyz/api/swatch/?page={at + 1}"
        return httpx.Response(200, json={"results": [{"id": at}], "next": next})

    with pytest.raises(download.TooLarge, match="more than 3 pages"):
        download.filamentcolors(client(httpx.MockTransport(page)))


def test_filamentcolors_reads_every_page_within_budget() -> None:
    def page(request: httpx.Request) -> httpx.Response:
        at = int(request.url.params.get("page", "1"))
        next = f"https://filamentcolors.xyz/api/swatch/?page={at + 1}" if at < 3 else None
        return httpx.Response(200, json={"results": [{"id": at}], "next": next})

    swatches = download.filamentcolors(client(httpx.MockTransport(page)))
    assert swatches == {"swatches": [{"id": 1}, {"id": 2}, {"id": 3}]}


def test_a_transient_failure_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("catalog.feeds.download.time.sleep", lambda _: None)
    answers: Iterator[httpx.Response | Exception] = iter(
        [
            httpx.ReadTimeout("slow"),
            httpx.Response(504),
            httpx.Response(200, json={"results": [{"id": 1}], "next": None}),
        ]
    )

    def page(request: httpx.Request) -> httpx.Response:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert download.filamentcolors(client(httpx.MockTransport(page))) == {"swatches": [{"id": 1}]}


def test_a_failure_that_lasts_is_raised_after_the_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr("catalog.feeds.download.time.sleep", waits.append)
    tries = 0

    def page(request: httpx.Request) -> httpx.Response:
        nonlocal tries
        tries += 1
        raise httpx.ReadTimeout("slow")

    with pytest.raises(httpx.ReadTimeout):
        download.filamentcolors(client(httpx.MockTransport(page)))
    assert tries == len(download.RETRY_WAITS) + 1
    assert waits == list(download.RETRY_WAITS)


def test_a_refusal_is_not_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("catalog.feeds.download.time.sleep", lambda _: pytest.fail("a 404 was tried again"))
    with pytest.raises(httpx.HTTPStatusError):
        download.ofdb(client(httpx.MockTransport(lambda request: httpx.Response(404))))
