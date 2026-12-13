"""The catalog's reference dataset: a DoltLite file, committed in the repository.

Every change to it is a Dolt commit, so its history answers what we knew and when.

Importing this module makes DoltLite the engine behind Python's ``sqlite3`` for the whole process
(on macOS by starting the process again with it loaded), so a plain SQLite file is written by
another process: see catalog.storage.plain.
"""

import doltlite  # noqa: F401  # isort: skip  (must load before sqlite3 does)

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catalog.collation import collation_key
from catalog.datasheets.record import DatasheetRecord
from catalog.jsontext import dumps, loads
from catalog.storage.schema import statements

PATH = "catalog.db"

Row = dict[str, Any]
Connection = sqlite3.Connection


def connect(path: str = PATH, *, read_only: bool = False) -> Connection:
    """A connection to a DoltLite file as it is, without the catalog's schema.

    ``read_only`` opens it so that nothing, not even a missing file, can be written.
    """
    if read_only:
        db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    else:
        db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = lambda cursor, row: {
        column[0]: value for column, value in zip(cursor.description, row, strict=True)
    }
    return db


def open_catalog(path: str = PATH) -> Connection:
    """The catalog at ``path`` for a run that writes it: made with every table if it is not there,
    ready to commit. Only ingestion (collect, scrape) opens it this way; a reader uses
    :func:`read_committed`, which never creates or changes a file.

    A catalog made before the merged tables is opened as it is: a collect run migrates it
    (catalog.storage.schema.migrate) in the commit it makes.
    """
    db = connect(path)
    try:
        created = not rows(db, "select 1 from sqlite_master where type = 'table' and name = 'brands'")
        db.execute("select dolt_config('user.name', 'filament-catalog')")
        db.execute("select dolt_config('user.email', 'filament-catalog@users.noreply.github.com')")
        if created:
            for statement in statements():
                db.execute(statement)
            commit(db, "Create the catalog")
    except BaseException:
        db.close()
        raise
    return db


@dataclass(frozen=True)
class Committed:
    """A catalog read at one Dolt commit: ``db`` sees nothing committed after ``commit``."""

    db: Connection
    commit: str


@contextmanager
def read_committed(path: str = PATH) -> Iterator[Committed]:
    """The catalog at ``path`` as its HEAD commit, for reading, closed on leaving.

    It must be there and be a Dolt catalog: a wrong path, or an empty file, is refused rather than
    read as an empty catalog. It is opened read-only, so it is never created or migrated, and read in
    one transaction, so every query sees the same commit however many are made meanwhile. Changes no
    commit holds are refused (:func:`require_clean`): they are no commit to read.
    """
    file = Path(path)
    if not file.is_file():
        raise FileNotFoundError(f"no catalog at {path}")
    if file.stat().st_size == 0:
        raise ValueError(f"{path} is an empty file, not a catalog")
    db = connect(path, read_only=True)
    try:
        # A read transaction's first read fixes what every later one sees.
        db.execute("begin")
        head = rows(db, "select commit_hash from dolt_log limit 1")
        if not head:
            raise ValueError(f"{path} has no Dolt commit to read")
        require_clean(db)
        yield Committed(db, str(head[0]["commit_hash"]))
    finally:
        db.close()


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


def put_record(db: Connection, record: DatasheetRecord) -> None:
    """Puts a filament's record from a sheet just read in place of any it had, in a transaction of its own."""
    db.execute("begin immediate")
    try:
        replace_record(db, record)
    except BaseException:
        db.execute("rollback")
        raise
    db.execute("commit")


def replace_record(db: Connection, record: DatasheetRecord) -> None:
    """Puts a filament's record in place of any it had. The caller holds the transaction; a record of a
    filament another brand's record holds is refused before anything is written."""
    for row in rows(db, "select record from sheet_reads where filament_id = ?", record["filament"]):
        held = loads(row["record"])["brand"]
        if held != record["brand"]:
            raise ValueError(f"filament {record['filament']} is {held}'s, not {record['brand']}'s")
    db.execute("delete from sheet_reads where filament_id = ?", (record["filament"],))
    db.execute(
        "insert into sheet_reads values (?, ?, ?, ?)",
        (record["filament"], record["sheet"]["sha256"], record["sheet"]["url"], dumps(record)),
    )


#: A filament's sheet as last checked: (filament id, url) to (checked on, sha256, whether it failed).
SheetChecks = dict[tuple[str, str], tuple[str, str | None, bool]]


def sheet_checks(db: Connection) -> SheetChecks:
    """When each filament's sheet was last checked, its sha256 then, and whether that check failed:
    the sheet could not be fetched or read. A record read before sheet checks were kept counts as
    checked on the day it was read, with the sha256 it was read from."""
    found: SheetChecks = {}
    for row in rows(db, "select record from sheet_reads"):
        record: DatasheetRecord = loads(row["record"])
        sheet = record["sheet"]
        found[(record["filament"], sheet["url"])] = (sheet["retrieved"], sheet["sha256"], False)
    if rows(db, "select 1 from sqlite_master where type = 'table' and name = 'sheet_checks'"):
        for row in rows(db, "select filament_id, url, checked_at, sha256, failure from sheet_checks"):
            where = (str(row["filament_id"]), str(row["url"]))
            sha = row["sha256"] or found.get(where, ("", None, False))[1]
            found[where] = (str(row["checked_at"]), None if sha is None else str(sha), row["failure"] is not None)
    return found


#: Records one sheet as checked. A check that failed keeps why the sheet was held back before.
_PUT_SHEET_CHECK = (
    "insert into sheet_checks (filament_id, url, checked_at, sha256, failure, held_back) "
    "values (?, ?, ?, ?, ?, ?) on conflict (filament_id, url) do update set "
    "checked_at = excluded.checked_at, sha256 = excluded.sha256, failure = excluded.failure, "
    "held_back = case when excluded.failure is null then excluded.held_back else sheet_checks.held_back end"
)


def _held_back_before(db: Connection) -> dict[tuple[str, str], str | None]:
    """Why each checked sheet was held back whole, by (filament id, url), before this run's checks."""
    return {
        (str(row["filament_id"]), str(row["url"])): row["held_back"]
        for row in rows(db, "select filament_id, url, held_back from sheet_checks")
    }


def put_sheet_checks(db: Connection, checks: list[tuple[str, str, str, str | None, str | None, str | None]]) -> bool:
    """Records sheets as checked: (filament id, url, checked on, sha256, why it failed, why it was held
    back whole). A check that failed keeps why the sheet was held back before: it says nothing new of
    the sheet. The caller holds the transaction. Answers whether why any sheet was held back whole
    changed: ERRATA.md lists those, so that is more than a date."""
    before = _held_back_before(db)
    changed = any(
        failure is None and held_back != before.get((filament, url))
        for filament, url, _, _, failure, held_back in checks
    )
    db.executemany(_PUT_SHEET_CHECK, checks)
    return changed


#: Tables that hold only when something was checked. A run that changes nothing else commits nothing.
CHECKED_DATES = frozenset({"checks", "sheet_checks"})


def only_dates_changed(db: Connection) -> bool:
    """Whether everything changed since the last commit is in ``CHECKED_DATES``, nothing at all included."""
    return all(row["table_name"] in CHECKED_DATES for row in rows(db, "select table_name from dolt_status"))
