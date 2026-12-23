from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from catalog import scrape as scraper
from catalog.datasheets import refresh
from catalog.datasheets.refresh import UNCHANGED, Checked
from catalog.datasheets.targets import Target
from catalog.scrape import scrape_brand
from catalog.storage.dolt import commit, open_catalog, put_record, records, rows
from tests.test_catalog import path, record  # noqa: F401

TARGET = Target("1", "Bambu Lab", "PLA", "PLA", "https://example.com/a.pdf")


def checked(note: str, *, read: bool = False, failure: str | None = None, held_back: str | None = None) -> Checked:
    new = record("1", "PLA", 1.24) if read else None
    return Checked(TARGET, "2026-12-14", "ab", new, note, failure, held_back)


def test_the_summary_counts_each_kind_of_check_and_lists_the_refused_and_the_failed() -> None:
    every = [
        checked(UNCHANGED),
        checked("read", read=True),
        checked("read", read=True),
        checked("held", held_back="an image"),
        checked("failed", failure="HTTP 404"),
    ]
    assert scraper.summary(every, ["Bambu Lab PLA: refused: another brand's"]) == [
        "sheets: 5 checked, 1 unchanged, 1 read again, 1 held back, 1 refused, 1 failed",
        "Bambu Lab PLA: refused: another brand's",
        "failed: Bambu Lab PLA <https://example.com/a.pdf>: HTTP 404",
    ]


def test_a_record_for_a_filament_another_brand_holds_is_refused_and_the_rest_is_written(path: str) -> None:  # noqa: F811
    db = open_catalog(path)
    put_record(db, {**record("1", "PLA", 1.2), "brand": "Fiberlogy"})
    commit(db, "read")
    new = replace(TARGET, filament="2", name="ABS")
    other_brand = replace(new, brand="Fiberlogy")
    first = checked("read", read=True)
    statements: list[str] = []
    db.execute("begin")
    db.set_trace_callback(statements.append)
    refused, held = scraper.write_checked(
        db,
        [
            first,
            replace(first, target=new, record=record("2", "ABS", 1.0)),
            replace(first, target=other_brand, record={**record("2", "ABS", 1.1), "brand": "Fiberlogy"}),
            replace(first, target=new, record=record("2", "ABS", 1.05, "1")),
        ],
    )
    db.set_trace_callback(None)
    db.execute("commit")
    assert [(r["brand"], r["density"]) for r in records(db)] == [("Bambu Lab", 1.05), ("Fiberlogy", 1.2)]
    assert refused == [
        "Bambu Lab PLA: refused: filament 1 is Fiberlogy's, not Bambu Lab's",
        "Fiberlogy ABS: refused: filament 2 is Bambu Lab's, not Fiberlogy's",
    ]
    assert held is False
    assert len(rows(db, "select * from sheet_checks")) == 2
    reads = [sql for sql in statements if sql.lower().startswith("select") and "sheet_reads" in sql.lower()]
    assert len(reads) == 1
    assert sum(sql.lower().startswith("delete from sheet_reads") for sql in statements) == 1
    assert sum(sql.lower().startswith("insert into sheet_reads") for sql in statements) == 1
    db.close()


def test_the_bytes_a_sheet_was_held_back_for_are_kept_and_count_as_news_once(path: str) -> None:  # noqa: F811
    db = open_catalog(path)
    held = replace(checked("held", held_back="an image"), held_sha256="cd")
    for expected in (True, False):
        db.execute("begin")
        _, news = scraper.write_checked(db, [held])
        db.execute("commit")
        assert news is expected
    # A check that failed keeps the bytes it held back before.
    db.execute("begin")
    _, news = scraper.write_checked(db, [replace(held, failure="HTTP 404", held_sha256=None)])
    db.execute("commit")
    assert rows(db, "select held_sha256 from sheet_checks") == [{"held_sha256": "cd"}]
    db.close()


def test_a_numeric_filament_id_cannot_replace_a_text_id(path: str) -> None:  # noqa: F811
    db = open_catalog(path)
    put_record(db, {**record("1", "PLA", 1.2), "brand": "Fiberlogy"})
    incoming = record("1", "PLA", 1.24)
    incoming["filament"] = 1  # type: ignore[typeddict-item]  # An unvalidated snapshot ID.
    db.execute("begin")
    refused, _ = scraper.write_checked(db, [replace(checked("read"), record=incoming)])
    db.execute("commit")
    assert refused == ["Bambu Lab PLA: refused: filament id must be text"]
    assert [(r["brand"], r["density"]) for r in records(db)] == [("Fiberlogy", 1.2)]
    db.close()


def test_a_record_that_cannot_be_serialized_leaves_its_predecessor_intact(path: str) -> None:  # noqa: F811
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    db.execute("begin")
    refused, _ = scraper.write_checked(db, [replace(checked("read"), record=record("1", "PLA", float("nan")))])
    db.execute("commit")
    assert len(refused) == 1
    assert "not JSON compliant" in refused[0]
    assert [r["density"] for r in records(db)] == [1.2]
    db.close()


def test_a_scrape_leaves_the_catalog_one_commit_under_its_message(
    path: str,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(scraper, "brand_targets", lambda *_: [TARGET])
    monkeypatch.setattr(refresh, "fetch_sheet", lambda *_, **__: b"sheet")
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: record("1", "PLA", 1.24))
    monkeypatch.setattr(scraper, "_today", lambda: "2026-12-14")
    with closing(open_catalog(path)) as db:
        db.execute("insert into checks (source, checked_at) values ('ofdb', '2026-12-13')")
        assert commit(db, "An earlier commit") is not None
    head = scrape_brand({"filaments": []}, "Bambu Lab", path)  # type: ignore[typeddict-item]
    with closing(open_catalog(path)) as db:
        log = rows(db, "select commit_hash, message from dolt_log")
    assert log[0] == {"commit_hash": head, "message": "Read Bambu Lab's data sheets on 2026-12-14"}
    assert len(log) == 3  # Dolt's own, the catalog's creation, and the scrape


def test_a_second_scrape_that_changes_only_the_day_commits_nothing_but_still_reports(
    path: str,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(scraper, "brand_targets", lambda *_: [TARGET])
    monkeypatch.setattr(refresh, "fetch_sheet", lambda *_, **__: b"sheet")
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: record("1", "PLA", 1.24))
    monkeypatch.setattr(scraper, "_today", lambda: "2026-12-14")
    assert scraper.scrape_brand({"filaments": []}, "Bambu Lab", path) is not None  # type: ignore[typeddict-item]
    capsys.readouterr()
    monkeypatch.setattr(scraper, "_today", lambda: "2026-12-20")
    assert scraper.scrape_brand({"filaments": []}, "Bambu Lab", path) is None  # type: ignore[typeddict-item]
    assert "sheets: 1 checked, 1 unchanged" in capsys.readouterr().out
    db = open_catalog(path)
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()


def test_a_failure_while_writing_rolls_the_transaction_back_and_is_raised(
    path: str,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    commit(db, "read")

    def broken(*_: object) -> None:
        raise RuntimeError("the write broke")

    monkeypatch.setattr(scraper, "write_checked", broken)
    with pytest.raises(RuntimeError, match="the write broke"):
        scraper._write(db, [checked("read", read=True)])
    assert not db.in_transaction
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()
