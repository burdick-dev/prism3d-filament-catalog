"""Each values.toml entry quotes its page, and catalog-quotes checks the pages still say it."""

import sys
from pathlib import Path
from typing import Any

import pytest

from catalog import quotes
from catalog.merge.filament_types.values import table
from catalog.quotes import (
    Entry,
    Finding,
    check,
    comparable,
    entries,
    missing_parts,
    numbers_of,
    page_text,
    report,
    stated,
    status,
    unquoted,
)

PAGE = b"<html><body><p>Bed Temperature: 45-60 \xc2\xb0C</p><p>PLA 45 \xc2\xbaC 6 hours</p></body></html>"
LISTED: dict[str, dict[str, dict[str, Any]]] = {
    "pla": {
        "bed": {"low": 45, "high": 60, "quote": "Bed Temperature: 45 - 60°C", "source": "https://a.example/pla"},
        "drying_temp": {"value": 50, "quote": "PLA 50 °C", "source": "https://a.example/pla"},
    },
    "abs": {"chamber": {"none": True, "quote": "Enclosure recommended", "source": "https://b.example/abs"}},
}


def test_every_table_entry_quotes_each_number_it_gives() -> None:
    listed = entries(table())
    assert all(entry.entry.get("quote") for entry in listed)
    assert [(entry.name(), unquoted(entry.entry)) for entry in listed if unquoted(entry.entry)] == []


def test_entries_are_named_for_their_type_and_property() -> None:
    assert [entry.name() for entry in entries(LISTED)] == ["pla.bed", "pla.drying_temp", "abs.chamber"]


def test_an_entrys_numbers_are_its_defaults_and_usual_range() -> None:
    assert numbers_of({"low": 1, "high": 2.5, "usual": [0, 3]}) == [1, 2.5, 0, 3]
    assert numbers_of({"value": 50}) == [50]
    assert numbers_of({"value": "recommended", "none": True}) == []


def test_a_quote_states_numbers_however_the_page_writes_them() -> None:
    assert stated("dry for at least four hours") == [4]
    assert stated("about − 60 °C") == [-60]
    assert stated("4 - 8 hrs") == [4, 8]
    assert stated("215±10 °C") == [215, 10, 205, 225]
    assert {1.21, 1.43} <= set(stated("Density 1210–1430 kg/m 3"))
    assert 1.21 not in stated("1210 g")


def test_unquoted_lists_the_numbers_a_quote_does_not_state() -> None:
    assert unquoted({"low": 45, "high": 60, "quote": "45-60 °C"}) == []
    assert unquoted({"low": 45, "high": 65, "quote": "45-60 °C"}) == [65]
    assert unquoted({"value": 45}) == [45]


def test_quotes_are_compared_without_spacing_case_or_degree_spelling() -> None:
    assert comparable("Bed  Temperature: 45 - 60 ºC") == comparable("bed temperature:45-60℃")
    assert missing_parts("PLA 45 °C | bed temperature: 45-60 °C", "Bed Temperature: 45-60 ºC; PLA 45ºC") == []
    assert missing_parts("PLA 50 °C | Bed", "Bed PLA 45 °C") == ["PLA 50 °C"]


def test_a_page_is_read_as_html_or_as_a_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    assert page_text(PAGE) == "Bed Temperature: 45-60 °C PLA 45 ºC 6 hours"
    monkeypatch.setattr(quotes, "text_of", lambda data: "pdf text")
    assert page_text(b"%PDF-1.7") == "pdf text"


def test_check_fetches_each_page_once_and_names_what_is_missing() -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes | str:
        asked.append(url)
        return PAGE if "a.example" in url else "HTTP 429"

    found = check(LISTED, fetch)
    assert asked == ["https://a.example/pla", "https://b.example/abs"]
    assert [(f.entry.name(), f.fetched) for f in found] == [("pla.drying_temp", True), ("abs.chamber", False)]
    assert found[0].reason == 'not on https://a.example/pla: "PLA 50 °C"'
    assert found[1].reason == "https://b.example/abs could not be fetched: HTTP 429"


def _finding(fetched: bool) -> Finding:
    return Finding(Entry("pla", "bed", {}), "why", fetched)


def test_status_fails_a_missing_quote_and_does_not_pass_an_unfetched_page() -> None:
    assert status([]) == 0
    assert status([_finding(False)]) == 2
    assert status([_finding(False), _finding(True)]) == 1


def test_the_report_lists_missing_quotes_then_unfetched_pages() -> None:
    assert report([]) == "Every quote in values.toml is on its page.\n"
    text = report([_finding(False), _finding(True)])
    assert text.index("### Not on the page") < text.index("### Page not fetched")
    assert "- `pla.bed`: why" in text


def test_a_broken_transfer_is_a_page_not_had(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(url: str) -> bytes:
        raise OSError("reset")

    monkeypatch.setattr(quotes, "fetch_sheet", broken)
    assert quotes._fetch("https://a.example") == "OSError: reset"
    monkeypatch.setattr(quotes, "fetch_sheet", lambda url: PAGE)
    assert quotes._fetch("https://a.example") == PAGE


def test_main_writes_the_report_and_exits_with_the_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(quotes, "table", lambda: LISTED)
    monkeypatch.setattr(quotes, "_fetch", lambda url: PAGE)
    monkeypatch.setattr(sys, "argv", ["catalog-quotes", "--report", str(tmp_path / "report.md")])
    with pytest.raises(SystemExit) as exited:
        quotes.main()
    assert exited.value.code == 1
    assert "pla.drying_temp" in (tmp_path / "report.md").read_text()
    assert "abs.chamber" in capsys.readouterr().out
