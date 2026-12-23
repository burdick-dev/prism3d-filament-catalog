from collections.abc import Iterator
from pathlib import Path

import pytest

from catalog.storage.dolt import (
    Connection,
    _fails_again,
    commit,
    connect,
    held_reasons,
    held_sheets,
    hold_run,
    only_dates_changed,
    open_catalog,
    put_held_sha256,
    put_record,
    put_sheet_checks,
    require_clean,
    rows,
    sheet_checks,
)
from tests.test_catalog import record


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Connection]:
    catalog = open_catalog(str(tmp_path / "catalog.db"))
    yield catalog
    catalog.close()


URL = "https://example.com/a.pdf"


def test_a_record_read_before_sheet_checks_counts_as_checked_the_day_it_was_read(db: Connection) -> None:
    put_record(db, record("1", "PLA", 1.2, "abc"))
    assert sheet_checks(db) == {("1", URL): ("2026-12-11", "abc", False)}


def test_a_sheet_check_replaces_the_day_and_keeps_the_sha_the_record_was_read_from_when_it_has_none(
    db: Connection,
) -> None:
    put_record(db, record("1", "PLA", 1.2, "abc"))
    db.execute("begin")
    put_sheet_checks(db, [("1", URL, "2026-12-14", None, "HTTP 404", None)])
    put_sheet_checks(db, [("2", "https://example.com/b.pdf", "2026-12-14", "def", None, None)])
    db.execute("commit")
    assert sheet_checks(db) == {
        ("1", URL): ("2026-12-14", "abc", True),
        ("2", "https://example.com/b.pdf"): ("2026-12-14", "def", False),
    }


def test_a_failed_check_keeps_why_the_sheet_was_held_back_and_a_good_one_replaces_it(db: Connection) -> None:
    def held() -> object:
        return rows(db, "select held_back, failure from sheet_checks")

    put_sheet_checks(db, [("1", URL, "2026-12-12", "abc", None, "an image")])
    assert held() == [{"held_back": "an image", "failure": None}]
    put_sheet_checks(db, [("1", URL, "2026-12-13", None, "HTTP 500", None)])
    assert held() == [{"held_back": "an image", "failure": "HTTP 500"}]
    put_sheet_checks(db, [("1", URL, "2026-12-14", "abc", None, None)])
    assert held() == [{"held_back": None, "failure": None}]


def test_only_a_new_day_is_not_a_change_but_anything_else_uncommitted_is(db: Connection) -> None:
    assert only_dates_changed(db)
    put_sheet_checks(db, [("1", URL, "2026-12-14", "abc", None, None)])
    assert only_dates_changed(db)
    put_record(db, record("1", "PLA", 1.2))
    assert not only_dates_changed(db)


def test_a_catalog_with_uncommitted_changes_is_refused_until_they_are_committed(db: Connection) -> None:
    require_clean(db)
    put_record(db, record("1", "PLA", 1.2))
    with pytest.raises(RuntimeError, match="uncommitted changes"):
        require_clean(db)
    assert commit(db, "read") is not None
    require_clean(db)
    assert commit(db, "nothing") is None


def test_a_run_holds_its_catalog_and_frees_it_on_leaving_even_when_it_fails(tmp_path: Path) -> None:
    path = str(tmp_path / "catalog.db")

    def failing_run() -> None:
        with hold_run(path):
            assert Path(f"{path}.run").exists()
            raise KeyError

    with pytest.raises(KeyError):
        failing_run()
    assert not Path(f"{path}.run").exists()


def test_a_sheet_that_timed_out_and_is_then_gone_is_news_and_takes_the_new_words(db: Connection) -> None:
    assert put_sheet_checks(db, [("f", "u", "2026-12-01", None, "timed out", None)])
    assert put_sheet_checks(db, [("f", "u", "2026-12-02", None, "HTTP 404", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "HTTP 404"}]
    # Gone, then not answering for the moment, or gone again, is only a date: it keeps "HTTP 404".
    assert not put_sheet_checks(db, [("f", "u", "2026-12-03", None, "timed out", None)])
    assert not put_sheet_checks(db, [("f", "u", "2026-12-04", None, "HTTP 410", None)])
    assert rows(db, "select failure from sheet_checks") == [{"failure": "HTTP 404"}]


@pytest.mark.parametrize(
    ("before", "now", "again"),
    [
        ("timed out", "a 503", True),
        ("HTTP 404", "HTTP 410", True),
        ("HTTP 404", "timed out", True),
        ("timed out", "HTTP 404", False),
        ("not read: ValueError", "not read: KeyError", True),
        ("HTTP 404", "not read: ValueError", False),
        (None, "timed out", False),
        ("timed out", None, False),
    ],
)
def test_a_failure_is_the_last_failing_again_within_its_class(before: str | None, now: str | None, again: bool) -> None:
    assert _fails_again(before, now) is again


def test_a_sheet_held_back_whole_keeps_its_bytes_apart_until_read_or_failed(db: Connection) -> None:
    put_sheet_checks(db, [("1", URL, "2026-12-14", None, None, "an image")])
    put_sheet_checks(db, [("2", "https://example.com/b.pdf", "2026-12-14", "abc", None, None)])
    assert held_sheets(db) == {("1", URL): None}
    # Keeping the bytes held back is news; keeping the same again is not.
    assert put_held_sha256(db, [("1", URL, "def"), ("2", "https://example.com/b.pdf", None)])
    assert not put_held_sha256(db, [("1", URL, "def")])
    assert held_sheets(db) == {("1", URL): "def"}
    assert held_reasons(db) == {("1", URL): "an image"}
    # A check that failed since is a failure, not a sheet held back.
    put_sheet_checks(db, [("1", URL, "2026-12-15", None, "HTTP 404", None)])
    assert held_sheets(db) == {}
    assert held_reasons(db) == {}


def test_a_catalog_not_yet_migrated_has_no_bytes_held_back(tmp_path: Path) -> None:
    old = connect(str(tmp_path / "old.db"))
    assert held_sheets(old) == {}
    old.execute(
        "create table sheet_checks (filament_id text, url text, checked_at text, sha256 text, failure text,"
        " held_back text, primary key (filament_id, url))"
    )
    old.execute("insert into sheet_checks values ('1', 'u', '2026-12-14', null, null, 'an image')")
    assert held_sheets(old) == {("1", "u"): None}
    old.close()
