"""Which held-back sheets are due, and reading them again from the cache (catalog.datasheets.refresh)."""

from dataclasses import replace

import pytest

from catalog.datasheets import refresh
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.refresh import LastCheck
from catalog.datasheets.targets import Target
from tests.test_sheets import SHEET, TODAY, pla_basic, target


@pytest.mark.parametrize(
    ("before", "is_due"),
    [
        (None, True),
        (LastCheck("2026-11-12", "a"), True),
        (LastCheck("2026-11-13", "a"), False),
        (LastCheck("2026-12-01", "a", failed=True), True),
        (LastCheck(TODAY, "a", failed=True), False),
        (LastCheck("2026-12-01", "a", held_back=True), True),
        (LastCheck(TODAY, "a", held_back=True), False),
        (LastCheck("2026-12-01", "a", held_back=True, held_sha256="b"), False),
    ],
    ids=[
        "never checked",
        "stale",
        "fresh",
        "failed before today",
        "failed today",
        "held back with no bytes kept",
        "held back today",
        "held back with its bytes kept",
    ],
)
def test_a_sheet_is_due_when_never_checked_stale_failed_or_held_back_with_no_bytes_kept(
    before: LastCheck | None, is_due: bool
) -> None:
    assert refresh._is_due(before, "2026-11-12", TODAY) is is_due


class TestReadingHeldBackSheetsAgainFromTheCache:
    HELD = LastCheck("2026-12-01", None, held_back=True, held_sha256="abc")

    @staticmethod
    def serve(monkeypatch: pytest.MonkeyPatch, cached: set[str], reading: DatasheetRecord | str) -> list[str]:
        """The cache holds ``cached``; the reader reads each sheet as ``reading``, and records the day it is given."""
        days: list[str] = []
        monkeypatch.setattr(refresh, "cached_copy", lambda sha: SHEET if sha in cached else None)

        def read(_target: Target, _read: object, _ofdb: object, today: str, _data: bytes) -> DatasheetRecord | str:
            days.append(today)
            return reading

        monkeypatch.setattr(refresh, "read_fetched", read)
        return days

    def test_a_sheet_now_read_keeps_the_day_it_was_fetched_and_dates_its_record_then(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sheet = target("held")
        days = self.serve(monkeypatch, {"abc"}, pla_basic("abc", 1.24, "2026-12-01"))
        (checked,) = refresh.reread_held([sheet], {refresh.key(sheet): self.HELD}, {})
        assert days == ["2026-12-01"]
        assert (checked.checked_at, checked.sha256, checked.held_back, checked.held_sha256) == (
            "2026-12-01",
            "abc",
            None,
            None,
        )
        assert checked.record is not None
        assert checked.record["density"] == 1.24

    def test_a_sheet_still_held_back_or_read_as_the_record_it_has_is_left_for_the_recheck(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Left out of the run's checks, its record is checked again against its own sheet.
        sheet, last = target("held"), {refresh.key(target("held")): self.HELD}
        self.serve(monkeypatch, {"abc"}, "no text, in its text layer or as OCR reads it; held back")
        assert refresh.reread_held([sheet], last, {}) == []
        had = pla_basic("abc", 1.24, "2026-12-01")
        self.serve(monkeypatch, {"abc"}, had)
        assert refresh.reread_held([sheet], last, {}, held={"held": had}) == []

    def test_a_sheet_now_held_back_for_another_reason_says_so_at_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # As once it is decided not to be the filament's: its erratum need not wait for the next fetch.
        sheet, was = target("held"), 'the sheet is for "PETG"; held back'
        last = {refresh.key(sheet): replace(self.HELD, why=was)}
        self.serve(monkeypatch, {"abc"}, was)
        assert refresh.reread_held([sheet], last, {}) == []
        now = 'reviewed: not a sheet for "held"; held back'
        self.serve(monkeypatch, {"abc"}, now)
        (checked,) = refresh.reread_held([sheet], last, {})
        assert (checked.checked_at, checked.record, checked.held_back) == ("2026-12-01", None, now)
        assert checked.held_sha256 == "abc"

    def test_older_bytes_do_not_replace_a_record_read_since(self, monkeypatch: pytest.MonkeyPatch) -> None:
        sheet = target("held")
        self.serve(monkeypatch, {"abc"}, pla_basic("abc", 1.24, "2026-12-01"))
        since = pla_basic("def", 1.3, "2026-12-05")
        assert refresh.reread_held([sheet], {refresh.key(sheet): self.HELD}, {}, held={"held": since}) == []

    def test_waits_for_its_fetch_when_not_cached_checked_this_run_a_store_page_or_a_trip(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sheet, page = target("held"), Target("page", "ELEGOO", "page", "PLA", "https://example.test/p", store_page=True)
        last = {refresh.key(sheet): self.HELD, refresh.key(page): self.HELD}
        self.serve(monkeypatch, set(), "held back")
        assert refresh.reread_held([sheet, page], last, {}) == []
        self.serve(monkeypatch, {"abc"}, "held back")
        assert refresh.reread_held([sheet, page], last, {}, skip={refresh.key(sheet)}) == []
        # A sheet never held back, or read since, has nothing to read again.
        assert refresh.reread_held([sheet], {refresh.key(sheet): LastCheck("2026-12-01", "abc")}, {}) == []

        def trip(*_: object) -> str:
            raise ValueError("odd layout")

        monkeypatch.setattr(refresh, "read_fetched", trip)
        assert refresh.reread_held([sheet], last, {}) == []


def test_a_store_page_held_back_keeps_no_bytes_as_its_page_may_not_be_the_one_its_check_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: "not a template this reader knows; held back")
    page = Target("page", "Bambu Lab", "page", "PLA", "https://example.test/p", store_page=True)
    (checked,) = refresh.check_sheets([page], {}, {}, TODAY, fetch=lambda _: SHEET)
    assert (checked.held_back, checked.held_sha256) == ("not a template this reader knows; held back", None)
