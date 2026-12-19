import httpx
import pytest

from catalog.datasheets import pdf
from catalog.datasheets.pdf import MOST_REDIRECTS, RETRIES, _answer, _Ask, _busy_answer, _exchange, _redirect_answer
from catalog.web import MIB, client

URL = "https://www.example.com/a.pdf"


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(pdf, "sleep", slept.append)
    monkeypatch.setattr(pdf, "_busy", set())
    return slept


def redirect(to: str, status: int = 301) -> httpx.Response:
    return httpx.Response(status, headers={"location": to})


def test_a_successful_answer_is_the_sheets_bytes() -> None:
    assert _answer(httpx.Response(200, content=b"%PDF"), _Ask(URL, URL), True) == b"%PDF"


def test_another_answer_says_why_the_sheet_is_not_to_be_had() -> None:
    assert _answer(httpx.Response(404), _Ask(URL, URL), True) == "HTTP 404"


def test_a_busy_answer_waits_the_time_it_names_and_asks_again_one_try_on(waits: list[float]) -> None:
    again = _answer(httpx.Response(429, headers={"retry-after": "7"}), _Ask(URL, URL), True)
    assert again == _Ask(URL, URL, tries=1)
    assert waits == [7.0]


def test_a_busy_answer_with_no_wait_named_waits_by_the_try(waits: list[float]) -> None:
    _answer(httpx.Response(503), _Ask(URL, URL, tries=1), True)
    assert waits == [RETRIES[1]]


def test_a_site_still_busy_after_every_retry_is_given_up_and_not_asked_again(waits: list[float]) -> None:
    answer = _answer(httpx.Response(503), _Ask(URL, URL, tries=len(RETRIES)), True)
    assert answer == f"HTTP 503 after {len(RETRIES) + 1} tries; its site is not asked again this run"
    assert waits == []
    assert pdf._busy == {"example.com"}


def test_a_redirect_on_the_same_site_is_followed_and_counted() -> None:
    again = _answer(redirect("https://eu.example.com/b.pdf"), _Ask(URL, URL), True)
    assert again == _Ask(URL, "https://eu.example.com/b.pdf", hops=1)


def test_a_relative_redirect_is_joined_to_where_it_came_from() -> None:
    again = _answer(redirect("/b.pdf"), _Ask(URL, "https://eu.example.com/x/a.pdf"), True)
    assert isinstance(again, _Ask)
    assert again.at == "https://eu.example.com/b.pdf"


def test_a_redirect_is_not_followed_to_a_private_address_or_when_none_may_be() -> None:
    elsewhere = _answer(redirect("https://10.1.2.3/b.pdf"), _Ask(URL, URL), True)
    assert elsewhere == "HTTP 301, a redirect to <https://10.1.2.3/b.pdf>, a private address; not followed"
    refused = _answer(redirect("https://www.example.com/b.pdf", 302), _Ask(URL, URL), False)
    assert refused == "HTTP 302, a redirect to <https://www.example.com/b.pdf> not followed"


def test_the_redirect_after_the_last_one_allowed_is_not_followed() -> None:
    last = _answer(redirect("https://www.example.com/b.pdf"), _Ask(URL, URL, hops=MOST_REDIRECTS - 1), True)
    assert isinstance(last, _Ask)
    too_many = _answer(redirect("https://www.example.com/b.pdf"), _Ask(URL, URL, hops=MOST_REDIRECTS), True)
    assert too_many == f"more than {MOST_REDIRECTS} redirects; not followed"


def test_a_body_larger_than_the_budget_is_not_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf, "MOST_DOWNLOADED", 2 * MIB)
    big = httpx.Response(200, headers={"content-length": str(2 * MIB + 1)}, content=b"x")
    assert _answer(big, _Ask(URL, URL), True) == "larger than 2 MiB; not fetched"


def test_a_site_still_busy_is_not_asked_and_an_error_is_the_answer_where_the_site_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    monkeypatch.setattr(pdf, "_pace", lambda *_: None)
    with client(httpx.MockTransport(refuse)) as http:
        assert _exchange(http, _Ask(URL, URL), True) == "no route"
        pdf._busy.add("example.com")
        assert _exchange(http, _Ask(URL, URL), True) == "example.com was busy earlier in this run; not asked again"


def test_a_site_found_busy_while_waiting_its_turn_is_not_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    # Another worker's request is given up on while this one waits its turn.
    monkeypatch.setattr(pdf, "_pace", lambda *_: pdf._busy.add("example.com"))
    with client(httpx.MockTransport(lambda _: pytest.fail("a busy site was asked"))) as http:
        assert _exchange(http, _Ask(URL, URL), True) == "example.com was busy earlier in this run; not asked again"


def test_an_exchange_answers_with_what_the_response_comes_to_and_closes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf, "_pace", lambda *_: None)
    with client(httpx.MockTransport(lambda _: httpx.Response(200, content=b"%PDF"))) as http:
        assert _exchange(http, _Ask(URL, URL), True) == b"%PDF"
    with client(httpx.MockTransport(lambda _: redirect("https://eu.example.com/b.pdf"))) as http:
        assert _exchange(http, _Ask(URL, URL), True) == _Ask(URL, "https://eu.example.com/b.pdf", hops=1)


def test_the_busy_and_redirect_handlers_answer_as_the_dispatcher_does() -> None:
    assert _busy_answer(httpx.Response(503), _Ask(URL, URL, tries=len(RETRIES))) == (
        f"HTTP 503 after {len(RETRIES) + 1} tries; its site is not asked again this run"
    )
    assert _redirect_answer(redirect("http://evil.test/x"), _Ask(URL, URL), True) == (
        "HTTP 301, a redirect to <http://evil.test/x>, not HTTPS; not followed"
    )


FILE_HOST = "https://0c750ed7.filesusr.com/ugd/a.pdf"


def test_off_the_site_first_given_a_file_is_taken_but_a_web_page_is_not() -> None:
    page = httpx.Response(200, content=b"<!DOCTYPE html><html><body>Specifications</body></html>")
    assert _answer(httpx.Response(200, content=b"%PDF"), _Ask(URL, FILE_HOST), True) == b"%PDF"
    assert _answer(page, _Ask(URL, FILE_HOST), True) == "a web page on another site, 0c750ed7.filesusr.com; not read"
    # On the maker's own site a page is its store page, read as it was before.
    page = httpx.Response(200, content=b"<!DOCTYPE html><html><body>Specifications</body></html>")
    assert isinstance(_answer(page, _Ask(URL, "https://eu.example.com/p"), True), bytes)
    # On a shared domain, another tenant is another site: its page is not read, its file is.
    tenant = _Ask("https://maker.github.io/a.pdf", "https://other.github.io/p")
    page = httpx.Response(200, content=b"<!DOCTYPE html><html><body>Specifications</body></html>")
    assert _answer(page, tenant, True) == "a web page on another site, other.github.io; not read"
    assert _answer(httpx.Response(200, content=b"%PDF"), tenant, True) == b"%PDF"


def test_off_the_site_first_given_a_busy_host_stops_only_itself() -> None:
    other = _Ask("https://www.another.test/b.pdf", "https://9f2e.filesusr.com/ugd/b.pdf")
    _answer(httpx.Response(503), _Ask(URL, FILE_HOST, tries=len(RETRIES)), True)
    assert pdf._busy == {"host 0c750ed7.filesusr.com"}
    assert pdf._busy_site(_Ask(URL, FILE_HOST)) == "0c750ed7.filesusr.com was busy earlier in this run; not asked again"
    assert pdf._busy_site(other) is None
    # On its own site a busy answer still stops the whole site.
    _answer(httpx.Response(503), _Ask(URL, URL, tries=len(RETRIES)), True)
    assert pdf._busy_site(_Ask(URL, "https://eu.example.com/c.pdf")) is not None


def test_a_busy_host_off_the_site_first_given_does_not_stop_its_site_asked_directly() -> None:
    _answer(httpx.Response(503), _Ask(URL, "https://maker.test/a.pdf", tries=len(RETRIES)), True)
    assert pdf._busy_site(_Ask("https://www.maker.test/b.pdf", "https://www.maker.test/b.pdf")) is None


def test_a_host_busy_after_a_redirect_is_not_asked_directly() -> None:
    _answer(httpx.Response(503), _Ask(URL, FILE_HOST, tries=len(RETRIES)), True)
    assert (
        pdf._busy_site(_Ask(FILE_HOST, FILE_HOST))
        == "0c750ed7.filesusr.com was busy earlier in this run; not asked again"
    )


def test_a_site_busy_when_asked_directly_is_not_reached_by_a_redirect_either() -> None:
    _answer(httpx.Response(503), _Ask(URL, URL, tries=len(RETRIES)), True)
    redirected = _Ask("https://another.test/a.pdf", "https://files.example.com/a.pdf")
    assert pdf._busy_site(redirected) == "example.com was busy earlier in this run; not asked again"
