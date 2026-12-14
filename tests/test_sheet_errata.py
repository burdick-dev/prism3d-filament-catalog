"""The errata of whole sheets: held back whole, or not fetched or read, from ``sheet_checks``; the
checks of sheets no filament links any more forgotten; and the source they name credited."""

from pathlib import Path

import pytest

from catalog.collect import collect
from catalog.datasheets import refresh
from catalog.datasheets.pdf import sha256
from catalog.datasheets.readers import READERS
from catalog.storage import tables
from catalog.storage.dolt import (
    forget_checks,
    open_catalog,
    put_sheet_checks,
    read_committed,
    rows,
    unlinked_checks,
)
from catalog.storage.sheet_errata import MOST_SAID, by_filament, public, sheet_errata
from tests.test_sheets import PLA_BASIC, SHEET, TODAY, fetches, pla_basic, sheets, snapshots, with_record


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(refresh, "READERS", {"Bambu Lab": READERS["Bambu Lab"]})
    return str(tmp_path / "catalog.db")


def test_each_whole_sheet_gives_an_erratum_of_its_kind(path: str) -> None:
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(
        db,
        [
            ("a", "https://example.test/a.pdf", TODAY, None, None, "a brochure; held back"),
            ("b", "https://example.test/b.pdf", TODAY, None, "HTTP 410", None),
            ("c", "https://example.test/c.pdf", TODAY, None, "not read: ValueError: no table", None),
            ("d", "https://example.test/d.pdf", TODAY, None, None, None),
        ],
    )
    # A check that fails keeps why its sheet was held back before: the sheet has both.
    put_sheet_checks(db, [("a", "https://example.test/a.pdf", TODAY, None, "timed out", None)])
    found = [(each.filament_id, each.erratum.kind, each.erratum.reason) for each in sheet_errata(db)]
    assert found == [
        ("a", "sheet_held_back", "a brochure; held back"),
        ("a", "not_fetched", "not fetched: timed out"),
        ("b", "not_fetched", "not fetched: HTTP 410"),
        ("c", "not_read", "not read: ValueError: no table"),
    ]
    assert {each.erratum.property for each in sheet_errata(db)} == {None}
    assert {each.erratum.source for each in sheet_errata(db)} == {"maker"}
    assert [len(errata) for errata in by_filament(sheet_errata(db)).values()] == [2, 1, 1]
    db.execute("rollback")
    db.close()


def test_a_whole_sheets_erratum_says_what_record_its_filament_keeps(path: str) -> None:
    with_record(path, pla_basic("a" * 64, 1.24))
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(db, [(PLA_BASIC[0], PLA_BASIC[1], TODAY, None, "HTTP 404", None)])
    [found] = sheet_errata(db)
    assert found.erratum.reason == f"not fetched: HTTP 404; the values read from {PLA_BASIC[1]} on 2026-11-01 are kept"
    db.execute("rollback")
    db.close()


def test_checks_of_sheets_no_filament_links_are_found_and_forgotten_and_the_rest_kept(path: str) -> None:
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(
        db,
        [
            ("f", "https://example.test/old.pdf", TODAY, None, "HTTP 404", None),
            ("f", "https://example.test/new.pdf", TODAY, None, None, None),
            ("g", "https://example.test/g.pdf", TODAY, None, "HTTP 503", None),
        ],
    )
    linked = {("f", "https://example.test/new.pdf"), ("g", "https://example.test/g.pdf")}
    # g's sheet was not reached this run, but f's and g's are the ones linked now.
    assert unlinked_checks(db, linked) == [("f", "https://example.test/old.pdf")]
    forget_checks(db, unlinked_checks(db, linked))
    assert rows(db, "select filament_id, url from sheet_checks order by filament_id") == [
        {"filament_id": "f", "url": "https://example.test/new.pdf"},
        {"filament_id": "g", "url": "https://example.test/g.pdf"},
    ]
    assert unlinked_checks(db, linked) == []
    db.execute("rollback")
    db.close()


def test_a_collect_forgets_a_sheet_its_filament_no_longer_links(path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(db, [(PLA_BASIC[0], "https://example.test/moved-away.pdf", TODAY, None, "HTTP 404", None)])
    db.execute("commit")
    db.execute("select dolt_commit('-Am', 'A check of a sheet the filament linked before')")
    db.close()
    fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    # Only the forgotten check and its erratum changed: that is committed.
    assert collect(snapshots(), "2026-12-13", path, sheets(stale_days=0)) is not None
    with read_committed(path) as committed:
        assert rows(committed.db, "select url from sheet_checks") == [{"url": PLA_BASIC[1]}]
        assert rows(committed.db, "select count(*) n from errata where kind = 'not_fetched'") == [{"n": 0}]


def test_the_source_a_whole_sheets_erratum_names_is_credited(path: str) -> None:
    with_record(path, pla_basic("a" * 64, 1.24))
    db = open_catalog(path)
    db.execute("begin")
    db.execute("delete from sheet_reads")
    db.execute("delete from sources where id = 'maker'")
    put_sheet_checks(db, [(PLA_BASIC[0], PLA_BASIC[1], TODAY, None, "HTTP 404", None)])
    tables.put_errata(db, [PLA_BASIC[0]], "Bambu Lab")
    assert rows(db, "select id from sources where id = 'maker'") == [{"id": "maker"}]
    # Crediting it again changes nothing.
    tables.put_errata(db, [PLA_BASIC[0]], "Bambu Lab")
    assert rows(db, "select count(*) n from sources where id = 'maker'") == [{"n": 1}]
    db.execute("rollback")
    db.close()


def test_a_filament_the_merge_dropped_loses_its_whole_sheets_errata_and_keeps_its_values(path: str) -> None:
    with_record(path, pla_basic("a" * 64, 1.24))
    db = open_catalog(path)
    db.execute("begin")
    columns = "filament_id, position, source, url, property, reason, kind"
    db.executemany(
        f"insert into errata ({columns}) values (?, ?, 'maker', ?, ?, ?, ?)",
        [
            ("gone", 0, "https://example.test/gone.pdf", "density", "doubted", "doubted"),
            ("gone", 1, "https://example.test/gone.pdf", None, "not fetched: HTTP 404", "not_fetched"),
        ],
    )
    db.execute("commit")
    db.execute("select dolt_commit('-Am', 'Errata of a filament the snapshot no longer lists')")
    db.close()
    # The snapshot does not list it, and no sheet check gives its failure now.
    assert collect(snapshots(), "2026-12-13", path) is not None
    with read_committed(path) as committed:
        assert rows(committed.db, "select kind from errata where filament_id = 'gone'") == [{"kind": "doubted"}]


def test_a_failures_published_words_keep_no_query_and_no_more_than_their_share() -> None:
    redirect = "HTTP 302, a redirect to <https://cdn.example.test/a.pdf?token=secret#p2>, another site; not followed"
    assert public(redirect) == "HTTP 302, a redirect to <https://cdn.example.test/a.pdf>, another site; not followed"
    assert public("the transfer broke: https://example.test/x?sig=1 timed out") == (
        "the transfer broke: https://example.test/x timed out"
    )
    long = public("not read: " + "x" * 1000)
    assert len(long) == MOST_SAID
    assert long.endswith("…")
    assert public("HTTP 404") == "HTTP 404"
    # An address of any scheme, as a refused redirect may name, loses its query too.
    assert public("a redirect to <ftp://x.test/a.pdf?k=v>") == "a redirect to <ftp://x.test/a.pdf>"
    assert public("a redirect to <HTTPS://x.test/a.pdf#t>") == "a redirect to <HTTPS://x.test/a.pdf>"


def test_a_published_failure_keeps_no_query_while_the_check_keeps_it_whole(path: str) -> None:
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(
        db, [("f", "https://example.test/f.pdf", TODAY, None, "a redirect to <https://x.test/?k=v>", None)]
    )
    [found] = sheet_errata(db)
    assert found.erratum.reason == "not fetched: a redirect to <https://x.test/>"
    assert rows(db, "select failure from sheet_checks") == [{"failure": "a redirect to <https://x.test/?k=v>"}]
    db.execute("rollback")
    db.close()
