"""Rebuilding catalog.db as one commit, and the guard passing a rebuild that holds main's rows."""

from contextlib import closing
from pathlib import Path

import pytest

from catalog import rebuild as rebuilding
from catalog.storage import dolt
from catalog.storage.compare import guard
from catalog.storage.dolt import commit, holdings, open_catalog, read_committed, rebuild, rows
from tests.test_catalog import VARIANTS, collect_ofdb, ofdb


@pytest.fixture
def path(tmp_path: Path) -> str:
    """A catalog with history: a collect, which leaves one commit, and a commit made to it by hand."""
    path = str(tmp_path / "catalog.db")
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    with closing(open_catalog(path)) as db:
        db.execute("update colors set name = 'Renamed' where id = 'c5'")
        commit(db, "A change made by hand")
    return path


def copy(path: str, to: Path) -> str:
    to.write_bytes(Path(path).read_bytes())
    return str(to)


def test_a_rebuild_holds_the_same_rows_without_the_commits_before(path: str, tmp_path: Path) -> None:
    out = str(tmp_path / "rebuilt.db")
    made = rebuild(path, out)
    with read_committed(path) as before, read_committed(out) as after:
        assert holdings(after.db) == holdings(before.db)
        assert after.commit == made
        assert rows(after.db, "select message from dolt_log limit 1") == [{"message": "A change made by hand"}]
        assert len(rows(after.db, "select 1 from dolt_log")) == 3  # Dolt's own, its creation and the rebuild
        assert len(rows(before.db, "select 1 from dolt_log")) > 3
    assert Path(out).stat().st_size < Path(path).stat().st_size


def test_the_guard_passes_a_rebuild_of_its_base_as_no_change(path: str, tmp_path: Path) -> None:
    base = copy(path, tmp_path / "base.db")
    rebuilding.rebuild_in_place(path)
    status, summary = guard(base, path)
    assert status == 0
    assert summary.endswith("|---|---|---|---|\n\nAll guards pass.\n")


def test_a_rebuild_writes_only_a_new_file_of_a_catalog_with_the_schemas_tables(path: str, tmp_path: Path) -> None:
    taken = tmp_path / "taken.db"
    taken.write_bytes(b"")
    with pytest.raises(FileExistsError, match="a rebuild writes a new file"):
        rebuild(path, str(taken))
    with closing(open_catalog(path)) as db:
        db.execute("drop table retired_ids")
        commit(db, "An older catalog, without a table")
    with pytest.raises(ValueError, match="migrate it first"):
        rebuild(path, str(tmp_path / "rebuilt.db"))
    assert not (tmp_path / "rebuilt.db").exists()
    assert not (tmp_path / ".rebuilt.db-lock").exists()


def test_a_table_outside_the_schema_is_refused_whatever_its_name(path: str, tmp_path: Path) -> None:
    with closing(open_catalog(path)) as db:
        db.execute("create table doltbackup (id text primary key)")
        commit(db, "A table someone added")
    with pytest.raises(ValueError, match="doltbackup"):
        rebuild(path, str(tmp_path / "rebuilt.db"))


def test_a_catalog_with_no_rows_is_rebuilt_under_its_message(tmp_path: Path) -> None:
    empty = str(tmp_path / "empty.db")
    open_catalog(empty).close()
    out = str(tmp_path / "rebuilt.db")
    made = rebuild(empty, out)
    with read_committed(out) as after:
        assert after.commit == made
        assert rows(after.db, "select message from dolt_log limit 1") == [{"message": "Create the catalog"}]


def test_a_catalog_with_changes_no_commit_holds_is_not_rebuilt(path: str, tmp_path: Path) -> None:
    with closing(open_catalog(path)) as db:
        db.execute("update colors set name = 'Uncommitted' where id = 'c5'")
    with pytest.raises(RuntimeError, match="uncommitted changes"):
        rebuild(path, str(tmp_path / "rebuilt.db"))
    assert not (tmp_path / "rebuilt.db").exists()


def test_a_rebuild_that_holds_other_rows_replaces_nothing(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = Path(path).read_bytes()
    digests = iter([{"colors": "a"}, {"colors": "b"}])
    monkeypatch.setattr(dolt, "holdings", lambda db: next(digests))
    with pytest.raises(RuntimeError, match="holds other rows than"):
        rebuilding.rebuild_in_place(path)
    assert Path(path).read_bytes() == before
    assert not Path(f"{path}.run").exists()
    assert not Path(f"{path}.rebuilt").exists()
    assert not (Path(path).parent / ".catalog.db.rebuilt-lock").exists()


def test_catalog_rebuild_rebuilds_the_catalog_it_is_given_and_says_how_much_smaller(
    path: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["catalog-rebuild", path])
    rebuilding.main()
    out = capsys.readouterr().out
    assert out.startswith(f"rebuilt {path}: ")
    assert out.endswith(" MB after\n")
    assert not Path(f"{path}.rebuilt").exists()
    assert not (Path(path).parent / ".catalog.db.rebuilt-lock").exists()
    with read_committed(path) as committed:
        assert len(rows(committed.db, "select 1 from dolt_log")) == 3
