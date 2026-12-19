"""The daily collect run's data sheets: which are due, what a run does with one that is unchanged,
changed or gone, and that a run which only checked things commits nothing. No test touches the
network: every fetch is a fake."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from catalog.collect import Sheets, Snapshots, collect, main
from catalog.datasheets import refresh
from catalog.datasheets.pdf import fetch_sheet, sha256
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.refresh import LastCheck, Schedule, due
from catalog.datasheets.targets import Target
from catalog.scrape import last_checks
from catalog.storage.dolt import commit, open_catalog, put_record, records, rows
from tests.merge.test_merge import fixture

TODAY = "2026-12-12"
#: The fixture's one Bambu Lab filament with a sheet.
PLA_BASIC = ("bambu-pla-basic", "https://example.test/pla-basic.pdf")
SHEET = b"%PDF PLA Basic V3"


def target(filament: str) -> Target:
    return Target(filament, "Bambu Lab", filament, "PLA", f"https://example.test/{filament}.pdf")


class TestWhichSheetsAreDue:
    def test_a_sheet_checked_within_the_limit_waits_and_one_older_or_never_checked_is_due(self) -> None:
        fresh, old, never = target("fresh"), target("old"), target("never")
        last = {
            (fresh.filament, fresh.url): LastCheck("2026-11-13", "a"),
            (old.filament, old.url): LastCheck("2026-11-12", "b"),
        }
        assert due([fresh, old, never], last, TODAY, Schedule(30)) == [never, old]

    def test_the_budget_takes_the_longest_unchecked_first(self) -> None:
        every = [target(f"f{at}") for at in range(6)]
        last = {(t.filament, t.url): LastCheck(f"2026-0{at + 1}-01", "a") for at, t in enumerate(every)}
        del last[(every[4].filament, every[4].url)]
        assert due(every, last, TODAY, Schedule(30, 3)) == [every[4], every[0], every[1]]
        assert due(every, last, TODAY, Schedule(30, 0)) == []

    def test_sheets_checked_the_same_day_are_taken_in_another_order_the_next_day(self) -> None:
        every = [target(f"f{at}") for at in range(40)]
        last = {(t.filament, t.url): LastCheck("2026-01-01", "a") for t in every}
        today = due(every, last, "2026-12-12", Schedule(budget=5))
        assert today == due(every, last, "2026-12-12", Schedule(budget=5))
        assert today != due(every, last, "2026-12-13", Schedule(budget=5))

    def test_a_sheet_whose_last_check_failed_is_due_the_next_day_after_the_rest(self) -> None:
        failed, fresh, old, never = target("failed"), target("fresh"), target("old"), target("never")
        last = {
            (failed.filament, failed.url): LastCheck("2026-12-11", "a", failed=True),
            (fresh.filament, fresh.url): LastCheck("2026-12-11", "b"),
            (old.filament, old.url): LastCheck("2026-11-12", "c"),
        }
        assert due([failed, fresh, old, never], last, TODAY, Schedule(30)) == [never, old, failed]
        # One that fails every day takes only what the budget leaves.
        assert due([failed, fresh, old, never], last, TODAY, Schedule(30, 2)) == [never, old]

    def test_a_sheet_that_failed_today_waits_for_tomorrow(self) -> None:
        failed = target("failed")
        last = {(failed.filament, failed.url): LastCheck(TODAY, "a", failed=True)}
        assert due([failed], last, TODAY, Schedule(30)) == []
        assert due([failed], last, "2026-12-13", Schedule(30)) == [failed]

    def test_a_sheet_held_back_by_a_check_that_kept_no_bytes_is_due_the_next_day(self) -> None:
        unkept, kept = target("unkept"), target("kept")
        last = {
            (unkept.filament, unkept.url): LastCheck("2026-12-11", None, held_back=True),
            (kept.filament, kept.url): LastCheck("2026-12-11", None, held_back=True, held_sha256="abc"),
        }
        # Fetched again, it keeps the bytes it holds back, to read again from the cache.
        assert due([unkept, kept], last, TODAY, Schedule(30)) == [unkept]
        assert (
            due([unkept], {**last, (unkept.filament, unkept.url): LastCheck(TODAY, None, held_back=True)}, TODAY) == []
        )

    def test_a_failed_sheet_that_is_stale_anyway_keeps_its_place(self) -> None:
        failed, old = target("failed"), target("old")
        last = {
            (failed.filament, failed.url): LastCheck("2026-10-01", "a", failed=True),
            (old.filament, old.url): LastCheck("2026-11-01", "b"),
        }
        assert due([old, failed], last, TODAY, Schedule(30)) == [failed, old]


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    # targets/ is read from the working folder: the repository's own must not add sheets.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    # The fixture's Prusament filament stands for a brand with no reader: only Bambu Lab's sheets are due.
    monkeypatch.setattr(refresh, "READERS", {"Bambu Lab": READERS["Bambu Lab"]})
    return str(tmp_path / "catalog.db")


def snapshots() -> Snapshots:
    return Snapshots.of(fixture("ofdb"), fixture("openprinttag"))


def sheets(**budget: Any) -> Sheets:
    return Sheets(fixture("ofdb"), **budget)


def pla_basic(sha: str, density: float, retrieved: str = "2026-11-01") -> DatasheetRecord:
    filament, url = PLA_BASIC
    return {
        "filament": filament,
        "brand": "Bambu Lab",
        "name": "PLA Basic",
        "sheet": {"url": url, "title": "PLA Basic", "version": "V3.0", "sha256": sha, "retrieved": retrieved},
        "density": density,
        "nozzle": None,
        "bed": None,
        "chamber": None,
        "drying": None,
        "fan": None,
        "print_speed": None,
        "min_nozzle": None,
        "specimen": None,
        "measurements": [],
        "unparsed": [],
        "excluded": [],
    }


def with_record(path: str, record: DatasheetRecord) -> None:
    """The catalog collected once, with ``record`` read before sheets were checked daily."""
    db = open_catalog(path)
    put_record(db, record)
    commit(db, "Read the sheets")
    db.close()
    assert collect(snapshots(), "2026-11-01", path) is not None


def fetches(monkeypatch: pytest.MonkeyPatch, served: dict[str, Any]) -> list[str]:
    """Serves each url's bytes, or its failure: a string the maker answered with, or an error raised."""
    asked: list[str] = []

    def fetch(url: str, **_: object) -> bytes | str:
        asked.append(url)
        answer = served[url]
        if isinstance(answer, Exception):
            raise answer
        return answer  # type: ignore[no-any-return]

    monkeypatch.setattr(refresh, "fetch_sheet", fetch)
    return asked


def reads_as(monkeypatch: pytest.MonkeyPatch, density: float) -> list[bytes]:
    """Has the reader read PLA Basic's sheet with ``density``, dated the day it reads it."""
    read: list[bytes] = []

    def read_fetched(_target: Target, _read: object, _ofdb: object, today: str, data: bytes) -> DatasheetRecord:
        read.append(data)
        return pla_basic(sha256(data), density, today)

    monkeypatch.setattr(refresh, "read_fetched", read_fetched)
    return read


def test_an_unchanged_sheet_that_reads_the_same_keeps_its_record_and_the_run_commits_nothing(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    before = Path(path).read_bytes()
    asked = fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    read = reads_as(monkeypatch, 1.24)
    assert collect(snapshots(), TODAY, path, sheets()) is None
    assert asked == [PLA_BASIC[1]]
    assert read == [SHEET]
    # Only when it was checked changed: the file is as it was, so the workflow opens no pull request.
    assert Path(path).read_bytes() == before


def test_an_unchanged_sheet_its_reader_now_reads_differently_replaces_its_record(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    reads_as(monkeypatch, 1.25)
    assert collect(snapshots(), TODAY, path, sheets()) is not None
    db = open_catalog(path)
    assert [(r["density"], r["sheet"]["retrieved"]) for r in records(db)] == [(1.25, TODAY)]
    assert rows(db, "select density from filaments where id = ?", PLA_BASIC[0])[0]["density"] == 1.25
    db.close()


def test_a_changed_sheet_is_read_again_and_its_record_and_check_are_committed(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_record(path, pla_basic("old", 1.24))
    fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    read: list[bytes] = []

    def read_fetched(_target: Target, _read: object, _ofdb: object, today: str, data: bytes) -> DatasheetRecord:
        read.append(data)
        return pla_basic(sha256(data), 1.25, today)

    monkeypatch.setattr(refresh, "read_fetched", read_fetched)
    assert collect(snapshots(), TODAY, path, sheets()) is not None
    assert read == [SHEET]
    db = open_catalog(path)
    assert [(r["density"], r["sheet"]["sha256"]) for r in records(db)] == [(1.25, sha256(SHEET))]
    assert rows(db, "select density, sources from filaments where id = ?", PLA_BASIC[0])[0]["density"] == 1.25
    assert rows(db, "select * from sheet_checks") == [
        {
            "filament_id": PLA_BASIC[0],
            "url": PLA_BASIC[1],
            "checked_at": TODAY,
            "sha256": sha256(SHEET),
            "failure": None,
            "held_back": None,
            "unlinked": None,
            "held_sha256": None,
        }
    ]
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()
    # Checked today, it is not due again tomorrow.
    asked = fetches(monkeypatch, {})
    assert collect(snapshots(), "2026-12-13", path, sheets()) is None
    assert asked == []


@pytest.mark.parametrize(
    "failure",
    ["HTTP 404", httpx.RemoteProtocolError("peer closed connection without sending complete message body")],
    ids=["gone", "broken transfer"],
)
def test_a_sheet_that_cannot_be_fetched_is_skipped_reported_and_its_record_kept(
    path: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], failure: object
) -> None:
    ofdb = fixture("ofdb")
    silk = next(f for f in ofdb["filaments"] if f["id"] == "bambu-pla-silk")
    silk["data_sheet_url"] = "https://example.test/pla-silk.pdf"
    with_record(path, pla_basic("old", 1.24))
    fetches(monkeypatch, {PLA_BASIC[1]: failure, silk["data_sheet_url"]: SHEET})
    monkeypatch.setattr(
        refresh, "read_fetched", lambda target, *_: {**pla_basic(sha256(SHEET), 1.3), "filament": target.filament}
    )
    capsys.readouterr()
    assert collect(Snapshots.of(ofdb, fixture("openprinttag")), TODAY, path, Sheets(ofdb))
    out = capsys.readouterr().out
    assert "1 read again, 0 held back, 0 refused, 1 failed" in out
    assert f"failed: Bambu Lab PLA Basic <{PLA_BASIC[1]}>:" in out
    db = open_catalog(path)
    assert {r["filament"]: r["density"] for r in records(db)} == {"bambu-pla-basic": 1.24, "bambu-pla-silk": 1.3}
    failed = rows(db, "select sha256, failure from sheet_checks where filament_id = ?", PLA_BASIC[0])
    assert failed[0]["sha256"] == "old"
    assert failed[0]["failure"]
    assert last_checks(db)[PLA_BASIC].failed
    assert not last_checks(db)[("bambu-pla-silk", silk["data_sheet_url"])].failed
    db.close()
    # The next day the failed sheet is due again, and the one read is not.
    asked = fetches(monkeypatch, {PLA_BASIC[1]: SHEET, silk["data_sheet_url"]: SHEET})
    assert collect(Snapshots.of(ofdb, fixture("openprinttag")), "2026-12-13", path, Sheets(ofdb))
    assert asked == [PLA_BASIC[1]]
    db = open_catalog(path)
    assert not last_checks(db)[PLA_BASIC].failed
    db.close()


def test_a_run_warns_of_a_sheet_we_found_that_the_database_now_links_too(
    path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    filament, url = PLA_BASIC
    Path("targets").mkdir()
    Path("targets/bambu-lab.json").write_text(
        json.dumps([{"filament": filament, "url": url, "found_on": "https://example.test/pla"}]), encoding="utf-8"
    )
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    capsys.readouterr()
    collect(snapshots(), TODAY, path, sheets(budget=0))
    assert (
        f"::warning::targets/bambu-lab.json: the Open Filament Database now links {url} for {filament} too;"
        " drop our entry" in capsys.readouterr().out
    )


def test_the_budget_limits_how_many_sheets_one_run_fetches(path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    asked = fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    assert collect(snapshots(), TODAY, path, sheets(budget=0)) is None
    assert asked == []


def test_a_collect_without_sheets_fetches_none_and_merges_as_before(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetches(monkeypatch, {})
    for name in ("ofdb", "openprinttag"):
        (tmp_path / f"{name}.json").write_text(json.dumps(fixture(name)), encoding="utf-8")
    given: list[Sheets | None] = []
    real = collect

    def spy(snapshots: Snapshots, today: str, sheets: Sheets | None) -> str | None:
        given.append(sheets)
        return real(snapshots, today, path, sheets)

    monkeypatch.setattr("catalog.collect.collect", spy)
    args = [f"--{name}={tmp_path / f'{name}.json'}" for name in ("ofdb", "openprinttag")]
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, "--no-sheets", TODAY])
    main()
    # It fetches none, but knows which sheets are linked, to forget the checks of those that are not.
    assert [None if each is None else (each.fetch, each.snapshot == fixture("ofdb")) for each in given] == [
        (False, True)
    ]
    without = str(tmp_path / "without.db")
    collect(snapshots(), TODAY, without)
    db, other = open_catalog(path), open_catalog(without)
    for table in ("brands", "filaments", "colors", "sizes", "measurements", "sheet_reads", "sheet_checks"):
        query = f"select * from {table} order by 1, 2"
        assert rows(db, query) == rows(other, query), table
    db.close()
    other.close()


def test_the_command_line_passes_the_limit_and_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ofdb", "openprinttag"):
        (tmp_path / f"{name}.json").write_text(json.dumps(fixture(name)), encoding="utf-8")
    given: list[Sheets | None] = []
    monkeypatch.setattr("catalog.collect.collect", lambda _s, _t, sheets: given.append(sheets))
    args = [f"--{name}={tmp_path / f'{name}.json'}" for name in ("ofdb", "openprinttag")]
    budgets = ["--stale-days=7", "--sheet-budget=5", "--store-budget=3"]
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, *budgets, TODAY])
    main()
    assert given == [Sheets(fixture("ofdb"), 7, 5, 3)]
    given.clear()
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, TODAY])
    main()
    assert given == [Sheets(fixture("ofdb"), refresh.STALE_DAYS, refresh.BUDGET, refresh.STORE_BUDGET)]


def test_a_failure_with_no_message_is_reported_by_its_kind() -> None:
    sheet = target("silent")

    def fetch(_url: str) -> bytes:
        raise httpx.ReadError("")

    (checked,) = refresh.check_sheets([sheet], {}, {}, TODAY, fetch=fetch)
    assert checked.failure == "the transfer broke: ReadError"


@pytest.mark.parametrize("known", ["old", None], ids=["read before", "never read"])
def test_a_held_back_sheet_keeps_the_sha256_it_had_so_it_is_read_again_when_next_due(
    monkeypatch: pytest.MonkeyPatch, known: str | None
) -> None:
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: "not a template this reader knows; held back")
    sheet = target("held")
    last = {refresh.key(sheet): LastCheck("2026-11-01", known)}
    (checked,) = refresh.check_sheets([sheet], last, {}, TODAY, fetch=lambda _: SHEET)
    assert (checked.sha256, checked.record, checked.failure) == (known, None, None)
    assert checked.note == "not a template this reader knows; held back"
    # The bytes it held back are named apart, to be read again from the cache.
    assert checked.held_sha256 == sha256(SHEET)
    # Next due, its bytes are not the ones it has on record, so its reader reads them again.
    read: list[bytes] = []

    def read_again(*args: Any) -> str:
        read.append(args[-1])
        return "held back"

    monkeypatch.setattr(refresh, "read_fetched", read_again)
    refresh.check_sheets(
        [sheet], {refresh.key(sheet): LastCheck(TODAY, checked.sha256)}, {}, "2027-01-11", fetch=lambda _: SHEET
    )
    assert read == [SHEET]


class TestReadingHeldBackSheetsAgainFromTheCache:
    HELD = LastCheck("2026-12-01", None, held_back=True, held_sha256="abc")

    @staticmethod
    def serve(monkeypatch: pytest.MonkeyPatch, cached: set[str], reading: DatasheetRecord | str) -> list[str]:
        """The cache holds ``cached``; the reader reads each sheet as ``reading``, and records the day it is given."""
        days: list[str] = []
        monkeypatch.setattr(refresh, "cached", lambda sha: sha in cached)
        monkeypatch.setattr(refresh, "fetch_sheet", lambda _url, sha: SHEET)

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

    def test_a_sheet_still_held_back_keeps_its_bytes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        sheet = target("held")
        self.serve(monkeypatch, {"abc"}, "no text, in its text layer or as OCR reads it; held back")
        (checked,) = refresh.reread_held([sheet], {refresh.key(sheet): self.HELD}, {})
        assert (checked.record, checked.held_sha256) == (None, "abc")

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


def test_a_held_back_sheet_is_read_from_the_cache_by_a_later_run_before_it_is_due(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: "no text, in its text layer or as OCR reads it; held back")
    # Keeping the bytes held back is news: committed, so the sheet is not fetched again tomorrow.
    assert collect(snapshots(), TODAY, path, sheets()) is not None
    db = open_catalog(path)
    assert rows(db, "select held_back, held_sha256 from sheet_checks") == [
        {"held_back": "no text, in its text layer or as OCR reads it; held back", "held_sha256": sha256(SHEET)}
    ]
    db.close()
    # The next day, a reader that reads it now does so from the cache, though the sheet is not due.
    monkeypatch.setattr(refresh, "fetch_sheet", fetch_sheet)
    cache = Path(".cache/sheets")
    cache.mkdir(parents=True)
    (cache / f"{sha256(SHEET)}.pdf").write_bytes(SHEET)
    read = reads_as(monkeypatch, 1.25)
    assert collect(snapshots(), "2026-12-13", path, sheets()) is not None
    assert read == [SHEET]
    db = open_catalog(path)
    assert [(r["density"], r["sheet"]["retrieved"]) for r in records(db)] == [(1.25, TODAY)]
    assert rows(db, "select checked_at, held_back, held_sha256 from sheet_checks") == [
        {"checked_at": TODAY, "held_back": None, "held_sha256": None}
    ]
    db.close()
