import copy
from dataclasses import replace

import pytest

from catalog.datasheets import recheck as module
from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.recheck import SheetText, _not_read, linked, recheck, sheet_of
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.targets import Target
from tests.helpers import fixture, record_of

SHEET = fixture("bambu-v3.txt")
ABS: dict[str, OfdbFilament] = {"bambu-abs": {"material": "ABS"}}


def abs_() -> DatasheetRecord:
    return record_of(read_bambu(SHEET), "Bambu Lab", filament="bambu-abs", name="ABS")


def with_text(_record: DatasheetRecord) -> SheetText:
    return SheetText(SHEET)


def test_a_value_a_check_now_fails_is_held_back() -> None:
    record = abs_()
    modulus = next(result for result in record["measurements"] if result["property"] == "tensile_modulus")
    modulus["value"] = 25000
    [held] = recheck([abs_(), record], ABS, with_text)
    assert 25000 not in [result["value"] for result in held["measurements"]]
    assert len(held["measurements"]) < len(abs_()["measurements"])
    assert any("above any unfilled ABS's modulus" in each["reason"] for each in held["held_back"])
    # Held back once, it passes the next run's re-check.
    assert recheck([held], ABS, with_text) == []


def test_a_record_without_its_sheets_text_is_left_as_it_is() -> None:
    record = abs_()
    record["measurements"][0]["value"] = 25000
    assert recheck([record], ABS, lambda _: SheetText(None, unchecked="not in the cache")) == []


class TestReadingWithTheReadersOfNow:
    TARGET = Target("bambu-abs", "Bambu Lab", "ABS", "ABS", "https://example.com/a.pdf")

    @staticmethod
    def serve(monkeypatch: pytest.MonkeyPatch, reading: DatasheetRecord | str | Exception, cached: bool = True) -> None:
        """The cache holds the sheet, or not, and its reader reads it as ``reading``, or trips."""

        def read(_target: Target, _read: object, _ofdb: object, today: str, _data: bytes) -> DatasheetRecord | str:
            assert today == "2026-12-11"
            if isinstance(reading, Exception):
                raise reading
            return reading

        monkeypatch.setattr(module, "cached_copy", lambda _sha: b"%PDF-1.7" if cached else None)
        monkeypatch.setattr(module, "read_fetched", read)

    def test_a_reading_that_differs_replaces_the_record(self, monkeypatch: pytest.MonkeyPatch) -> None:
        now = abs_()
        now["measurements"].pop()
        self.serve(monkeypatch, now)
        assert recheck([abs_()], ABS, with_text, linked([self.TARGET])) == [now]

    def test_a_reading_that_is_the_record_leaves_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.serve(monkeypatch, abs_())
        assert recheck([abs_()], ABS, with_text, linked([self.TARGET])) == []

    @pytest.mark.parametrize(
        ("reading", "cached"),
        [('the sheet is for "PETG"; held back', True), (IndexError("odd layout"), True), (abs_(), False)],
        ids=["held back whole", "the reader trips", "not cached"],
    )
    def test_a_sheet_with_no_reading_keeps_its_record_and_is_checked_again(
        self, monkeypatch: pytest.MonkeyPatch, reading: DatasheetRecord | str | Exception, cached: bool
    ) -> None:
        self.serve(monkeypatch, reading, cached)
        assert recheck([abs_()], ABS, with_text, linked([self.TARGET])) == []
        record = abs_()
        next(each for each in record["measurements"] if each["property"] == "tensile_modulus")["value"] = 25000
        [held] = recheck([record], ABS, with_text, linked([self.TARGET]))
        assert 25000 not in [each["value"] for each in held["measurements"]]

    def test_a_sheet_no_filament_links_now_is_not_read(self, monkeypatch: pytest.MonkeyPatch) -> None:
        now = abs_()
        now["measurements"].pop()
        self.serve(monkeypatch, now)
        moved = replace(self.TARGET, url="https://example.com/b.pdf")
        assert recheck([abs_()], ABS, with_text, linked([moved])) == []

    def test_a_page_fallen_back_to_is_a_sheet_of_its_own(self) -> None:
        page = replace(self.TARGET, fallbacks=("https://example.com/b",), store_page=True)
        assert linked([page]) == {
            ("bambu-abs", url): replace(page, url=url, fallbacks=())
            for url in ("https://example.com/a.pdf", "https://example.com/b")
        }


def test_a_sheet_not_fetched_or_changed_has_no_text() -> None:
    record = abs_()
    assert sheet_of(record, "HTTP 503") == SheetText(None, unchecked="sheet not fetched (HTTP 503)")
    assert sheet_of(record, b"%PDF-1.7 another sheet").unchecked == (
        "the sheet has changed since it was read; scrape it again"
    )


PAGE = b"<!doctype html><html></html>"
PDF = b"%PDF-1.7"


@pytest.mark.parametrize(
    ("brand", "url", "data", "why"),
    [
        ("ROSA3D Filaments", "https://www.rosa3d.pl/en/product/pdf/1", PAGE, None),
        ("ROSA3D Filaments", "https://cdn.example.com/a", PAGE, "off ROSA3D Filaments's own website"),
        ("ROSA3D Filaments", "https://www.rosa3d.pl/a.pdf", PDF, "not a web page, as ROSA3D Filaments's sheets are"),
        ("Bambu Lab", "https://example.com/a.pdf", PDF, None),
        ("Bambu Lab", "https://example.com/a", PAGE, "a web page, and Bambu Lab's store pages are not read"),
        ("ELEGOO", "https://us.elegoo.com/products/pla", PAGE, None),
    ],
)
def test_a_sheet_is_not_read_off_its_brands_site_or_in_the_wrong_form(
    brand: str, url: str, data: bytes, why: str | None
) -> None:
    record = copy.deepcopy(record_of(read_bambu(SHEET), brand))
    record["sheet"]["url"] = url
    assert _not_read(record, data) == why
