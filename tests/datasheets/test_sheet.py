"""One fetched sheet read into a record, or why it was held back."""

import hashlib

import pytest

from catalog.datasheets import sheet
from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.layout import Item
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.fiberlogy import read_fiberlogy
from catalog.datasheets.record import Reading
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target
from tests.helpers import pdf

TARGET = Target("fiberlogy-r-abs", "Fiberlogy", "R ABS", "ABS", "https://example.test/FIBERLOGY_RABS_TDS.pdf")


def never(_text: str, _items: list[Item]) -> Reading | None:
    pytest.fail("a sheet that should have been held back was handed to its reader")


class TestASheetWhoseTextIsAnImage:
    # Fiberlogy's sheets updated in May and June 2025 draw every word as a picture: the PDF's only text
    # is a stray "℃", drawn as "* 1" here.
    IMAGE = pdf("0 0 1 rg 10 10 380 180 re f BT /F1 9 Tf 20 20 Td (* 1) Tj ET")

    def test_is_held_back_as_having_no_text_layer_and_not_read(self) -> None:
        assert read_fetched(TARGET, never, None, "2026-12-12", self.IMAGE) == (
            "no text layer (its text is an image); held back"
        )

    def test_is_also_not_fiberlogys_template_to_its_reader(self) -> None:
        assert read_fiberlogy("℃") is None


def test_a_sheet_with_text_is_handed_to_its_reader() -> None:
    data = pdf("BT /F1 9 Tf 20 100 Td (TRADE NAME: Fiberlogy R ABS) Tj ET")
    texts: list[str] = []

    def reader(text: str, _items: list[Item]) -> Reading | None:
        texts.append(text)
        return None

    assert read_fetched(TARGET, reader, None, "2026-12-12", data) == "not a template this reader knows; held back"
    assert texts == ["TRADE NAME: Fiberlogy R ABS"]


def test_an_unavailable_sheet_returns_the_fetch_error_without_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    def fetch(url: str) -> str:
        assert url == TARGET.url
        return "HTTP 404"

    monkeypatch.setattr(sheet, "fetch_sheet", fetch)
    assert sheet.read_sheet(TARGET, never, None, "2026-12-12") == "HTTP 404"


def test_a_sheet_for_a_different_filament_is_held_back() -> None:
    data = pdf("BT /F1 9 Tf 20 180 Td (TRADE NAME: Fiberlogy R ABS) Tj 0 -20 Td (Physical Properties Test) Tj ET")
    target = Target("fiberlogy-asa-pro", "Fiberlogy", "ASA Pro", "ASA", "https://example.test/datasheet.pdf")
    result = read_fetched(target, READERS[target.brand], None, "2026-12-12", data)
    assert result == 'the sheet is for "Fiberlogy R ABS"; held back'


def test_a_fetched_sheet_is_pinned_and_checked_before_it_becomes_a_record(monkeypatch: pytest.MonkeyPatch) -> None:
    quote = "Melt Index ISO 1133 g/10 min 34.2"
    lines = [
        "TRADE NAME: Fiberlogy R ABS",
        "Print Temperature: 250 - 260",
        "Thermal Properties Test",
        quote,
        "Last update: January 12, 2026",
    ]
    data = pdf("BT /F1 9 Tf 20 180 Td " + " 0 -20 Td ".join(f"({line}) Tj" for line in lines) + " ET")
    ofdb: OfdbFilament = {
        "mechanical": [{"property": "melt_flow_rate", "direction": "unknown", "value": 33, "unit": "g/10 min"}]
    }

    def fetch(url: str) -> bytes:
        assert url == TARGET.url
        return data

    monkeypatch.setattr(sheet, "fetch_sheet", fetch)
    result = sheet.read_sheet(TARGET, READERS[TARGET.brand], ofdb, "2026-12-12")
    assert isinstance(result, dict)
    assert (result["filament"], result["brand"], result["name"]) == ("fiberlogy-r-abs", "Fiberlogy", "R ABS")
    assert result["sheet"] == {
        "url": TARGET.url,
        "title": "Fiberlogy R ABS",
        "version": "January 12, 2026",
        "sha256": hashlib.sha256(data).hexdigest(),
        "retrieved": "2026-12-12",
    }
    assert result["nozzle"] == {"min": 250, "max": 260}
    assert result["measurements"] == []
    assert result["unparsed"] == [f"(held back: the Open Filament Database gives 33 g/10 min) {quote}"]
