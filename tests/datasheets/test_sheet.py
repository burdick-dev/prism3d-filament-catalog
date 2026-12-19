"""One fetched sheet read into a record, or why it was held back."""

import dataclasses
import hashlib

import pytest

from catalog.datasheets import sheet
from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.layout import Item
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.fiberlogy import read_fiberlogy
from catalog.datasheets.record import Columns, Reading, reading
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
            "no text, in its text layer or as OCR reads it; held back"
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


class TestAProductLinesColumns:
    """A sheet with a column per product of a line, as Polymaker's Panchroma: which is a filament's."""

    LINE = Columns(
        "Line",
        "basic",
        "PLA",
        {name: reading(f"Line {name}", None) for name in ("basic", "matte", "silk", "others")},
        {"glow": "others", "uv shift": "others"},
    )

    def column(self, name: str, material: str | None = "PLA") -> str | None:
        found = sheet.column_for(Target("f", "Maker", name, material, "https://example.test/line.pdf"), self.LINE)
        return None if found is None else found["title"]

    def test_is_the_one_the_name_holds_or_a_product_the_maker_puts_there(self) -> None:
        assert self.column("Line Matte PLA") == "Line matte"
        assert self.column("Line Glow PLA") == "Line others"
        assert self.column("Line UV Shift PLA") == "Line others"

    def test_is_the_plain_one_for_a_name_saying_nothing_beyond_the_line_and_material(self) -> None:
        assert self.column("Line PLA") == "Line basic"
        assert self.column("Line PLA", None) == "Line basic"

    def test_is_none_for_another_line_material_word_or_two_columns(self) -> None:
        assert self.column("Other Matte PLA") is None
        assert self.column("Line PLA", "PETG") is None
        assert self.column("Line Gradient PLA") is None
        assert self.column("Line Matte Silk PLA") is None
        assert self.column("Line UV PLA") is None

    def test_is_none_for_a_product_whose_column_the_sheet_as_read_lacks(self) -> None:
        line = self.LINE._replace(readings={k: v for k, v in self.LINE.readings.items() if k != "others"})
        glow = Target("f", "Maker", "Line Glow PLA", "PLA", "https://example.test/line.pdf")
        assert sheet.column_for(glow, line) is None
        assert (
            sheet.column_for(Target("f", "Maker", "Line Glow Matte PLA", "PLA", "https://x.test/l.pdf"), line) is None
        )

    def test_held_back_names_why(self) -> None:
        target = Target("f", "Maker", "Line Gradient PLA", "PLA", "https://example.test/line.pdf")
        assert (
            sheet._for_target(target, self.LINE, False) == 'the sheet has no column for "Line Gradient PLA"; held back'
        )
        assert sheet._for_target(target, None, False) == "not a template this reader knows; held back"
        own = reading("Fiberlogy R ABS", None)
        assert sheet._for_target(TARGET, own, False) is own


class TestASheetsText:
    def test_is_its_text_and_pieces_or_why_it_has_none(self) -> None:
        text = sheet._text_and_items(TARGET, pdf("BT /F1 9 Tf 20 100 Td (TRADE NAME: Fiberlogy R ABS) Tj ET"), False)
        assert not isinstance(text, str)
        assert text[0] == "TRADE NAME: Fiberlogy R ABS"
        assert sheet._text_and_items(TARGET, pdf("BT /F1 9 Tf 20 20 Td (* 1) Tj ET"), False) == (
            "no text, in its text layer or as OCR reads it; held back"
        )

    def test_of_a_store_page_whose_brand_is_not_read_is_why(self) -> None:
        assert sheet._text_and_items(TARGET, b"<html></html>", True) == (
            "a web page, not a sheet, and Fiberlogy's store pages are not read; held back"
        )


def test_a_store_page_that_led_to_a_file_is_not_read() -> None:
    target = dataclasses.replace(TARGET, brand="ELEGOO", url="https://us.elegoo.com/products/pla", store_page=True)
    data = pdf("BT /F1 9 Tf 20 100 Td (TRADE NAME: Fiberlogy R ABS) Tj ET")
    assert read_fetched(target, never, None, "2026-12-12", data) == sheet.NOT_THE_PAGE
