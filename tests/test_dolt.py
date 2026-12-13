from collections.abc import Iterator
from pathlib import Path

import pytest

from catalog.storage.dolt import (
    Connection,
    commit,
    hold_run,
    only_dates_changed,
    open_catalog,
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
