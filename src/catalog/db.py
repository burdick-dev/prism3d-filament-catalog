"""The catalog's reference dataset: a DoltLite file, committed in the repository.

Every change to it is a Dolt commit, so its history answers what we knew and when.

Importing this module makes DoltLite the engine behind Python's ``sqlite3`` for the whole process
(on macOS by starting the process again with it loaded), so a plain SQLite file is written by
another process: see catalog.plain.
"""

import doltlite  # noqa: F401  # isort: skip  (must load before sqlite3 does)

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from catalog.record import DatasheetRecord
from catalog.targets import collation_key

PATH = "catalog.db"

SCHEMA = """
create table if not exists brands (id text primary key, name text not null);
create table if not exists filaments (
  id text primary key, brand_id text not null, name text not null, material text);
create table if not exists colors (
  id text primary key, filament_id text not null, name text, hex text,
  -- The day a source stopped listing this color. It stays in the catalog.
  missing_from_ofdb_since text);
create table if not exists sheet_reads (
  filament_id text not null, sha256 text not null, url text not null, record text not null,
  primary key (filament_id, sha256));
-- When each source was last checked, so a run can tell what is stale.
create table if not exists checks (source text primary key, checked_at text not null);
"""

Row = dict[str, Any]
Connection = sqlite3.Connection


def connect(path: str = PATH) -> Connection:
    """A connection to a DoltLite file as it is, without the catalog's schema."""
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = lambda cursor, row: {
        column[0]: value for column, value in zip(cursor.description, row, strict=True)
    }
    return db


def open_catalog(path: str = PATH) -> Connection:
    """The catalog at ``path``, made if it is not there, ready to commit."""
    db = connect(path)
    created = not rows(db, "select 1 from sqlite_master where type = 'table' and name = 'brands'")
    db.executescript(SCHEMA)
    db.execute("select dolt_config('user.name', 'filament-catalog')")
    db.execute("select dolt_config('user.email', 'filament-catalog@users.noreply.github.com')")
    if created:
        commit(db, "Create the catalog")
    return db


def open_existing(path: str = PATH) -> Connection:
    """The catalog at ``path`` for reading: it must already be there, so a wrong path is not an empty catalog."""
    if not Path(path).exists():
        raise FileNotFoundError(f"no catalog at {path}")
    return open_catalog(path)


@contextmanager
def hold_run(path: str = PATH) -> Iterator[None]:
    """Holds the catalog at ``path`` for one run that writes it, from its clean check through its Dolt
    commit, so two runs cannot commit each other's changes."""
    lock = f"{path}.run"
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        raise RuntimeError(f"another run holds {lock}; delete it only when no run is going") from None
    try:
        yield
    finally:
        Path(lock).unlink(missing_ok=True)


def require_clean(db: Connection) -> None:
    """Refuses a catalog with changes no Dolt commit holds: a run must not adopt or publish another run's work."""
    pending = rows(db, "select * from dolt_status")
    if pending:
        raise RuntimeError(
            f"catalog.db has uncommitted changes ({len(pending)}); "
            "commit them, or discard them with select dolt_reset('--hard')"
        )


def commit(db: Connection, message: str) -> str | None:
    """Commits everything changed, and returns the commit, or ``None`` when nothing changed."""
    if not rows(db, "select * from dolt_status"):
        return None
    db.execute("select dolt_add('-A')")
    db.execute("select dolt_commit('-m', ?)", (message,))
    db.execute("vacuum")
    return str(rows(db, "select commit_hash from dolt_log limit 1")[0]["commit_hash"])


def rows(db: Connection, sql: str, *args: str | float | None) -> list[Row]:
    """The rows a query returns, as dicts keyed by column."""
    return list(db.execute(sql, args).fetchall())


def records(db: Connection) -> list[DatasheetRecord]:
    """Every data sheet record, one per filament, ordered by name."""
    found: list[DatasheetRecord] = [loads(row["record"]) for row in rows(db, "select record from sheet_reads")]
    seen: set[str] = set()
    for record in found:
        if record["filament"] in seen:
            raise ValueError(f"more than one record for filament {record['filament']}")
        seen.add(record["filament"])
    return sorted(found, key=lambda record: (collation_key(record["name"]), record["filament"]))


def dumps(value: object) -> str:
    """JSON as JavaScript's JSON.stringify writes it: no spaces, and other scripts as themselves.

    A number that is not finite is refused: JSON has none.
    """
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _not_json(token: str) -> object:
    raise ValueError(f"{token} is not a JSON number")


def loads(text: str) -> Any:
    """Strict JSON: NaN and Infinity, which Python would otherwise accept, are refused."""
    return json.loads(text, parse_constant=_not_json)


def put_record(db: Connection, record: DatasheetRecord) -> None:
    """Puts a filament's record from a sheet just read in place of any it had."""
    db.execute("begin immediate")
    try:
        for row in rows(db, "select record from sheet_reads where filament_id = ?", record["filament"]):
            held = loads(row["record"])["brand"]
            if held != record["brand"]:
                raise ValueError(f"filament {record['filament']} is {held}'s, not {record['brand']}'s")
        db.execute("delete from sheet_reads where filament_id = ?", (record["filament"],))
        db.execute(
            "insert into sheet_reads values (?, ?, ?, ?)",
            (record["filament"], record["sheet"]["sha256"], record["sheet"]["url"], dumps(record)),
        )
    except BaseException:
        db.execute("rollback")
        raise
    db.execute("commit")
