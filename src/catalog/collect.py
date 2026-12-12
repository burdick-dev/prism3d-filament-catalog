"""Collects the merged catalog: fetches every open source (the Open Filament Database, OpenPrintTag
and FilamentColors.xyz), merges them with the data sheet records already in catalog.db (ADR 0016),
and writes the result into its tables as one Dolt commit.

    catalog-collect [--ofdb all.json] [--openprinttag openprinttag.json] [--filamentcolors swatches.json]
                    [--save DIR] [today]

A source given as a file is read from it instead of fetched, whatever the file holds; ``--save``
keeps each snapshot. Each is checked against its source's shape (catalog.feeds) before it is merged.
An entry a source no longer lists is kept and marked with the day it went missing. A source whose
snapshot drops more than a small share of the colors it gave before is refused, and nothing is
written.
"""

from catalog.storage.dolt import PATH, Connection, commit, hold_run, open_catalog, records, require_clean  # isort: skip  (loads DoltLite first)

import argparse
import datetime
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catalog.feeds import download, filamentcolors, ofdb, openprinttag
from catalog.merge.build import Merged, build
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


def collect(snapshots: Snapshots, today: str, path: str = PATH) -> str | None:
    """Merges ``snapshots`` into the catalog at ``path`` as one commit, and returns it."""
    with hold_run(path):
        return _collect(snapshots, today, path)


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


def _collect(snapshots: Snapshots, today: str, path: str) -> str | None:
    db = open_catalog(path)
    try:
        require_clean(db)
        db.execute("begin")
        try:
            migrate(db)
            merged = build(
                snapshots.ofdb, snapshots.openprinttag, snapshots.filamentcolors, records(db), tables.history(db)
            )
            _refuse_losses(db, merged)
            written = tables.write(db, merged, today)
            checked = [OFDB]
            checked += [OPENPRINTTAG] if snapshots.openprinttag is not None else []
            checked += [FILAMENTCOLORS] if snapshots.filamentcolors is not None else []
            db.executemany(
                "insert into checks values (?, ?) on conflict (source) do update set checked_at = excluded.checked_at",
                [(source, today) for source in checked],
            )
        except BaseException:
            db.execute("rollback")
            raise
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
    args = parser.parse_args()
    raw = {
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
    hash = collect(snapshots, args.today)
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
