"""The errata: each held-back value a record keeps becomes a row of the published ``errata`` table,
and ERRATA.md lists them with the sheets held back whole, generated from catalog.db."""

import sys
from pathlib import Path

import pytest

from catalog import errata
from catalog.collect import collect
from catalog.datasheets import refresh
from catalog.datasheets.pdf import sha256
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import DatasheetRecord, HeldBack
from catalog.export.artifact import plain_copy
from catalog.export.errata import _anchors, _escape, _link, _reason_pattern, render
from catalog.jsontext import dumps
from catalog.storage import plain, tables
from catalog.storage.dolt import commit, connect, open_catalog, put_sheet_checks, read_committed, rows
from catalog.storage.schema import migrate
from tests.test_sheets import PLA_BASIC, SHEET, TODAY, fetches, pla_basic, sheets, snapshots, with_record

DOUBTED: HeldBack = {
    "property": "tensile_strength",
    "direction": "XY",
    "value": 25.1,
    "plus_minus": 0.5,
    "unit": "MPa",
    "source_quote": "Tensile strength (X-Y) | ISO 527 | 25.1 ± 0.5 MPa",
    "reason": "its reader doubts the sheet's word that they were printed",
    "kind": "doubted",
}
SETTING: HeldBack = {
    "property": "nozzle",
    "direction": None,
    "value": 600,
    "plus_minus": None,
    "unit": "°C",
    "source_quote": None,
    "reason": "600 is outside 60 to 550",
    "kind": "failed_check",
}
BOUND: HeldBack = {
    "property": "elongation_at_break",
    "direction": None,
    "value": None,
    "plus_minus": None,
    "unit": None,
    "source_quote": "Elongation at break > 650 %",
    "reason": "not one exact result",
    "kind": "excluded_by_rule",
}


#: ERRATA.md's end when no sheet was held back whole or failed.
NO_SHEETS = "## Sheets held back whole\n\nNone.\n\n## Sheets not fetched or read\n\nNone.\n"
#: What a held-back or failed sheet of PLA Basic says of the record it keeps.
KEPT = f"; the values read from {PLA_BASIC[1]} on 2026-11-01 are kept"


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(refresh, "READERS", {"Bambu Lab": READERS["Bambu Lab"]})
    return str(tmp_path / "catalog.db")


def held(*entries: HeldBack) -> DatasheetRecord:
    record = pla_basic("a" * 64, 1.24)
    record["held_back"] = list(entries)
    return record


def test_each_held_back_value_is_an_errata_row_and_erratamd_lists_it(path: str) -> None:
    with_record(path, held(DOUBTED, SETTING, BOUND))
    with read_committed(path) as committed:
        found = rows(committed.db, "select * from errata order by position")
    assert found[0] == {
        "filament_id": PLA_BASIC[0],
        "position": 0,
        "source": "maker",
        "url": PLA_BASIC[1],
        "property": "tensile_strength",
        "direction": "XY",
        "value": 25.1,
        "plus_minus": 0.5,
        "unit": "MPa",
        "quote": "Tensile strength (X-Y) | ISO 527 | 25.1 ± 0.5 MPa",
        "reason": "its reader doubts the sheet's word that they were printed",
        "kind": "doubted",
    }
    assert [(row["property"], row["value"], row["quote"], row["kind"]) for row in found[1:]] == [
        ("nozzle", 600, None, "failed_check"),
        ("elongation_at_break", None, "Elongation at break > 650 %", "excluded_by_rule"),
    ]
    text = (Path(path).parent / "ERRATA.md").read_text(encoding="utf-8")
    assert text == errata.made(path)
    assert "3 values held back from 1 filaments' sheets: 1 failed a check, 1 doubted by its reader, 1 excluded" in text
    assert "### Bambu Lab\n\n#### PLA Basic\n\nFrom <https://example.test/pla-basic.pdf> (`maker`)." in text
    assert (
        "| tensile\\_strength | X-Y | 25.1 ± 0.5 MPa | `doubted` | its reader doubts the sheet's word that they"
        " were printed | Tensile strength (X-Y) \\| ISO 527 \\| 25.1 ± 0.5 MPa |"
    ) in text
    assert "| nozzle | — | 600 °C | `failed_check` | 600 is outside 60 to 550 | — |" in text
    assert (
        "| elongation\\_at\\_break | — | — | `excluded_by_rule` | not one exact result"
        " | Elongation at break \\> 650 % |" in text
    )
    assert text.endswith(NO_SHEETS)


def test_a_record_read_again_replaces_its_errata_and_one_from_before_they_were_kept_has_none(path: str) -> None:
    with_record(path, held(DOUBTED, SETTING))
    db = open_catalog(path)
    db.execute("update sheet_reads set record = json_remove(record, '$.held_back')")
    commit(db, "A record read before held-back values were kept")
    db.close()
    assert collect(snapshots(), "2026-11-02", path) is not None
    with read_committed(path) as committed:
        assert rows(committed.db, "select count(*) n from errata") == [{"n": 0}]
        assert "0 values held back from 0 filaments' sheets" in render(committed.db)


def test_a_sheet_held_back_whole_is_an_erratum_saying_the_values_read_before_are_kept(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    fetches(monkeypatch, {PLA_BASIC[1]: SHEET})
    why = "no text, in its text layer or as OCR reads it; held back"
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: why)
    # Only why it was held back changed, besides the dates: that is committed, for ERRATA.md lists it.
    assert collect(snapshots(), TODAY, path, sheets(stale_days=0)) is not None
    text = (Path(path).parent / "ERRATA.md").read_text(encoding="utf-8")
    assert f"| PLA Basic | <{PLA_BASIC[1]}> | {_escape(why + KEPT)} |" in text
    assert "0 values held back from 0 filaments' sheets" in text
    assert "1 sheets held back whole, and 0 not fetched or read" in text
    with read_committed(path) as committed:
        assert rows(committed.db, "select property, value, url, reason, kind from errata") == [
            {"property": None, "value": None, "url": PLA_BASIC[1], "reason": why + KEPT, "kind": "sheet_held_back"}
        ]
        # The record and its values are kept.
        assert rows(committed.db, "select count(*) n from sheet_reads") == [{"n": 1}]
    # The same reason the next time is only a date again.
    assert collect(snapshots(), "2026-12-13", path, sheets(stale_days=0)) is None


def test_a_sheet_that_cannot_be_fetched_is_an_erratum_committed_on_its_own(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_record(path, pla_basic(sha256(SHEET), 1.24))
    fetches(monkeypatch, {PLA_BASIC[1]: "HTTP 404"})
    # Nothing else changed: the broken link alone is committed, for the errata table ships it.
    assert collect(snapshots(), TODAY, path, sheets(stale_days=0)) is not None
    text = (Path(path).parent / "ERRATA.md").read_text(encoding="utf-8")
    assert "0 sheets held back whole, and 1 not fetched or read" in text
    assert f"| PLA Basic | <{PLA_BASIC[1]}> | `not_fetched` | {_escape('not fetched: HTTP 404' + KEPT)} |" in text
    with read_committed(path) as committed:
        assert rows(committed.db, "select reason, kind from errata") == [
            {"reason": "not fetched: HTTP 404" + KEPT, "kind": "not_fetched"}
        ]


def test_a_check_that_fails_keeps_why_its_sheet_was_held_back_and_a_new_failure_is_news(path: str) -> None:
    db = open_catalog(path)
    db.execute("begin")
    assert put_sheet_checks(db, [("f", "u", "2026-12-01", None, None, "held back")])
    assert put_sheet_checks(db, [("f", "u", "2026-12-02", None, "a 404", None)])
    assert rows(db, "select held_back, failure from sheet_checks") == [{"held_back": "held back", "failure": "a 404"}]
    # Failing again is only a date, and keeps why it first failed; one cleared, or the sheet no longer
    # held back, is news.
    assert not put_sheet_checks(db, [("f", "u", "2026-12-03", None, "busy; not asked again", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "a 404"}]
    assert put_sheet_checks(db, [("f", "u", "2026-12-04", None, None, None)])
    assert not put_sheet_checks(db, [("f", "u", "2026-12-05", None, None, None)])
    # Failing another way, not fetched then not read, is news, and takes the new words.
    assert put_sheet_checks(db, [("f", "u", "2026-12-06", None, "a 503", None)])
    assert put_sheet_checks(db, [("f", "u", "2026-12-07", None, "not read: ValueError", None)])
    assert not put_sheet_checks(db, [("f", "u", "2026-12-08", None, "not read: KeyError", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "not read: ValueError"}]
    assert put_sheet_checks(db, [("f", "u", "2026-12-09", None, "a 503", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "a 503"}]
    db.execute("rollback")
    db.close()


def test_a_sheet_that_timed_out_and_is_then_gone_is_news_and_takes_the_new_words(path: str) -> None:
    db = open_catalog(path)
    db.execute("begin")
    assert put_sheet_checks(db, [("f", "u", "2026-12-01", None, "timed out", None)])
    assert put_sheet_checks(db, [("f", "u", "2026-12-02", None, "HTTP 404", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "HTTP 404"}]
    # Gone, then not answering for the moment, or gone again, is only a date: it keeps "HTTP 404".
    assert not put_sheet_checks(db, [("f", "u", "2026-12-03", None, "timed out", None)])
    assert not put_sheet_checks(db, [("f", "u", "2026-12-04", None, "HTTP 410", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "HTTP 404"}]
    db.execute("rollback")
    db.close()


def test_a_catalog_from_before_errata_gets_the_table_and_the_column(tmp_path: Path) -> None:
    path = str(tmp_path / "old.db")
    db = connect(path)
    db.execute(
        "create table sheet_checks (filament_id text not null, url text not null, checked_at text not null,"
        " sha256 text, failure text, primary key (filament_id, url))"
    )
    db.execute("select dolt_commit('-Am', 'old')")
    with read_committed(path) as committed:
        # Read as it is, ERRATA.md has nothing to list.
        text = render(committed.db)
    assert "0 values held back" in text
    assert text.endswith(NO_SHEETS)
    migrate(db)
    assert "held_back" in {row["name"] for row in rows(db, "select name from pragma_table_info('sheet_checks')")}
    assert rows(db, "select count(*) n from errata") == [{"n": 0}]
    db.close()


def test_the_published_copy_carries_the_errata(path: str) -> None:
    with_record(path, held(DOUBTED, SETTING))
    db = open_catalog(path)
    copy = str(Path(path).parent / "catalog.sqlite")
    plain_copy(db, copy)
    db.close()
    assert plain.read(copy, "select property, kind from errata order by position") == [
        ["tensile_strength", "doubted"],
        ["nozzle", "failed_check"],
    ]


def test_the_values_section_lists_no_whole_sheet(path: str) -> None:
    with_record(path, held(DOUBTED))
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(db, [(PLA_BASIC[0], PLA_BASIC[1], TODAY, None, "HTTP 404", None)])
    tables.put_errata(db, [PLA_BASIC[0]], "Bambu Lab")
    text = render(db)
    db.execute("rollback")
    db.close()
    assert "1 values held back from 1 filaments' sheets: 0 failed a check, 1 doubted by its reader" in text
    assert text.count("not fetched: HTTP 404") == 1


def run(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["catalog-errata", *args])
    errata.main()


def test_the_command_writes_erratamd_and_its_check_fails_one_that_drifted(
    path: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with_record(path, held(DOUBTED))
    out = Path(path).parent / "ERRATA.md"
    out.unlink()
    with pytest.raises(SystemExit) as missing:
        run(monkeypatch, "--check", "--catalog", path)
    assert missing.value.code == 1
    run(monkeypatch, "--catalog", path)
    assert out.read_text(encoding="utf-8") == errata.made(path)
    run(monkeypatch, "--check", "--catalog", path)
    assert "is up to date" in capsys.readouterr().out
    out.write_text(out.read_text(encoding="utf-8").replace("25.1", "26"), encoding="utf-8")
    with pytest.raises(SystemExit) as drifted:
        run(monkeypatch, "--check", "--catalog", path, "--out", str(out))
    assert drifted.value.code == 1
    assert "run `uv run catalog-errata`" in capsys.readouterr().err


def test_the_summary_counts_values_by_reason_and_maker_and_links_each_maker(path: str) -> None:
    with_record(path, held(DOUBTED, SETTING, BOUND, {**SETTING, "value": 700, "reason": "700 is outside 60 to 550"}))
    db = open_catalog(path)
    db.execute(
        "insert into sheet_checks values ('gone', 'https://example.test/gone.pdf', ?, null, null, 'held', null)",
        (TODAY,),
    )
    commit(db, "A sheet of a filament the catalog lacks")
    db.close()
    text = errata.made(path)
    summary = text.split("## Summary\n", 1)[1].split("\n## Values held back", 1)[0]
    # Alike reasons count together, most first.
    assert "| N is outside N to N | `failed_check` | 2 | 1 |\n" in summary
    assert summary.index("N is outside N to N") < summary.index("its reader doubts")
    assert "| [Bambu Lab](#bambu-lab) | 4 | 2 | 1 | 1 | 0 | 0 |" in summary
    assert "| [Filaments the catalog lacks](#filaments-the-catalog-lacks) | 0 | 0 | 0 | 0 | 1 | 0 |" in summary


def test_a_reason_pattern_stands_in_for_numbers_and_properties_but_not_units() -> None:
    assert _reason_pattern("140 is outside 150 to 500") == "N is outside N to N"
    assert (
        _reason_pattern("melt_flow_rate should be in g/10 min, not g/cm³")
        == "a property should be in g/10 min, not g/cm³"
    )
    assert _reason_pattern("a property should be in kJ/m2, not J/m") == "a property should be in kJ/m2, not J/m"


def test_anchors_are_githubs_with_a_second_of_a_name_told_apart() -> None:
    headings = ["3D Fuel", "Add-North", "PLA+ (Matte)", "3D Fuel"]
    assert _anchors(headings) == ["3d-fuel", "add-north", "pla-matte", "3d-fuel-1"]


def test_a_sheet_of_a_filament_the_catalog_lacks_is_listed_apart(path: str) -> None:
    with_record(path, pla_basic("a" * 64, 1.24))
    db = open_catalog(path)
    db.execute(
        "insert into sheet_checks values ('gone', 'https://example.test/gone.pdf', ?, null, null, 'held', null)",
        (TODAY,),
    )
    commit(db, "A sheet of a filament the catalog lacks")
    db.close()
    text = errata.made(path)
    assert "### Filaments the catalog lacks\n\n| Filament | Sheet | Why |\n|---|---|---|\n| gone |" in text


def test_a_scrape_replaces_the_errata_of_the_filaments_it_checked(path: str) -> None:
    with_record(path, held(DOUBTED))
    db = open_catalog(path)
    db.execute("begin")
    db.execute("update sheet_reads set record = ?", (dumps(held(SETTING)),))
    put_sheet_checks(db, [(PLA_BASIC[0], PLA_BASIC[1], TODAY, None, "HTTP 404", None)])
    # A filament the catalog lacks has none.
    tables.put_errata(db, [PLA_BASIC[0], "elsewhere"], "Bambu Lab")
    assert rows(db, "select filament_id, position, property, kind from errata") == [
        {"filament_id": PLA_BASIC[0], "position": 0, "property": "nozzle", "kind": "failed_check"},
        {"filament_id": PLA_BASIC[0], "position": 1, "property": None, "kind": "not_fetched"},
    ]
    # Without a record, a filament checked has its whole sheets' errata alone.
    db.execute("delete from sheet_reads")
    tables.put_errata(db, [PLA_BASIC[0]], "Bambu Lab")
    assert rows(db, "select reason from errata") == [{"reason": "not fetched: HTTP 404"}]
    # A filament the catalog lists under another brand is not the scraped brand's to publish.
    db.execute("delete from errata")
    tables.put_errata(db, [PLA_BASIC[0]], "Another Maker")
    assert rows(db, "select count(*) n from errata") == [{"n": 0}]
    # A reader's name for the brand, as the merge matches it, is the catalog's: "eSUN 3D" is "eSUN".
    tables.put_errata(db, [PLA_BASIC[0]], "Bambu Lab 3D")
    assert rows(db, "select count(*) n from errata") == [{"n": 1}]
    db.execute("rollback")
    db.close()


def test_a_link_keeps_its_url_whole_in_a_table_cell() -> None:
    assert _link("https://example.test/a b|c<d>.pdf") == "<https://example.test/a%20b%7Cc%3Cd%3E.pdf>"


def test_a_catalog_of_another_name_has_a_report_of_its_own(tmp_path: Path) -> None:
    assert errata.beside(str(tmp_path / "catalog.db")) == tmp_path.resolve() / "ERRATA.md"
    assert errata.beside(str(tmp_path / "other.db")) == tmp_path.resolve() / "other.ERRATA.md"
