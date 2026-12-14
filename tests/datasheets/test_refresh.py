import copy
import threading
import time

import pytest

from catalog.datasheets import refresh
from catalog.datasheets.refresh import (
    UNCHANGED,
    Checked,
    LastCheck,
    Schedule,
    _conclude,
    _is_due,
    _Read,
    _transfer,
    check_sheets,
    due,
)
from catalog.datasheets.targets import Target
from tests.test_catalog import record


def target(filament: str, url: str = "https://example.com/a.pdf") -> Target:
    return Target(filament, "Bambu Lab", "PLA", "PLA", url)


def base() -> Checked:
    return Checked(target("1"), "2026-12-14", "old", None, "")


def last(at: str, *, failed: bool = False) -> LastCheck:
    return LastCheck(at, "abc", failed)


class TestWhichSheetsAreDue:
    def test_a_sheet_never_checked_or_checked_on_the_cutoff_or_before_is_due(self) -> None:
        assert _is_due(None, "2026-11-14", "2026-12-14")
        assert _is_due(last("2026-11-14"), "2026-11-14", "2026-12-14")
        assert not _is_due(last("2026-11-15"), "2026-11-14", "2026-12-14")

    def test_a_sheet_whose_last_check_failed_is_due_the_next_day_but_not_the_same_one(self) -> None:
        assert _is_due(last("2026-12-13", failed=True), "2026-11-14", "2026-12-14")
        assert not _is_due(last("2026-12-14", failed=True), "2026-11-14", "2026-12-14")

    def test_the_longest_unchecked_come_first_the_retried_after_them_and_at_most_the_budget(self) -> None:
        every = [target(name) for name in "abcd"]
        checks = {
            ("a", "https://example.com/a.pdf"): last("2026-10-01"),
            ("b", "https://example.com/a.pdf"): last("2026-12-13", failed=True),
            ("c", "https://example.com/a.pdf"): last("2026-09-01"),
            ("d", "https://example.com/a.pdf"): last("2026-12-10"),
        }
        assert [t.filament for t in due(every, checks, "2026-12-14", Schedule(30, 10))] == ["c", "a", "b"]
        assert [t.filament for t in due(every, checks, "2026-12-14", Schedule(30, 2))] == ["c", "a"]
        assert due(every, checks, "2026-12-14", Schedule(30, 0)) == []

    def test_at_most_the_store_budget_of_one_stores_pages_and_the_rest_after_them(self) -> None:
        pages = [
            Target(f"e{n}", "ELEGOO", "PLA", "PLA", f"https://eu.elegoo.com/p{n}", store_page=True) for n in range(4)
        ]
        # A sheet of a store's brand is not one of its pages: only the sheet budget bounds it.
        sheet = Target("pdf", "ELEGOO", "PLA", "PLA", "https://elegoo.com/pla.pdf")
        every = [*pages, sheet, target("a")]
        chosen = due(every, {}, "2026-12-14", Schedule(30, 10, 2))
        assert len([t for t in chosen if t.store_page]) == 2
        assert {"a", "pdf"} <= {t.filament for t in chosen}
        assert "pdf" in [t.filament for t in due(every, {}, "2026-12-14", Schedule(30, 10, 0))]
        assert len(due(every, {}, "2026-12-14", Schedule(30, 2, 2))) == 2


def test_each_sites_sheets_are_checked_in_turn_the_sites_at_once_and_come_back_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    slow = [target("s1", "https://slow.test/1.pdf"), target("s2", "https://slow.test/2.pdf")]
    fast = target("f", "https://fast.test/f.pdf")
    started = threading.Event()
    asked: list[str] = []
    waited: list[bool] = []

    def fetch(url: str) -> bytes | str:
        asked.append(url)
        if url.startswith("https://slow."):
            # The fast site is asked while the slow one is still busy with its first sheet: in turn,
            # the wait would run out.
            waited.append(started.wait(5))
            time.sleep(0.01)
        else:
            started.set()
        return "gone"

    found = check_sheets([slow[0], fast, slow[1]], {}, {}, "2026-12-14", fetch=fetch)
    assert waited == [True, True]
    assert [c.failure for c in found] == ["gone"] * 3
    assert [c.target.filament for c in found] == ["s1", "f", "s2"]
    assert asked.index("https://fast.test/f.pdf") < asked.index("https://slow.test/2.pdf")
    assert asked.index("https://slow.test/1.pdf") < asked.index("https://slow.test/2.pdf")


def test_a_transfer_that_breaks_is_one_sheets_failure_named_by_its_error_or_its_kind() -> None:
    def broken(_: str) -> bytes | str:
        raise ConnectionError("reset")

    def silent(_: str) -> bytes | str:
        raise TimeoutError

    assert _transfer(lambda _: b"%PDF", "u") == b"%PDF"
    assert _transfer(lambda _: "HTTP 404", "u") == "HTTP 404"
    assert _transfer(broken, "u") == "the transfer broke: reset"
    assert _transfer(silent, "u") == "the transfer broke: TimeoutError"


class TestWhatAReadingComesTo:
    def test_a_sheet_held_back_whole_keeps_the_record_and_the_sha_it_had(self) -> None:
        checked = _conclude(base(), None, _Read("an image", "new", " <u>"))
        assert (checked.sha256, checked.record, checked.held_back) == ("old", None, "an image <u>")
        assert checked.note == "an image <u>"

    def test_a_reading_the_record_already_has_apart_from_its_day_is_unchanged(self) -> None:
        had = record("1", "PLA", 1.2)
        again = copy.deepcopy(had)
        again["sheet"]["retrieved"] = "2026-12-14"
        checked = _conclude(base(), had, _Read(again, "new", ""))
        assert (checked.sha256, checked.record, checked.note) == ("new", None, UNCHANGED)

    def test_a_new_reading_is_the_filaments_record_and_its_notes_list_the_checks_it_failed(self) -> None:
        read = record("1", "PLA", 1.3)
        read["unparsed"] = ["(held back: x) quote"]
        checked = _conclude(base(), record("1", "PLA", 1.2), _Read(read, "new", ""))
        assert checked.record == read
        assert checked.note == "0 results\n    check: (held back: x) quote"
