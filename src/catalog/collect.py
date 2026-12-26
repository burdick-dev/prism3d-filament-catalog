"""Collects the merged catalog: fetches every open source (the Open Filament Database and
OpenPrintTag) and the makers' data sheets that are stale, merges them (ADR 0016), and writes the
result into its tables as one Dolt commit.

    catalog-collect [--ofdb all.json] [--openprinttag openprinttag.json]
                    [--save DIR] [--no-sheets] [--stale-days N] [--sheet-budget N] [--store-budget N] [today]

A source given as a file is read from it instead of fetched, whatever the file holds; ``--save``
keeps each snapshot. Each is checked against its source's shape (catalog.feeds) before it is merged.
The sheets are those the Open Filament Database snapshot links for a brand with a reader, and those
in targets/; the ones last checked ``--stale-days`` ago or more are fetched again, at most
``--sheet-budget`` of them, and read again (catalog.datasheets.refresh). Every other published record
is read again from its cached sheet with the readers and checks as they are now
(catalog.datasheets.recheck), so a changed reader or a stricter check reaches every record in the
next run, not only the sheets due; and every sheet held back whole is read again from the cache
(catalog.datasheets.refresh.reread_held), so a reader or OCR that came since reaches it as soon.
``--no-sheets`` fetches none and merges the records catalog.db has. An entry a source no longer lists
is kept and marked with the day it went missing. ERRATA.md, beside catalog.db, is written from the
catalog the run leaves (catalog.errata). A source whose snapshot drops more than a small
share of the colors it gave before is refused, and nothing is written. A run that changes nothing but
when things were checked commits nothing.
"""

from catalog.storage.dolt import (  # isort: skip  (loads DoltLite first)
    PATH,
    Connection,
    commit,
    hold_run,
    squash,
    mark_unlinked,
    only_dates_changed,
    forget_checks,
    open_catalog,
    records,
    replace_records,
    require_clean,
    rows,
    unlinked_checks,
)

import argparse
import datetime
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from catalog import errata
from catalog.datasheets import refresh
from catalog.datasheets.recheck import linked, recheck
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.targets import Snapshot as SheetSnapshot
from catalog.feeds import download, ofdb, openprinttag
from catalog.merge.build import Merged, build
from catalog.merge.discontinued import discontinued_in
from catalog.scrape import by_id, last_checks, summary, write_checked
from catalog.sources import OFDB, OPENPRINTTAG, RETIRED, SOURCES
from catalog.storage import tables
from catalog.storage.schema import migrate

#: More of a source's colors than this going missing at once is a broken snapshot, not the source's
#: own changes.
MOST_MISSING = 0.02


class Refused(Exception):
    """A snapshot that would lose too much of the catalog."""


@dataclass
class Snapshots:
    """Each open source as fetched and checked. A source that is ``None`` gives nothing this run."""

    ofdb: ofdb.Snapshot
    openprinttag: openprinttag.Snapshot | None = None

    @classmethod
    def of(cls, ofdb_raw: object, openprinttag_raw: object = None) -> Snapshots:
        """Each source as fetched or read, checked against its shape; one that is ``None`` stays ``None``."""
        return cls(ofdb.decode(ofdb_raw), None if openprinttag_raw is None else openprinttag.decode(openprinttag_raw))


@dataclass(frozen=True)
class Sheets:
    """Which makers' sheets a run checks: those ``snapshot``, the Open Filament Database as fetched,
    links, last checked ``stale_days`` ago or more, at most ``budget`` of them and ``store_budget`` of
    one brand's store pages."""

    snapshot: SheetSnapshot
    stale_days: int = refresh.STALE_DAYS
    budget: int = refresh.BUDGET
    store_budget: int = refresh.STORE_BUDGET
    #: Whether the run fetches them; one that does not (``--no-sheets``) still knows which are linked,
    #: so the checks of sheets no filament links any more are forgotten.
    fetch: bool = True


def collect(snapshots: Snapshots, today: str, path: str = PATH, sheets: Sheets | None = None) -> str | None:
    """Checks the stale ``sheets``, when given, and merges ``snapshots`` with every data sheet record into
    the catalog at ``path`` as one commit, and returns it: ``None`` when nothing but when things were
    checked would change. ERRATA.md beside the catalog is written from what it then holds. The commit
    is the catalog's only one but its creation: git keeps its history (catalog.storage.dolt.squash)."""
    with hold_run(path):
        made = _collect(snapshots, today, path, sheets)
        if made is not None:
            made = squash(path)
        errata.write(path)
        return made


def _refuse_losses(db: Connection, merged: Merged) -> None:
    """Refuses a run in which a source lists no colors, or drops more than ``MOST_MISSING`` of those it gave."""
    for source in (OFDB, OPENPRINTTAG):
        listed = merged.listed(source)
        known = tables.listed(db, source)
        gone = known - listed
        if (not listed and (known or source == OFDB)) or len(gone) > max(50, len(known) * MOST_MISSING):
            raise Refused(
                f"refusing a {SOURCES[source].name} snapshot that lists {len(listed)} colors "
                f"and drops {len(gone)} of {len(known)}"
            )


def _check_sheets(db: Connection, sheets: Sheets, today: str) -> list[refresh.Checked]:
    """Fetches the stale sheets, before any transaction: the fetches take minutes."""
    last = last_checks(db)
    every = refresh.every_target(sheets.snapshot)
    chosen = refresh.due(every, last, today, refresh.Schedule(sheets.stale_days, sheets.budget, sheets.store_budget))
    print(f"sheets: {len(chosen)} of {len(every)} due", flush=True)
    for note in refresh.settled_notes(sheets.snapshot):
        print(f"::warning::{note}", flush=True)
    held = {record["filament"]: record for record in records(db)}
    checked = refresh.check_sheets(chosen, last, by_id(sheets.snapshot), today, held=held)
    done = {refresh.key(each.target) for each in checked}
    return checked + refresh.reread_held(every, last, by_id(sheets.snapshot), held=held, skip=done)


@dataclass(frozen=True)
class _SheetWork:
    """What a run did with the sheets: those checked, every one the snapshot's filaments link
    (``None`` for a run that checks no sheets), and the other records whose reader now
    reads them otherwise, or that a check now fails, their values held back."""

    checked: list[refresh.Checked] = field(default_factory=list)
    current: set[refresh.Key] | None = None
    rechecked: list[DatasheetRecord] = field(default_factory=list)


def _sheets_of(db: Connection, sheets: Sheets | None, today: str) -> _SheetWork:
    """The sheets checked this run, every sheet the snapshot's filaments link, and every other record
    read and checked again; none of any for a run that checks no sheets."""
    if sheets is None:
        return _SheetWork()
    every = refresh.every_target(sheets.snapshot)
    current = {refresh.key(t) for t in every}
    checked = _check_sheets(db, sheets, today) if sheets.fetch else []
    read = {each.target.filament for each in checked if each.failure is None}
    others = [record for record in records(db) if record["filament"] not in read]
    return _SheetWork(checked, current, recheck(others, by_id(sheets.snapshot), sheets=linked(every)))


#: A snapshot that unlinks more than this share of the checked sheets, and more than ``MOST_UNLINKED``
#: of them, is more likely broken than right: their checks, and the failures they hold, are kept.
UNLINKED_SHARE = 0.25
MOST_UNLINKED = 10


def _known(db: Connection) -> int:
    """How many sheets have checks, counted before a run writes its own."""
    return int(rows(db, "select count(*) n from sheet_checks")[0]["n"])


def _forget(db: Connection, current: set[refresh.Key] | None, known: int, today: str) -> bool:
    """Forgets the checks of sheets no filament links any more, given every sheet linked now
    (catalog.storage.dolt.unlinked_checks) and ``known``, how many sheets had checks before this run;
    nothing for a run that checks no sheets. A snapshot that would unlink too many has their checks
    kept but marked unlinked, so they publish no erratum (catalog.storage.dolt.mark_unlinked). Answers
    whether any was forgotten, marked or no longer marked: errata go or come with them, so that is more
    than a date."""
    if not current:
        return False
    gone = unlinked_checks(db, current)
    if len(gone) > MOST_UNLINKED and len(gone) > UNLINKED_SHARE * known:
        print(f"::warning::the snapshot links none of {len(gone)} of {known} checked sheets; their checks are kept")
        return mark_unlinked(db, gone, today)
    forget_checks(db, gone)
    return mark_unlinked(db, [], today) or bool(gone)


def _record_checks(db: Connection, snapshots: Snapshots, today: str) -> None:
    """Notes today as the day each source this run fetched was checked."""
    fetched = [OFDB]
    fetched += [OPENPRINTTAG] if snapshots.openprinttag is not None else []
    db.executemany(
        "insert into checks values (?, ?) on conflict (source) do update set checked_at = excluded.checked_at",
        [(source, today) for source in fetched],
    )
    # A retired source is checked no more, so it has no day to be stale from.
    db.executemany("delete from checks where source = ?", [(source,) for source in RETIRED])


@dataclass(frozen=True)
class _Merge:
    """What one run's transaction did, and whether it changed anything but dates."""

    merged: Merged
    written: tables.Written
    refused: list[str]
    dates_only: bool
    #: Rows of each table a retired source made, removed (catalog.storage.tables.drop_retired).
    retired: dict[str, int] = field(default_factory=dict)


def _merge(db: Connection, snapshots: Snapshots, work: _SheetWork, today: str, folder: Path) -> _Merge:
    """Merges everything into the open transaction. A run that changed only when things were checked
    is rolled back: it is not committed, so a day on which nothing else changed opens no pull request.
    The next run that changes something records its own day; the sheets checked today are due again,
    and are taken in another order. With ``work.current``, every sheet the snapshot's filaments link,
    the checks of sheets no filament links any more are forgotten. The records of
    ``work.rechecked`` replace their published ones."""
    migrate(db)
    retired = tables.drop_retired(db)
    known = _known(db)
    refused, held = write_checked(db, work.checked)
    refused += [f"{work.rechecked[at]['name']}: refused: {error}" for at, error in replace_records(db, work.rechecked)]
    held |= _forget(db, work.current, known, today)
    merged = build(snapshots.ofdb, snapshots.openprinttag, records(db), tables.history(db), discontinued_in())
    _refuse_losses(db, merged)
    written = tables.write(db, merged, today)
    tables.write_color_display(db, folder, today, written)
    _record_checks(db, snapshots, today)
    dates_only = only_dates_changed(db) and not held
    if dates_only:
        db.execute("rollback")
    return _Merge(merged, written, refused, dates_only, retired)


def _report(done: _Merge) -> None:
    """What a committed run did to each table, and what the merge left aside."""
    for table, (added, changed, missing, removed) in done.written.counts.items():
        print(f"{table}: {added} added, {changed} changed, {missing} newly missing, {removed} removed")
    gone = ", ".join(f"{count} {table}" for table, count in done.retired.items() if count)
    if gone:
        print(f"rows a retired source made, removed: {gone}")
    _report_left_aside(done.merged)


def _report_left_aside(merged: Merged) -> None:
    """What the merge left aside, and the entries of discontinued.json that can go."""
    for note in merged.notes:
        print(f"::warning::{note}")
    if merged.strays:
        print(f"data sheet records for filaments the catalog lacks: {', '.join(merged.strays)}")
    if merged.moved:
        moved = ", ".join(f"{old} as {new}" for old, new in merged.moved.items())
        print(f"colors given a new id, their own naming a different color before: {moved}")
    if merged.dropped:
        print(f"colors left out, their ids taken: {', '.join(merged.dropped)}")
    if merged.unknown_materials:
        names = ", ".join(merged.unknown_materials)
        print(f"materials in no list of src/catalog/merge/filament_types, their filaments untyped: {names}")


def _collect(snapshots: Snapshots, today: str, path: str, sheets: Sheets | None) -> str | None:
    db = open_catalog(path)
    try:
        require_clean(db)
        work = _sheets_of(db, sheets, today)
        db.execute("begin")
        try:
            done = _merge(db, snapshots, work, today, Path(path).parent)
        except BaseException:
            db.execute("rollback")
            raise
        if sheets is not None:
            for line in summary(work.checked, done.refused):
                print(line)
        if done.dates_only:
            print("only when things were checked changed; nothing is committed")
            return None
        db.execute("commit")
        _report(done)
        return commit(db, f"Collect the sources on {today}")
    finally:
        db.close()


def _read(path: str) -> Any:
    """A snapshot from a file given on the command line. It is used as it is, even when empty: the
    checks then refuse it, rather than a fetch replacing it."""
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="catalog-collect", description=__doc__.split("\n\n")[0])
    parser.add_argument("today", nargs="?", default=datetime.datetime.now(datetime.UTC).date().isoformat())
    parser.add_argument("--ofdb", help="the Open Filament Database's all.json, instead of fetching it")
    parser.add_argument("--openprinttag", help="OpenPrintTag as {brands, materials, packages}, instead of fetching it")
    parser.add_argument("--save", help="a folder to keep each snapshot in")
    parser.add_argument(
        "--no-sheets", action="store_true", help="fetch no data sheets; merge the records catalog.db has"
    )
    parser.add_argument(
        "--stale-days",
        type=int,
        default=refresh.STALE_DAYS,
        help=f"fetch a sheet again once it was last checked this many days ago (default {refresh.STALE_DAYS})",
    )
    parser.add_argument(
        "--sheet-budget",
        type=int,
        default=refresh.BUDGET,
        help=f"the most sheets to fetch in one run, the longest unchecked first (default {refresh.BUDGET})",
    )
    parser.add_argument(
        "--store-budget",
        type=int,
        default=refresh.STORE_BUDGET,
        help=f"the most pages of one brand's store to fetch in one run (default {refresh.STORE_BUDGET})",
    )
    return parser


def _save(raw: dict[str, Any], folder: Path) -> None:
    """Keeps each snapshot as fetched, before the checks, so a snapshot they refuse can be looked at."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in raw.items():
        (folder / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")


def main() -> None:
    args = _parser().parse_args()
    raw: dict[str, Any] = {
        "ofdb": download.ofdb() if args.ofdb is None else _read(args.ofdb),
        "openprinttag": download.openprinttag() if args.openprinttag is None else _read(args.openprinttag),
    }
    if args.save:
        _save(raw, Path(args.save))
    snapshots = Snapshots.of(raw["ofdb"], raw["openprinttag"])
    sheets = Sheets(raw["ofdb"], args.stale_days, args.sheet_budget, args.store_budget, fetch=not args.no_sheets)
    hash = collect(snapshots, args.today, sheets=sheets)
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
