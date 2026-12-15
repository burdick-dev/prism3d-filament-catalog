"""Bringing an older catalog.db to the tables it has now."""

import sqlite3
from collections.abc import Iterator

import pytest

from catalog.storage.schema import BY_NAME, DROPPED_COLUMNS, OTHER_COLUMNS, _migrate_table, _other_columns, migrate


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    yield db
    db.close()


def columns(db: sqlite3.Connection, table: str) -> list[str]:
    return [str(row["name"]) for row in db.execute("select name from pragma_table_info(?)", (table,))]


def test_a_table_from_before_the_merge_gets_its_columns_and_names_the_ofdb_its_origin(db: sqlite3.Connection) -> None:
    db.execute("create table brands (id text primary key, name text not null, missing_from_ofdb_since text)")
    db.execute("insert into brands values ('acme', 'Acme', '2026-01-01')")
    _migrate_table(db, BY_NAME["brands"])
    assert set(columns(db, "brands")) == {name for name, _ in BY_NAME["brands"].columns}
    row = db.execute("select origin, missing_since from brands").fetchone()
    assert (row["origin"], row["missing_since"]) == ("ofdb", "2026-01-01")
    _migrate_table(db, BY_NAME["brands"])  # nothing to do the second time
    assert set(columns(db, "brands")) == {name for name, _ in BY_NAME["brands"].columns}


def test_a_table_the_catalog_lacks_is_left_to_be_created(db: sqlite3.Connection) -> None:
    _migrate_table(db, BY_NAME["brands"])
    assert columns(db, "brands") == []


def test_other_columns_are_added_and_dropped_ones_go(db: sqlite3.Connection) -> None:
    migrate(db)
    for table, column in DROPPED_COLUMNS:
        db.execute(f"alter table {table} add column {column} text")
    for table, column, _ in OTHER_COLUMNS:
        db.execute(f"alter table {table} drop column {column}")
    _other_columns(db)
    for table, column in DROPPED_COLUMNS:
        assert column not in columns(db, table)
    for table, column, _ in OTHER_COLUMNS:
        assert column in columns(db, table)
