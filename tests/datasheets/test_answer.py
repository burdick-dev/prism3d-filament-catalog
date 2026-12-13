import httpx
import pytest

from catalog.datasheets import pdf
from catalog.datasheets.pdf import MOST_REDIRECTS, RETRIES, _answer, _Ask
from catalog.web import MIB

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


def test_a_redirect_is_not_followed_when_it_leaves_the_site_it_started_on_or_when_none_may_be() -> None:
    elsewhere = _answer(redirect("https://evil.test/b.pdf"), _Ask(URL, URL), True)
    assert elsewhere == "HTTP 301, a redirect to <https://evil.test/b.pdf>, another site; not followed"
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
