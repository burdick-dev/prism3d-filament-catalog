import hashlib
import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from pdfminer.pdffont import PDFFont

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


def test_a_cached_copy_is_read_only_from_the_cache_and_a_missing_or_unreadable_one_is_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data = b"%PDF-1.7"
    digest = hashlib.sha256(data).hexdigest()
    serve(monkeypatch, tmp_path, lambda _: pytest.fail("the cache asks no one"))
    assert pdf.cached_copy(digest) is None
    (tmp_path / f"{digest}.pdf").write_bytes(data)
    assert pdf.cached_copy(digest) == data
    (tmp_path / f"{digest}.pdf").write_bytes(b"%PDF-1.7 changed")
    assert pdf.cached_copy(digest) is None
    (tmp_path / f"{digest}.pdf").unlink()
    (tmp_path / f"{digest}.pdf").mkdir()
    assert pdf.cached_copy(digest) is None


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


class TestARedirect:
    def chain(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, hops: dict[str, str]) -> list[str]:
        """Serves a redirect from each of ``hops`` to where it leads, and a PDF anywhere else."""
        asked: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            asked.append(str(request.url))
            if str(request.url) in hops:
                return httpx.Response(302, headers={"location": hops[str(request.url)]})
            return httpx.Response(200, content=b"%PDF-1.7")

        serve(monkeypatch, tmp_path, handler)
        return asked

    def test_is_followed_on_the_same_site_and_to_another(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        asked = self.chain(
            monkeypatch,
            tmp_path,
            {"https://www.maker.test/a.pdf": "https://cdn.maker.test/files/a.pdf"},
        )
        assert pdf.fetch_sheet("https://www.maker.test/a.pdf") == b"%PDF-1.7"
        assert asked == ["https://www.maker.test/a.pdf", "https://cdn.maker.test/files/a.pdf"]
        # A maker's file moved to a file host's, as Nobufil's to Wix's.
        moved = "https://0c750ed7.filesusr.test/ugd/a.pdf"
        asked = self.chain(monkeypatch, tmp_path, {"https://www.maker.test/_files/ugd/a.pdf": moved})
        assert pdf.fetch_sheet("https://www.maker.test/_files/ugd/a.pdf") == b"%PDF-1.7"
        assert asked == ["https://www.maker.test/_files/ugd/a.pdf", moved]

    def test_to_a_relative_address_is_on_the_same_site(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self.chain(monkeypatch, tmp_path, {"https://maker.test/old.pdf": "/new.pdf"})
        assert pdf.fetch_sheet("https://maker.test/old.pdf") == b"%PDF-1.7"

    @pytest.mark.parametrize(
        ("to", "why"),
        [
            ("http://maker.test/a.pdf", "not HTTPS"),
            ("https://localhost/a.pdf", "a private address"),
            ("https://printer.local/a.pdf", "a private address"),
            ("https://127.0.0.1/a.pdf", "a private address"),
            ("https://10.0.0.7/a.pdf", "a private address"),
            ("https://169.254.169.254/latest", "a private address"),
            ("https://[::1]/a.pdf", "a private address"),
            ("https://[64:ff9b::a9fe:a9fe]/latest", "a private address"),
            ("https://[::ffff:10.0.0.7]/a.pdf", "a private address"),
            ("https://[broken/a.pdf", "not an address"),
            ("https://:443/a.pdf", "no host"),
        ],
    )
    def test_to_plain_http_or_a_private_address_is_not_followed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, to: str, why: str
    ) -> None:
        asked = self.chain(monkeypatch, tmp_path, {"https://maker.test/a.pdf": to})
        assert pdf.fetch_sheet("https://maker.test/a.pdf") == f"HTTP 302, a redirect to <{to}>, {why}; not followed"
        # Where it leads is never asked.
        assert asked == ["https://maker.test/a.pdf"]
        assert list(tmp_path.iterdir()) == []

    def test_is_judged_at_every_hop(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self.chain(
            monkeypatch,
            tmp_path,
            {
                "https://maker.test/a.pdf": "https://files.test/a.pdf",
                "https://files.test/a.pdf": "http://files.test/a.pdf",
            },
        )
        assert pdf.fetch_sheet("https://maker.test/a.pdf") == (
            "HTTP 302, a redirect to <http://files.test/a.pdf>, not HTTPS; not followed"
        )

    def test_that_never_ends_is_not_followed(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        asked = self.chain(monkeypatch, tmp_path, {"https://maker.test/a.pdf": "https://maker.test/a.pdf"})
        assert pdf.fetch_sheet("https://maker.test/a.pdf") == f"more than {pdf.MOST_REDIRECTS} redirects; not followed"
        assert len(asked) == pdf.MOST_REDIRECTS + 1


def test_a_site_is_the_domain_a_host_is_registered_under() -> None:
    assert pdf.site("eu.elegoo.com") == "elegoo.com"
    assert pdf.site("WWW.Elegoo.com.") == "elegoo.com"
    assert pdf.site("www.example.co.uk") == "example.co.uk"
    assert pdf.site("shop.example.com.cn") == "example.com.cn"
    assert pdf.site("localhost") == "localhost"


def test_a_sheet_larger_than_the_budget_is_not_fetched(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(pdf, "MOST_DOWNLOADED", 8)
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, content=b"%PDF-1.7 and more"))
    assert pdf.fetch_sheet("https://example.test/a.pdf") == "larger than 0 MiB; not fetched"
    assert list(tmp_path.iterdir()) == []
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, content=b"%PDF-1.7"))
    assert pdf.fetch_sheet("https://example.test/a.pdf") == b"%PDF-1.7"


class TestASiteThatSaysNotNow:
    def answers(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, replies: list[httpx.Response]) -> list[str]:
        """Answers each request with the next of ``replies``, then with a PDF."""
        asked: list[str] = []
        left = iter(replies)

        def handler(request: httpx.Request) -> httpx.Response:
            asked.append(str(request.url))
            return next(left, httpx.Response(200, content=b"%PDF-1.7"))

        serve(monkeypatch, tmp_path, handler)
        return asked

    def test_is_asked_again_after_the_wait_it_names(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unhurried_fetches: list[float]
    ) -> None:
        asked = self.answers(monkeypatch, tmp_path, [httpx.Response(429, headers={"retry-after": "7"})])
        assert pdf.fetch_sheet("https://shop.test/p") == b"%PDF-1.7"
        assert asked == ["https://shop.test/p", "https://shop.test/p"]
        assert unhurried_fetches == [7.0]

    def test_waits_its_own_time_when_the_site_names_none_and_at_most_a_minute(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unhurried_fetches: list[float]
    ) -> None:
        self.answers(monkeypatch, tmp_path, [httpx.Response(503), httpx.Response(429, headers={"retry-after": "3600"})])
        assert pdf.fetch_sheet("https://shop.test/p") == b"%PDF-1.7"
        assert unhurried_fetches == [pdf.RETRIES[0], pdf.MOST_WAIT]

    def test_still_busy_is_a_failure_and_its_site_is_not_asked_again_this_run(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unhurried_fetches: list[float]
    ) -> None:
        asked = self.answers(monkeypatch, tmp_path, [httpx.Response(429)] * 3)
        assert pdf.fetch_sheet("https://eu.shop.test/a") == (
            "HTTP 429 after 3 tries; its site is not asked again this run"
        )
        assert len(asked) == 3
        # Not a redirect: nothing was followed or refused, and nothing kept.
        assert list(tmp_path.iterdir()) == []
        assert pdf.fetch_sheet("https://www.shop.test/b") == "shop.test was busy earlier in this run; not asked again"
        assert len(asked) == 3
        # Another site is asked.
        assert pdf.fetch_sheet("https://other.test/c") == b"%PDF-1.7"

    def test_still_busy_names_what_the_last_answer_asked_for_and_who_gave_it(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unhurried_fetches: list[float]
    ) -> None:
        last = httpx.Response(429, headers={"retry-after": "30", "cf-ray": "a69d-ORD", "server": "cloudflare"})
        self.answers(monkeypatch, tmp_path, [httpx.Response(429)] * 2 + [last])
        assert pdf.fetch_sheet("https://eu.shop.test/a") == (
            "HTTP 429 after 3 tries (retry-after 30, cf-ray a69d-ORD); its site is not asked again this run"
        )


@pytest.mark.parametrize(
    ("value", "kept"),
    [
        ("30", "retry-after 30"),
        ("Wed, 21 Oct 2015 07:28:00 GMT", "retry-after Wed, 21 Oct 2015 07:28:00 GMT"),
        ("30\n::error::forged", "retry-after (unreadable)"),
        ("::warning::forged", "retry-after (unreadable)"),
        ("x" * 65, "retry-after (unreadable)"),
    ],
)
def test_a_busy_header_is_kept_only_when_plain(value: str, kept: str) -> None:
    assert pdf._header("retry-after", value) == kept


@pytest.mark.parametrize(
    ("header", "wait"),
    [
        (None, 10.0),
        ("12", 12.0),
        ("-5", 0.0),
        ("soon", 10.0),
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0),
        ("Fri, 01 Jan 2100 00:00:00 GMT", pdf.MOST_WAIT),
        ("Fri, 01 Jan 2100 00:00:00 -0000", pdf.MOST_WAIT),
    ],
)
def test_a_retry_after_is_seconds_or_a_time_at_most_a_minute(header: str | None, wait: float) -> None:
    assert pdf._wait(header, 10.0) == wait


def test_requests_to_one_site_are_paced_and_to_another_are_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unhurried_fetches: list[float]
) -> None:
    now = [100.0]

    def sleep(seconds: float) -> None:
        unhurried_fetches.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(pdf, "clock", lambda: now[0])
    monkeypatch.setattr(pdf, "sleep", sleep)
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, content=b"%PDF-1.7"))
    pdf.fetch_sheet("https://eu.shop.test/a")
    now[0] += 1.0
    # One second later, the same site waits out the rest of its pause; another site does not wait.
    pdf.fetch_sheet("https://shop.test/b")
    pdf.fetch_sheet("https://other.test/c")
    assert unhurried_fetches == [pdf.SITE_PAUSE - 1.0]
    now[0] += pdf.SITE_PAUSE
    pdf.fetch_sheet("https://shop.test/d")
    assert unhurried_fetches == [pdf.SITE_PAUSE - 1.0]


def test_a_slow_site_is_asked_as_far_apart_as_it_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unhurried_fetches: list[float]
) -> None:
    now = [100.0]
    monkeypatch.setattr(pdf, "clock", lambda: now[0])
    monkeypatch.setattr(pdf, "sleep", unhurried_fetches.append)
    monkeypatch.setitem(pdf.SLOW_SITES, "shop.test", 75.0)
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, content=b"%PDF-1.7"))
    pdf.fetch_sheet("https://eu.shop.test/a", slow=True)
    now[0] += 10.0
    pdf.fetch_sheet("https://shop.test/b", slow=True)
    pdf.fetch_sheet("https://other.test/c", slow=True)
    assert unhurried_fetches == [65.0]
    # Not asked slowly, as catalog-verify asks, it takes the usual pause.
    now[0] += 200.0
    pdf.fetch_sheet("https://shop.test/d")
    now[0] += 1.0
    pdf.fetch_sheet("https://shop.test/e")
    assert unhurried_fetches == [65.0, pdf.SITE_PAUSE - 1.0]


def test_requests_made_at_once_to_one_site_each_take_a_turn_of_their_own(
    monkeypatch: pytest.MonkeyPatch, unhurried_fetches: list[float]
) -> None:
    # Two sites checked at once can lead to the same one: the clock has not moved between their asks.
    monkeypatch.setattr(pdf, "clock", lambda: 100.0)
    monkeypatch.setattr(pdf, "sleep", unhurried_fetches.append)
    for path in "abc":
        pdf._pace(f"https://shop.test/{path}")
    assert unhurried_fetches == [pdf.SITE_PAUSE, 2 * pdf.SITE_PAUSE]


def test_each_host_on_a_shared_domain_takes_turns_of_its_own(
    monkeypatch: pytest.MonkeyPatch, unhurried_fetches: list[float]
) -> None:
    monkeypatch.setattr(pdf, "clock", lambda: 100.0)
    monkeypatch.setattr(pdf, "sleep", unhurried_fetches.append)
    pdf._pace("https://0c750ed7.filesusr.com/ugd/a.pdf")
    pdf._pace("https://9f2e.filesusr.com/ugd/b.pdf")
    pdf._pace("https://0c750ed7.filesusr.com/ugd/c.pdf")
    assert unhurried_fetches == [pdf.SITE_PAUSE]
    # A name ending in the root's dot is the same host.
    assert pdf._scope("https://0c750ed7.filesusr.com./ugd/d.pdf") == "0c750ed7.filesusr.com"


def test_an_address_without_a_readable_host_is_its_own_site() -> None:
    assert pdf.site_of("https://[broken/a.pdf") == "https://[broken/a.pdf"
    assert pdf.site_of("file:///a.pdf") == "file:///a.pdf"


class Chunks(httpx.SyncByteStream):
    """A body sent in pieces, with no length said beforehand."""

    def __init__(self, *chunks: bytes) -> None:
        self.chunks = chunks

    def __iter__(self) -> Iterator[bytes]:
        yield from self.chunks


class TestALargeSheet:
    def test_is_refused_before_it_is_read_when_its_length_says_so(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        read: list[bytes] = []

        class Watched(Chunks):
            def __iter__(self) -> Iterator[bytes]:
                for chunk in self.chunks:
                    read.append(chunk)
                    yield chunk

        monkeypatch.setattr(pdf, "MOST_DOWNLOADED", 8)
        serve(
            monkeypatch,
            tmp_path,
            lambda _: httpx.Response(200, headers={"content-length": "9"}, stream=Watched(b"%PDF-1.7!")),
        )
        assert pdf.fetch_sheet("https://example.test/a.pdf") == "larger than 0 MiB; not fetched"
        assert read == []

    def test_is_refused_at_the_chunk_past_the_budget_when_its_length_is_not_said(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(pdf, "MOST_DOWNLOADED", 8)
        serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, stream=Chunks(b"%PDF", b"-1.7", b"!")))
        assert pdf.fetch_sheet("https://example.test/a.pdf") == "larger than 0 MiB; not fetched"
        serve(monkeypatch, tmp_path, lambda _: httpx.Response(200, stream=Chunks(b"%PDF", b"-1.7")))
        assert pdf.fetch_sheet("https://example.test/a.pdf") == b"%PDF-1.7"

    def test_whose_length_cannot_be_read_is_measured_as_it_comes(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        serve(
            monkeypatch,
            tmp_path,
            lambda _: httpx.Response(200, headers={"content-length": "many"}, stream=Chunks(b"%PDF-1.7")),
        )
        assert pdf.fetch_sheet("https://example.test/a.pdf") == b"%PDF-1.7"


def test_a_status_that_is_not_a_redirect_is_not_followed_whatever_its_location(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(304, headers={"location": "/other.pdf"})

    serve(monkeypatch, tmp_path, handler)
    assert pdf.fetch_sheet("https://example.test/a.pdf") == "HTTP 304"
    assert asked == ["/a.pdf"]


def test_a_redirect_not_followed_names_where_it_leads_in_full(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    serve(monkeypatch, tmp_path, lambda _: httpx.Response(302, headers={"location": "/moved"}))
    assert pdf.fetch_sheet("https://example.test/page", redirects=False) == (
        "HTTP 302, a redirect to <https://example.test/moved> not followed"
    )


def test_a_redirect_may_lead_to_any_public_host() -> None:
    assert pdf.followable("https://0c750ed7-d5ea.filesusr.com/ugd/a.pdf") is None
    assert pdf.followable("https://other.s3.us-west-2.amazonaws.com/sheet.pdf") is None
    assert pdf.followable("https://8.8.8.8/a.pdf") is None
    assert pdf.followable("https://files.internal/a.pdf") == "a private address"


def test_a_sheet_given_over_plain_http_is_asked_for_over_https(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(404)

    serve(monkeypatch, tmp_path, answer)
    assert pdf.fetch_sheet("http://maker.test/downloads/a.pdf") == "HTTP 404"
    assert pdf.fetch_sheet("HTTP://maker.test/b.pdf") == "HTTP 404"
    assert asked == ["https://maker.test/downloads/a.pdf", "https://maker.test/b.pdf"]


@pytest.mark.parametrize(
    ("given", "asked"),
    [
        ("http://maker.test:80/a.pdf", "https://maker.test/a.pdf"),
        ("http://maker.test:080/a.pdf", "https://maker.test/a.pdf"),
        ("http://user@maker.test:80/a.pdf", "https://user@maker.test/a.pdf"),
        ("http://maker.test/a.pdf", "https://maker.test/a.pdf"),
        ("http://maker.test:99999/a.pdf", "http://maker.test:99999/a.pdf"),
        ("http://maker.test:8080/a.pdf", "https://maker.test:8080/a.pdf"),
        ("http://[2001:db8::1]:80/a.pdf", "https://[2001:db8::1]/a.pdf"),
        ("https://maker.test:80/a.pdf", "https://maker.test:80/a.pdf"),
    ],
)
def test_over_https_drops_only_http_s_own_port(given: str, asked: str) -> None:
    assert pdf._over_https(given) == asked


@pytest.mark.parametrize(
    ("given", "asked"),
    [
        ("https://drive.google.com/file/d/1W7l-Mh_K/view", "https://drive.google.com/uc?export=download&id=1W7l-Mh_K"),
        ("http://drive.google.com/file/d/abc/view?usp=sharing", "https://drive.google.com/uc?export=download&id=abc"),
        ("https://drive.google.com/file/d/abc", "https://drive.google.com/uc?export=download&id=abc"),
        ("https://drive.google.com/drive/folders/abc", "https://drive.google.com/drive/folders/abc"),
        ("https://maker.test/file/d/abc/view", "https://maker.test/file/d/abc/view"),
    ],
)
def test_a_google_drive_file_is_asked_for_at_its_download_address(given: str, asked: str) -> None:
    assert pdf._asked_at(given) == asked


def test_a_font_without_a_bounding_box_is_not_warned_of_and_anything_else_is(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert PDFFont._parse_bbox({}) == (0.0, 0.0, 0.0, 0.0)
    assert not caplog.records
    logging.getLogger("pdfminer.pdffont").warning("Something else is wrong")
    assert [record.getMessage() for record in caplog.records] == ["Something else is wrong"]
