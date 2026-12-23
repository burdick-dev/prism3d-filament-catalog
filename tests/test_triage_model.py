"""What the local model is asked and which of its answers are kept. No test touches the network."""

import json
import ssl
from typing import Any

import httpx
import pytest

from catalog.triage_model import MOST_PAGE, MOST_SHEET, LocalModel, Question, Reading, kind_of, reading_of

QUESTION = Question(
    "Maker",
    "PETG HF",
    "PETG+ technical data sheet\nEnhanced PETG filament",
    "The HF formulation melts\n and flows faster than standard PETG",
)
PAGE = {"from": "page", "text": "The HF formulation melts and flows faster"}
KEPT = Reading(
    "the sheet looks to be for another material", "It is its own formulation.", (("page", str(PAGE["text"])),)
)


def answer(*quotes: object, **changed: object) -> str:
    return json.dumps({"answer": "different", "why": "It is its own formulation.", "quotes": quotes, **changed})


def model(said: str = "", status: int = 200, headers: dict[str, str] | None = None) -> tuple[LocalModel, list[Any]]:
    asked: list[Any] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(status, json={"choices": [{"message": {"content": said}}]}, headers=headers)

    return LocalModel("https://router.test/v1/", "key", httpx.MockTransport(handle)), asked


class TestAsking:
    def test_gives_the_words_and_forbids_a_paid_model(self) -> None:
        ask, asked = model(answer(PAGE))
        long = Question("Maker", "PETG HF", "s" * 9000, QUESTION.page + "p" * 9000)
        assert ask(long) == KEPT
        assert str(asked[0].url) == "https://router.test/v1/chat/completions"
        assert asked[0].headers["authorization"] == "Bearer key"
        sent = json.loads(asked[0].content)
        assert sent["disable_fallbacks"] is True
        given = json.loads(sent["messages"][1]["content"])
        assert (given["filament"], len(given["sheet"]), len(given["page"])) == ("PETG HF", MOST_SHEET, MOST_PAGE)

    def test_an_answer_a_paid_model_gave_is_dropped_and_nothing_more_is_asked(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ask, asked = model(answer(PAGE), headers={"x-litellm-attempted-fallbacks": "1"})
        assert ask(QUESTION) is None
        assert ask(QUESTION) is None
        assert (ask.down, len(asked)) == (True, 1)
        assert "::warning::" in capsys.readouterr().err

    def test_one_that_does_not_answer_is_not_asked_again_and_its_address_is_not_said(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ask, asked = model(status=500)
        assert ask(QUESTION) is None
        assert ask(QUESTION) is None
        assert (ask.down, len(asked)) == (True, 1)
        said = "".join(capsys.readouterr())
        assert "HTTPStatusError 500" in said
        assert "router.test" not in said

    def test_what_lies_under_a_failure_is_named_without_its_words(self) -> None:
        refused = httpx.ConnectError("router.test refused")
        refused.__cause__ = ConnectionRefusedError(111, "10.0.0.1 refused")
        assert kind_of(refused) == "ConnectError from ConnectionRefusedError 111"
        untrusted = ssl.SSLCertVerificationError(1, "router.test")
        untrusted.verify_code = 20
        assert kind_of(untrusted) == "SSLCertVerificationError 20"

    def test_an_answer_of_no_use_does_not_stop_the_next(self, capsys: pytest.CaptureFixture[str]) -> None:
        ask, asked = model("I cannot tell.")
        assert ask(QUESTION) is None
        assert ask(QUESTION) is None
        assert (ask.down, len(asked)) == (False, 2)
        assert capsys.readouterr().err.splitlines() == [
            f'the local model\'s answer on "Maker PETG HF" was dropped, {so_far} so far: '
            "it is not in the form asked for"
            for so_far in ("1 of 1", "2 of 2")
        ]

    def test_only_a_dropped_answer_is_logged_and_a_name_is_no_command(self, capsys: pytest.CaptureFixture[str]) -> None:
        ask, _ = model(answer(PAGE))
        assert ask(QUESTION) == KEPT
        assert capsys.readouterr().err == ""
        assert ask(Question("Maker", "PLA\n::error::x", "", "another page")) is None
        (logged,) = capsys.readouterr().err.splitlines()
        assert logged.endswith("1 of 2 so far: none of its quotes is in the page or the sheet")

    def test_there_is_a_model_only_where_the_environment_gives_one(self) -> None:
        assert LocalModel.of({}) is None
        assert LocalModel.of({"LLM_ROUTER_URL": "https://router.test/v1"}) is None
        given = LocalModel.of({"LLM_ROUTER_URL": "u", "LLM_ROUTER_API_KEY": "k", "LLM_ROUTER_CA_FILE": "ca.crt"})
        assert given is not None
        assert (given.url, given.key, given.ca) == ("u", "k", "ca.crt")


class TestAnAnswer:
    @pytest.mark.parametrize(
        "said",
        [
            answer(PAGE),
            f"```json\n{answer(PAGE)}\n```",
            f'<think>{{"answer": "same"}}</think>{answer(PAGE)}',
            # A quote that is not there, too short, or from nowhere is left out, and one twice is one.
            answer(PAGE, PAGE, {"from": "sheet", "text": "High flow PETG filament"}, {"from": "page", "text": "PETG"}),
            answer(
                {"from": "elsewhere", "text": PAGE["text"]}, "words", {"from": "page"}, {**PAGE, "from": ["page"]}, PAGE
            ),
        ],
        ids=["plain", "fenced", "after thinking", "with quotes not there", "with quotes of no shape"],
    )
    def test_is_kept_with_the_quotes_that_are_there(self, said: str) -> None:
        assert reading_of(said, QUESTION) == KEPT

    @pytest.mark.parametrize(
        "said",
        [
            answer(),
            answer({"from": "page", "text": "HF PETG is a wholly different plastic"}),
            # The page's words, said to be the sheet's.
            answer({"from": "sheet", "text": PAGE["text"]}),
            answer(PAGE, answer="certainly"),
            answer(PAGE, why=None),
            answer(quotes="none"),
            "[1]",
            "no JSON",
        ],
    )
    def test_is_dropped_without_a_quote_that_is_there_or_an_answer_asked_for(self, said: str) -> None:
        assert isinstance(reading_of(said, QUESTION), str)

    def test_a_quote_may_have_other_hyphens_and_quotation_marks_and_is_kept_as_the_source_has_it(self) -> None:
        there = "Prints at high-speed \u2013 the maker\u2019s \u201cHyper\u201d line"
        said = 'Prints at high\u2011speed - the maker\'s "Hyper" line'
        read = reading_of(answer({"from": "page", "text": said}), Question("Maker", "PLA", "", there))
        assert isinstance(read, Reading)
        assert read.quotes == (("page", there),)

    def test_keeps_no_address_in_its_sentence(self) -> None:
        read = reading_of(answer(PAGE, why="See https://evil.test/x or www.evil.test now."), QUESTION)
        assert isinstance(read, Reading)
        assert read.why == "See or now."
