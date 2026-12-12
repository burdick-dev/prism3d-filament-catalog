"""Reads one brand's technical data sheets into catalog.db, as one Dolt commit.

    catalog-scrape <ofdb all.json> [brand]

The sheets come from the links in the Open Filament Database snapshot given, and, for filaments it
links none for, from targets/<brand>.json. They are fetched one at a time, with a pause between
them. Every value passes the checks in catalog.datasheets.checks before it is written; one that
fails is held back under ``unparsed``, with why.
"""

from catalog.storage.dolt import commit, hold_run, open_catalog, put_record, require_clean  # isort: skip  (loads DoltLite first)

import argparse
import datetime
import json
import time
from contextlib import closing

from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.readers import READERS, Reader
from catalog.datasheets.sheet import read_sheet
from catalog.datasheets.targets import Snapshot, found_for, targets

PAUSE_SECONDS = 2.0


def _today() -> str:
    return datetime.datetime.now(datetime.UTC).date().isoformat()


def scrape_brand(snapshot: Snapshot, brand: str, path: str | None = None) -> str | None:
    """Reads every sheet of ``brand`` into the catalog at ``path``, and returns the commit."""
    read = READERS.get(brand)
    if read is None:
        raise SystemExit(f"no reader for {brand}; known: {', '.join(READERS)}")
    with hold_run(*([path] if path else [])):
        return _scrape_brand(snapshot, brand, read, path)


def _scrape_brand(snapshot: Snapshot, brand: str, read: Reader, path: str | None) -> str | None:
    with closing(open_catalog(*([path] if path else []))) as db:
        require_clean(db)
        by_id = {filament["id"]: filament for filament in snapshot["filaments"]}
        for target in targets(snapshot, brand, found_for(brand)):
            ofdb: OfdbFilament | None = by_id.get(target.filament)
            try:
                result = read_sheet(target, read, ofdb, _today())
            except Exception as error:  # one sheet's failure is reported, not fatal
                result = f"failed: {error}"
            if isinstance(result, str):
                print(f"{target.name}: {result}", flush=True)
            else:
                try:
                    put_record(db, result)
                except ValueError as error:  # a record another brand holds is reported, not fatal
                    print(f"{target.name}: refused: {error}", flush=True)
                else:
                    notes = "".join(f"\n    check: {row}" for row in result["unparsed"])
                    print(f"{target.name}: {len(result['measurements'])} results{notes}", flush=True)
            time.sleep(PAUSE_SECONDS)
        return commit(db, f"Read {brand}'s data sheets on {_today()}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-scrape", description=__doc__.split("\n\n")[0])
    parser.add_argument("snapshot", help="the Open Filament Database's all.json")
    parser.add_argument("brand", nargs="?", default="Bambu Lab", help="the brand whose sheets to read")
    args = parser.parse_args()
    with open(args.snapshot, encoding="utf-8") as file:
        snapshot: Snapshot = json.load(file)
    hash = scrape_brand(snapshot, args.brand)
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
