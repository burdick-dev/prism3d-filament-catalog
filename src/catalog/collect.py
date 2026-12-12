"""Collects the merged catalog: fetches every open source (the Open Filament Database, OpenPrintTag
and FilamentColors.xyz) and the makers' data sheets that are stale, merges them (ADR 0016), and
writes the result into its tables as one Dolt commit.

    catalog-collect [--ofdb all.json] [--openprinttag openprinttag.json] [--filamentcolors swatches.json]
                    [--save DIR] [--no-sheets] [--stale-days N] [--sheet-budget N] [today]

A source given as a file is read from it instead of fetched, whatever the file holds; ``--save``
keeps each snapshot. Each is checked against its source's shape (catalog.feeds) before it is merged.
The sheets are those the Open Filament Database snapshot links for a brand with a reader, and those
in targets/; the ones last checked ``--stale-days`` ago or more are fetched again, at most
``--sheet-budget`` of them, and read again when they changed (catalog.datasheets.refresh).
``--no-sheets`` fetches none and merges the records catalog.db has. An entry a source no longer lists
is kept and marked with the day it went missing. A source whose snapshot drops more than a small
share of the colors it gave before is refused, and nothing is written. A run that changes nothing but
when things were checked commits nothing.
"""

from catalog.storage.dolt import (  # isort: skip  (loads DoltLite first)
    PATH,
    Connection,
    commit,
    hold_run,
    only_dates_changed,
    open_catalog,
    records,
    require_clean,
)

import argparse
import datetime
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catalog.datasheets import refresh
from catalog.datasheets.targets import Snapshot as SheetSnapshot
from catalog.feeds import download, filamentcolors, ofdb, openprinttag
from catalog.merge.build import Merged, build
from catalog.scrape import by_id, last_checks, summary, write_checked
from catalog.sources import FILAMENTCOLORS, OFDB, OPENPRINTTAG, SOURCES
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
    filamentcolors: filamentcolors.Snapshot | None = None

    @classmethod
    def of(cls, ofdb_raw: object, openprinttag_raw: object = None, filamentcolors_raw: object = None) -> Snapshots:
        """Each source as fetched or read, checked against its shape; one that is ``None`` stays ``None``."""
        return cls(
            ofdb.decode(ofdb_raw),
            None if openprinttag_raw is None else openprinttag.decode(openprinttag_raw),
            None if filamentcolors_raw is None else filamentcolors.decode(filamentcolors_raw),
        )


@dataclass(frozen=True)
class Sheets:
    """Which makers' sheets a run checks: those ``snapshot``, the Open Filament Database as fetched,
    links, last checked ``stale_days`` ago or more, at most ``budget`` of them."""

    snapshot: SheetSnapshot
    stale_days: int = refresh.STALE_DAYS
    budget: int = refresh.BUDGET


def collect(snapshots: Snapshots, today: str, path: str = PATH, sheets: Sheets | None = None) -> str | None:
    """Checks the stale ``sheets``, when given, and merges ``snapshots`` with every data sheet record into
    the catalog at ``path`` as one commit, and returns it: ``None`` when nothing but when things were
    checked would change."""
    with hold_run(path):
        return _collect(snapshots, today, path, sheets)


def _refuse_losses(db: Connection, merged: Merged) -> None:
    """Refuses a run in which a source lists no colors, or drops more than ``MOST_MISSING`` of those it gave."""
    for source in (OFDB, OPENPRINTTAG, FILAMENTCOLORS):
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
    chosen = refresh.due(every, last, today, sheets.stale_days, sheets.budget)
    print(f"sheets: {len(chosen)} of {len(every)} due", flush=True)
    return refresh.check_sheets(chosen, last, by_id(sheets.snapshot), today)


def _collect(snapshots: Snapshots, today: str, path: str, sheets: Sheets | None) -> str | None:
    db = open_catalog(path)
    try:
        require_clean(db)
        checked = [] if sheets is None else _check_sheets(db, sheets, today)
        db.execute("begin")
        try:
            migrate(db)
            refused = write_checked(db, checked)
            merged = build(
                snapshots.ofdb, snapshots.openprinttag, snapshots.filamentcolors, records(db), tables.history(db)
            )
            _refuse_losses(db, merged)
            written = tables.write(db, merged, today)
            fetched = [OFDB]
            fetched += [OPENPRINTTAG] if snapshots.openprinttag is not None else []
            fetched += [FILAMENTCOLORS] if snapshots.filamentcolors is not None else []
            db.executemany(
                "insert into checks values (?, ?) on conflict (source) do update set checked_at = excluded.checked_at",
                [(source, today) for source in fetched],
            )
            dates_only = only_dates_changed(db)
            if dates_only:
                # Not committed, so a day on which nothing else changed opens no pull request. The
                # next run that changes something records its own day; the sheets checked today
                # are due again, and are taken in another order.
                db.execute("rollback")
        except BaseException:
            db.execute("rollback")
            raise
        if sheets is not None:
            for line in summary(checked, refused):
                print(line)
        if dates_only:
            print("only when things were checked changed; nothing is committed")
            return None
        db.execute("commit")
        for table, (added, changed, missing, removed) in written.counts.items():
            print(f"{table}: {added} added, {changed} changed, {missing} newly missing, {removed} removed")
        if merged.strays:
            print(f"data sheet records for filaments the catalog lacks: {', '.join(merged.strays)}")
        if merged.moved:
            moved = ", ".join(f"{old} as {new}" for old, new in merged.moved.items())
            print(f"colors given a new id, their own naming a different color before: {moved}")
        if merged.dropped:
            print(f"colors left out, their ids taken: {', '.join(merged.dropped)}")
        return commit(db, f"Collect the sources on {today}")
    finally:
        db.close()


def _read(path: str) -> Any:
    """A snapshot from a file given on the command line. It is used as it is, even when empty: the
    checks then refuse it, rather than a fetch replacing it."""
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-collect", description=__doc__.split("\n\n")[0])
    parser.add_argument("today", nargs="?", default=datetime.datetime.now(datetime.UTC).date().isoformat())
    parser.add_argument("--ofdb", help="the Open Filament Database's all.json, instead of fetching it")
    parser.add_argument("--openprinttag", help="OpenPrintTag as {brands, materials, packages}, instead of fetching it")
    parser.add_argument("--filamentcolors", help="FilamentColors.xyz as {swatches}, instead of fetching it")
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
    args = parser.parse_args()
    raw: dict[str, Any] = {
        "ofdb": download.ofdb() if args.ofdb is None else _read(args.ofdb),
        "openprinttag": download.openprinttag() if args.openprinttag is None else _read(args.openprinttag),
        "filamentcolors": download.filamentcolors() if args.filamentcolors is None else _read(args.filamentcolors),
    }
    # Kept as fetched, before the checks, so a snapshot they refuse can be looked at.
    if args.save:
        folder = Path(args.save)
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in raw.items():
            (folder / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    snapshots = Snapshots.of(raw["ofdb"], raw["openprinttag"], raw["filamentcolors"])
    sheets = None if args.no_sheets else Sheets(raw["ofdb"], args.stale_days, args.sheet_budget)
    hash = collect(snapshots, args.today, sheets=sheets)
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
