"""Drops our own entries the Open Filament Database has caught up with.

    catalog-tidy [--ofdb all.json]

A sheet in targets/ goes once the database links the same one for the filament, and a filament in
discontinued.json once the database marks it. Neither changes what the catalog reads: a run that would
change a sheet some filament is read from stops, and writes nothing. An entry whose filament the
database no longer lists stays, for a person to look at; collect warns of it.

Prints what it dropped as a Markdown table, and nothing when there was nothing to drop.
"""

import argparse
import json
from pathlib import Path
from typing import cast

from catalog.datasheets.readers import READERS
from catalog.datasheets.refresh import every_target
from catalog.datasheets.targets import FOUND, Snapshot, found_for, settled, slug
from catalog.feeds import download, ofdb
from catalog.merge.discontinued import DISCONTINUED, discontinued_in


class Changed(Exception):
    """Dropping the entries would change which sheets are read."""


def _write(path: Path, entries: object) -> None:
    path.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def tidy(snapshot: ofdb.Snapshot) -> dict[str, tuple[int, int]]:
    """Drops what ``snapshot`` has too. Answers each file changed, with how many entries went and how
    many are left. A file of targets left with none is deleted; discontinued.json is kept, empty."""
    sheets = cast(Snapshot, snapshot)
    before = every_target(sheets)
    was: dict[Path, str] = {}
    done: dict[str, tuple[int, int]] = {}
    for brand in READERS:
        found = found_for(brand)
        gone = settled(sheets, found)
        if not gone:
            continue
        path = FOUND / f"{slug(brand)}.json"
        was[path] = path.read_text(encoding="utf-8")
        left = [entry for entry in found if entry not in gone]
        if left:
            _write(path, left)
        else:
            path.unlink()
        done[path.as_posix()] = (len(gone), len(left))
    if every_target(sheets) != before:
        for path, text in was.items():
            path.write_text(text, encoding="utf-8")
        raise Changed("dropping the entries in targets/ would change which sheets are read")

    marked = {filament["id"] for filament in snapshot.get("filaments") or [] if filament.get("discontinued")}
    ours = discontinued_in()
    kept = [entry for entry in ours if entry["filament"] not in marked]
    if len(kept) < len(ours):
        _write(DISCONTINUED, kept)
        done[DISCONTINUED.as_posix()] = (len(ours) - len(kept), len(kept))
    return done


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-tidy", description=__doc__.split("\n\n")[0])
    parser.add_argument("--ofdb", help="read the Open Filament Database from this file instead of fetching it")
    args = parser.parse_args()
    raw = json.loads(Path(args.ofdb).read_text(encoding="utf-8")) if args.ofdb else download.ofdb()
    done = tidy(ofdb.decode(raw))
    if done:
        print("| File | Dropped | Left |\n|---|---|---|")
        for name, (gone, left) in done.items():
            print(f"| `{name}` | {gone} | {left} |")


if __name__ == "__main__":
    main()
