from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.recheck import SheetText, recheck, sheet_of
from catalog.datasheets.record import DatasheetRecord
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


def test_a_sheet_not_fetched_or_changed_has_no_text() -> None:
    record = abs_()
    assert sheet_of(record, "HTTP 503") == SheetText(None, unchecked="sheet not fetched (HTTP 503)")
    assert sheet_of(record, b"%PDF-1.7 another sheet").unchecked == (
        "the sheet has changed since it was read; scrape it again"
    )
