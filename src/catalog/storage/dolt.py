"""The catalog's reference dataset: a DoltLite file, committed in the repository.

Every change to it is a Dolt commit, so its history answers what we knew and when.

Importing this module makes DoltLite the engine behind Python's ``sqlite3`` for the whole process
(on macOS by starting the process again with it loaded), so a plain SQLite file is written by
another process: see catalog.storage.plain.
"""

import doltlite  # noqa: F401  # isort: skip  (must load before sqlite3 does)

import hashlib
import os
import sqlite3
from collections import defaultdict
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


def squash(path: str = PATH) -> str:
    """Rewrites the catalog at ``path`` in its place as one commit, holding what its HEAD holds under
    HEAD's message (:func:`rebuild`), so the file keeps no history: git keeps every version of it.
    A run squashes after it commits, while it still holds the catalog (:func:`hold_run`). Answers
    the commit."""
    out = f"{path}.rebuilt"
    Path(out).unlink(missing_ok=True)
    _lock_of(out).unlink(missing_ok=True)
    made = rebuild(path, out)
    os.replace(out, path)
    _lock_of(out).unlink(missing_ok=True)
    return made


def rebuild(path: str, out: str) -> str:
    """Writes the catalog at ``path``, as its HEAD commit has it, to ``out``, a new file: the same rows,
    every table with its columns in the schema's order, under HEAD's message, with no commit before
    but its creation. A Dolt commit never changes the ones before it, so a file that keeps them keeps
    every version of every row, and removing rows never shrinks it. The new file must hold exactly
    the rows of the commit read (:func:`holdings`), so changes no commit holds are refused rather
    than copied; on any failure the new file is removed. Answers the commit."""
    if Path(out).exists():
        raise FileExistsError(f"{out} is there already; a rebuild writes a new file")
    with read_committed(path) as committed:
        head = rows(committed.db, "select message from dolt_log limit 1")[0]
        had = [str(row["name"]) for row in rows(committed.db, USER_TABLES)]
        before = holdings(committed.db)
    try:
        made = _copy(path, out, had, str(head["message"]))
        with read_committed(out) as after:
            if holdings(after.db) != before:
                raise RuntimeError(f"{out} holds other rows than {path}'s HEAD; is a run writing it?")
    except BaseException:
        Path(out).unlink(missing_ok=True)
        _lock_of(out).unlink(missing_ok=True)
        raise
    return made


def _copy(path: str, out: str, had: list[str], message: str) -> str:
    """Creates the catalog ``out`` and copies every table of ``path`` into it, in one transaction."""
    db = open_catalog(out)
    try:
        # The tables and columns copied are the schema's, never names read from the file rebuilt.
        tables = [str(row["name"]) for row in rows(db, USER_TABLES)]
        if had != tables:
            raise ValueError(f"{path} has tables {had}, not the schema's {tables}: migrate it first")
        db.execute("attach ? as base", (str(Path(path).resolve()),))
        copies = [
            f"insert into main.{table} ({columns}) select {columns} from base.{table};"
            for table, columns in ((table, ", ".join(sorted(_columns(db, table)))) for table in tables)
        ]
        db.executescript("\n".join(["begin;", *copies, "commit;"]))
        db.execute("detach base")
        # A catalog with no rows copies none, which leaves nothing for an ordinary commit to hold.
        made = commit(db, message)
        if made is None:
            db.execute("select dolt_commit('--allow-empty', '-m', ?)", (message,))
            made = str(rows(db, "select commit_hash from dolt_log limit 1")[0]["commit_hash"])
        return made
    finally:
        db.close()


def _lock_of(path: str) -> Path:
    """The lock DoltLite keeps beside a catalog it opened, which outlives the file."""
    return Path(path).with_name(f".{Path(path).name}-lock")


def table_rows(db: Connection) -> dict[str, dict[str, str]]:
    """Each of the catalog's tables, as each row's key to a digest of the row, its columns by name. The
    key is the row's primary key, or the whole row in a table that has none."""
    found: dict[str, dict[str, str]] = {}
    for table in [str(row["name"]) for row in rows(db, USER_TABLES)]:
        info = rows(db, "select name, pk from main.pragma_table_info(?)", table)
        names = sorted(str(column["name"]) for column in info)
        key = [str(column["name"]) for column in sorted(info, key=lambda column: column["pk"]) if column["pk"]] or names
        found[table] = {
            dumps([row[name] for name in key]): hashlib.sha256(
                dumps([row[name] for name in names]).encode()
            ).hexdigest()
            for row in rows(db, f"select {', '.join(names)} from {table}")
        }
    return found


def holdings(db: Connection) -> dict[str, str]:
    """A digest of each of the catalog's tables, from :func:`table_rows`. Two catalogs with the same
    digests hold the same rows, whatever order their columns are stored in and whatever commits led
    to them."""
    return {
        table: hashlib.sha256(dumps(sorted(found.items())).encode()).hexdigest()
        for table, found in table_rows(db).items()
    }


def _columns(db: Connection, table: str) -> set[str]:
    return {str(row["name"]) for row in rows(db, "select name from main.pragma_table_info(?)", table)}


#: Every table the catalog holds: all but SQLite's own, whose names SQLite reserves. DoltLite keeps
#: its commits outside ``sqlite_master``, so a table named for Dolt is the catalog's like any other.
USER_TABLES = (
    r"select name from sqlite_master where type = 'table' and name not like 'sqlite\_%' escape '\'"
    " order by name"
)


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
    refused = replace_records(db, [record])
    if refused:
        raise refused[0][1]


def _held_records(db: Connection, replacements: list[DatasheetRecord]) -> dict[str, list[str]]:
    """Looks up the records that may be replaced, including every prior record for a filament."""
    filaments = list(dict.fromkeys(r["filament"] for r in replacements if isinstance(r["filament"], str)))
    held: dict[str, list[str]] = defaultdict(list)
    for row in rows(
        db,
        "select filament_id, record from sheet_reads where filament_id in (select value from json_each(?)) "
        "order by filament_id, sha256",
        dumps(filaments),
    ):
        held[row["filament_id"]].append(row["record"])
    return held


_SheetRead = tuple[str, str, str, str]


def _replacement_row(record: DatasheetRecord, held: dict[str, list[str]]) -> _SheetRead:
    filament = record["filament"]
    if not isinstance(filament, str):
        raise ValueError("filament id must be text")
    for previous in held.get(filament, []):
        brand = loads(previous)["brand"]
        if brand != record["brand"]:
            raise ValueError(f"filament {filament} is {brand}'s, not {record['brand']}'s")
    return filament, record["sheet"]["sha256"], record["sheet"]["url"], dumps(record)


def replace_records(db: Connection, replacements: list[DatasheetRecord]) -> list[tuple[int, ValueError]]:
    """Checks replacements in input order, then writes the last accepted record for each filament in
    the caller's transaction. Returns refusals by input index."""
    if not replacements:
        return []
    accepted, refused = _plan_replacements(replacements, _held_records(db, replacements))
    db.executemany("delete from sheet_reads where filament_id = ?", [(filament,) for filament in accepted])
    db.executemany("insert into sheet_reads values (?, ?, ?, ?)", accepted.values())
    return refused


def _plan_replacements(
    replacements: list[DatasheetRecord], held: dict[str, list[str]]
) -> tuple[dict[str, _SheetRead], list[tuple[int, ValueError]]]:
    """Work out what the batch leaves, so later candidates see the ownership earlier ones established."""
    accepted: dict[str, _SheetRead] = {}
    refused: list[tuple[int, ValueError]] = []
    for index, record in enumerate(replacements):
        try:
            row = _replacement_row(record, held)
        except ValueError as error:
            refused.append((index, error))
        else:
            filament, _, _, encoded = row
            held[filament] = [encoded]
            accepted[filament] = row
    return accepted, refused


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


#: Each sheet whose last check held it back whole, no value read from it: (filament id, url) to the
#: sha256 of the bytes held back, ``None`` for a check made before those were kept.
HeldSheets = dict[tuple[str, str], str | None]


def held_sheets(db: Connection) -> HeldSheets:
    """Each sheet whose last check held it back whole, and the sha256 of the bytes it held back. A
    check that failed since keeps why the sheet was held back, but is a failure, not held back."""
    columns = {str(row["name"]) for row in rows(db, "select name from pragma_table_info('sheet_checks')")}
    if "held_back" not in columns:
        return {}
    # A catalog a run has not migrated yet has kept no bytes held back.
    sha = "held_sha256" if "held_sha256" in columns else "null as held_sha256"
    held = "held_back is not null and failure is null"
    found = rows(db, f"select filament_id, url, {sha} from sheet_checks where {held}")
    return {(str(row["filament_id"]), str(row["url"])): row["held_sha256"] for row in found}


def held_reasons(db: Connection) -> dict[tuple[str, str], str]:
    """Why each sheet whose last check held it back whole was (``held_sheets``)."""
    held = held_sheets(db)
    found = rows(db, "select filament_id, url, held_back from sheet_checks") if held else []
    why = {(str(row["filament_id"]), str(row["url"])): row["held_back"] for row in found}
    return {where: str(why[where]) for where in held}


def put_held_sha256(db: Connection, held: list[tuple[str, str, str | None]]) -> bool:
    """Keeps the sha256 of each sheet held back whole, ``None`` for one read since: (filament id, url,
    sha256). The caller holds the transaction and has written the checks. Answers whether any changed:
    a sheet's bytes held back are its errata's source, so that is more than a date, and a run that
    kept them commits them, rather than fetching the sheet again the next day."""
    before = {
        (str(row["filament_id"]), str(row["url"])): row["held_sha256"]
        for row in rows(db, "select filament_id, url, held_sha256 from sheet_checks")
    }
    changed = [(sha, filament, url) for filament, url, sha in held if before.get((filament, url)) != sha]
    db.executemany("update sheet_checks set held_sha256 = ? where filament_id = ? and url = ?", changed)
    return bool(changed)


def failure_kind(failure: str | None) -> str | None:
    """How a sheet's last check failed: ``not_read`` when its reader failed on it, ``not_fetched`` when
    it could not be fetched, ``None`` when it did not fail."""
    if failure is None:
        return None
    return "not_read" if failure.startswith("not read") else "not_fetched"


#: How a failure begins when the site answered that the sheet is not there, rather than not answering.
GONE = ("HTTP 404", "HTTP 410")


def failure_class(failure: str | None) -> str | None:
    """Which failures are one and the same, so a sheet failing again keeps its first words: its
    ``failure_kind``, with a sheet the site says is gone (``GONE``) apart from one that could not be
    had for now, as a timeout or a busy store. A sheet that timed out and is then answered 404 has
    news: it is gone, not slow."""
    kind = failure_kind(failure)
    return "gone" if kind == "not_fetched" and str(failure).startswith(GONE) else kind


#: A failure that, after one of the class it names, says nothing new of the sheet either.
_NOT_NEWS: dict[str | None, str] = {"gone": "not_fetched"}


def _fails_again(before: str | None, now: str | None) -> bool:
    """Whether ``now`` is ``before`` failing again (``failure_class``): one that was gone and now could
    not be had for the moment says nothing new of it either."""
    if None in (before, now):
        return False
    was = failure_class(before)
    return failure_class(now) in {was, _NOT_NEWS.get(was)}


def put_sheet_checks(db: Connection, checks: list[tuple[str, str, str, str | None, str | None, str | None]]) -> bool:
    """Records sheets as checked: (filament id, url, checked on, sha256, why it failed, why it was held
    back whole). A check that failed keeps why the sheet was held back before: it says nothing new of
    the sheet. A sheet that fails again the same way, not fetched, gone or not read (``failure_class``),
    keeps why it first failed until a check clears it: the words of a failure vary from run to run,
    as which of a busy site's sheets was asked first, and would otherwise change its erratum daily.
    The caller holds the transaction. Answers whether a sheet began or stopped failing, failed another
    way, or why one was held back whole changed: those are errata, so that is more than a date."""
    before = {
        (str(row["filament_id"]), str(row["url"])): (row["held_back"], row["failure"])
        for row in rows(db, "select filament_id, url, held_back, failure from sheet_checks")
    }

    def news(filament: str, url: str, failure: str | None, held_back: str | None) -> bool:
        held_before, failed_before = before.get((filament, url), (None, None))
        if failure is None:
            return failed_before is not None or held_back != held_before
        return not _fails_again(failed_before, failure)

    def worded(filament: str, url: str, failure: str | None) -> str | None:
        failed_before = before.get((filament, url), (None, None))[1]
        return failed_before if _fails_again(failed_before, failure) else failure

    changed = any(news(filament, url, failure, held_back) for filament, url, _, _, failure, held_back in checks)
    checks = [(f, u, at, sha, worded(f, u, failure), held) for f, u, at, sha, failure, held in checks]
    db.executemany(
        "insert into sheet_checks (filament_id, url, checked_at, sha256, failure, held_back) "
        "values (?, ?, ?, ?, ?, ?) on conflict (filament_id, url) do update set "
        "checked_at = excluded.checked_at, sha256 = excluded.sha256, "
        "failure = excluded.failure, "
        "held_back = case when excluded.failure is null then excluded.held_back else sheet_checks.held_back end, "
        "unlinked = null",
        checks,
    )
    return changed


def unlinked_checks(db: Connection, current: set[tuple[str, str]]) -> list[tuple[str, str]]:
    """The checks of sheets no filament links now, given every (filament id, url) the snapshot's
    filaments link, as one whose link moved to another sheet: their errata would name a sheet that is
    not the filament's. A check of a current sheet a run did not reach is not one."""
    return [
        (str(row["filament_id"]), str(row["url"]))
        for row in rows(db, "select filament_id, url from sheet_checks")
        if (str(row["filament_id"]), str(row["url"])) not in current
    ]


def forget_checks(db: Connection, gone: list[tuple[str, str]]) -> None:
    """Forgets the checks of ``gone``. The caller holds the transaction."""
    db.executemany("delete from sheet_checks where filament_id = ? and url = ?", gone)


def mark_unlinked(db: Connection, gone: list[tuple[str, str]], today: str) -> bool:
    """Marks the checks of ``gone`` unlinked since ``today``, or since the day they were first marked,
    and clears the mark of every other check: their sheets are linked again. A marked check keeps its
    history but publishes no erratum (catalog.storage.sheet_errata). The caller holds the transaction.
    Answers whether any mark was set or cleared: errata come or go with it, so that is more than a date."""
    marked = {
        (str(row["filament_id"]), str(row["url"]))
        for row in rows(db, "select filament_id, url from sheet_checks where unlinked is not null")
    }
    now = set(gone)
    db.executemany(
        "update sheet_checks set unlinked = ? where filament_id = ? and url = ?",
        [(today, *where) for where in sorted(now - marked)],
    )
    db.executemany("update sheet_checks set unlinked = null where filament_id = ? and url = ?", sorted(marked - now))
    return now != marked


#: Tables that hold only when something was checked. A run that changes nothing else commits nothing.
CHECKED_DATES = frozenset({"checks", "sheet_checks"})


def only_dates_changed(db: Connection) -> bool:
    """Whether everything changed since the last commit is in ``CHECKED_DATES``, nothing at all included."""
    return all(row["table_name"] in CHECKED_DATES for row in rows(db, "select table_name from dolt_status"))
