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


def test_ofdb_download_returns_the_snapshot_inside_the_gzip() -> None:
    snapshot = {"filaments": [{"id": "acme-pla", "density": 1.24}]}
    data = gzip.compress(json.dumps(snapshot).encode())

    def page(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == httpx.URL(download.OFDB_URL)
        return httpx.Response(200, content=data)

    assert download.ofdb(client(httpx.MockTransport(page))) == snapshot


def test_the_openprinttag_download_reads_only_the_feed_folders_in_name_order() -> None:
    data = tarball(
        {
            "data/brands/acme.yaml": b"slug: acme\n",
            "data/materials/acme/pla.yaml": b"slug: acme-pla\n",
            "data/materials/acme/abs.yaml": b"slug: acme-abs\n",
            "data/material-packages/acme/pla.yaml": b"material: {slug: acme-pla}\n",
            "data/materials/acme/notes.txt": b"not a material\n",
            "examples/materials/pla.yaml": b"slug: example-pla\n",
        }
    )

    def page(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == httpx.URL(download.OPENPRINTTAG_URL)
        return httpx.Response(200, content=data)

    assert download.openprinttag(client(httpx.MockTransport(page))) == {
        "brands": [{"slug": "acme"}],
        "materials": [{"slug": "acme-abs"}, {"slug": "acme-pla"}],
        "packages": [{"material": {"slug": "acme-pla"}}],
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


def test_a_transient_failure_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("catalog.feeds.download.time.sleep", lambda _: None)
    answers: Iterator[httpx.Response | Exception] = iter(
        [
            httpx.ReadTimeout("slow"),
            httpx.Response(504),
            httpx.Response(200, content=b"answered"),
        ]
    )

    def page(request: httpx.Request) -> httpx.Response:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    with client(httpx.MockTransport(page)) as http:
        assert download._get(http, "https://example.test/all.json.gz") == b"answered"


def test_a_failure_that_lasts_is_raised_after_the_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr("catalog.feeds.download.time.sleep", waits.append)
    tries = 0

    def page(request: httpx.Request) -> httpx.Response:
        nonlocal tries
        tries += 1
        raise httpx.ReadTimeout("slow")

    with client(httpx.MockTransport(page)) as http, pytest.raises(httpx.ReadTimeout):
        download._get(http, "https://example.test/all.json.gz")
    assert tries == len(download.RETRY_WAITS) + 1
    assert waits == list(download.RETRY_WAITS)


def test_a_refusal_is_not_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("catalog.feeds.download.time.sleep", lambda _: pytest.fail("a 404 was tried again"))
    with pytest.raises(httpx.HTTPStatusError):
        download.ofdb(client(httpx.MockTransport(lambda request: httpx.Response(404))))
