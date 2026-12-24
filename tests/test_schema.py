"""Bringing an older catalog.db to the tables it has now."""

import sqlite3
from collections.abc import Iterator

import pytest

from catalog.storage.schema import (
    BY_NAME,
    DROPPED_COLUMNS,
    OTHER_COLUMNS,
    Table,
    _migrate_table,
    _other_columns,
    migrate,
)
from catalog.storage.sql import select_columns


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
    db.execute("alter table colors add column measured_hex text")
    db.execute("alter table sheet_checks drop column held_back")
    _other_columns(db)
    assert "measured_hex" not in columns(db, "colors")
    assert "held_back" in columns(db, "sheet_checks")
    assert ("colors", "measured_hex") in DROPPED_COLUMNS
    assert ("sheet_checks", "held_back", "text") in OTHER_COLUMNS


def test_a_column_that_may_now_be_null_is_loosened_and_its_rows_kept(db: sqlite3.Connection) -> None:
    db.execute(
        "create table measurements (filament_id text not null, position integer not null, property text not null,"
        " direction text, value real not null, plus_minus real, unit text not null, standard text,"
        " source text not null, primary key (filament_id, position))"
    )
    db.execute("insert into measurements values ('pla', 0, 'tensile_strength', 'XY', 50, 2, 'MPa', 'ISO 527', 'maker')")
    _migrate_table(db, BY_NAME["measurements"])
    assert set(columns(db, "measurements")) == {name for name, _ in BY_NAME["measurements"].columns}
    row = db.execute("select value, plus_minus, approximate, made from measurements").fetchone()
    assert tuple(row) == (50, 2, 0, None)
    db.execute(
        "insert into measurements (filament_id, position, property, unit, source, value, low) values"
        " ('pla', 1, 'melting_temperature', '°C', 'maker', null, 150)"
    )
    assert "measurements_before" not in {str(row[0]) for row in db.execute("select name from sqlite_master")}


def test_generated_names_are_identifiers_and_missing_columns_fail(db: sqlite3.Connection) -> None:
    table = Table("order", [("select", "text not null")], ["select"], kept=False)
    db.execute(table.create())
    db.execute('insert into "order" values (?)', ("fixture",))
    assert tuple(db.execute(select_columns("order", ["select"])).fetchone()) == ("fixture",)
    with pytest.raises(sqlite3.OperationalError, match="unknown_column"):
        db.execute(select_columns("order", ["unknown_column"]))
    with pytest.raises(ValueError, match="invalid catalog SQL identifier"):
        select_columns("order", ["display name"])


def test_migration_refuses_a_column_declaration_outside_the_catalog_schema(db: sqlite3.Connection) -> None:
    db.execute("create table brands (id text primary key)")
    unsupported = Table("brands", [("id", "text"), ("label", "varchar")], ["id"], kept=False)
    with pytest.raises(ValueError, match="invalid catalog SQL column declaration"):
        _migrate_table(db, unsupported)
    assert columns(db, "brands") == ["id"]
