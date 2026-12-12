"""Reads one brand's technical data sheets into catalog.db, as one Dolt commit.

    catalog-scrape <ofdb all.json> [brand]

The sheets come from the links in the Open Filament Database snapshot given, and, for filaments it
links none for, from targets/<brand>.json. They are fetched one at a time, with a pause between
them. Every value passes the checks in catalog.checks before it is written; one that fails is held
back under ``unparsed``, with why.
"""

from catalog.db import commit, hold_run, open_catalog, put_record, require_clean  # isort: skip  (loads DoltLite first)

import datetime
import json
import re
import sys
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from catalog.bambu import read_bambu
from catalog.bambu_tds import read_bambu_tds
from catalog.checks import OfdbFilament, check, hold_back
from catalog.fiberlogy import read_fiberlogy
from catalog.layout import Item, items_of
from catalog.record import DatasheetRecord, Reading, as_record
from catalog.sheets import fetch_sheet, sha256, text_of
from catalog.targets import Found, Snapshot, Target, for_filament, targets
from catalog.threedxtech import read_threedxtech

Reader = Callable[[str, list[Item]], Reading | None]

#: The reader for each brand's sheets.
ADAPTERS: dict[str, Reader] = {
    "Bambu Lab": lambda text, items: read_bambu(text) or read_bambu_tds(text, items),
    "Fiberlogy": lambda text, _: read_fiberlogy(text),
    "3DXTech": lambda text, _: read_threedxtech(text),
}

PAUSE_SECONDS = 2.0


def slug(brand: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", brand.lower())


def _today() -> str:
    return datetime.datetime.now(datetime.UTC).date().isoformat()


def scrape_brand(snapshot: Snapshot, brand: str, path: str | None = None) -> str | None:
    """Reads every sheet of ``brand`` into the catalog at ``path``, and returns the commit."""
    read = ADAPTERS.get(brand)
    if read is None:
        raise SystemExit(f"no reader for {brand}; known: {', '.join(ADAPTERS)}")
    with hold_run(*([path] if path else [])):
        return _scrape_brand(snapshot, brand, read, path)


def _scrape_brand(snapshot: Snapshot, brand: str, read: Reader, path: str | None) -> str | None:
    with closing(open_catalog(*([path] if path else []))) as db:
        require_clean(db)
        found_path = Path("targets") / f"{slug(brand)}.json"
        found: list[Found] = json.loads(found_path.read_text(encoding="utf-8")) if found_path.exists() else []
        by_id = {filament["id"]: filament for filament in snapshot["filaments"]}
        for target in targets(snapshot, brand, found):
            ofdb: OfdbFilament | None = by_id.get(target.filament)
            try:
                result = scrape(target, read, ofdb)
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


def scrape(target: Target, read: Reader, ofdb: OfdbFilament | None) -> DatasheetRecord | str:
    """One sheet, or why it was not taken."""
    data = fetch_sheet(target.url)
    if isinstance(data, str):
        return data
    digest = sha256(data)
    text = text_of(data)
    reading = read(text, items_of(data))
    if reading is None:
        return "not a template this reader knows; held back"
    if not for_filament(target, reading["title"]):
        return f'the sheet is for "{reading["title"]}"; held back'
    record = as_record(reading, target.filament, target.brand, target.name, target.url, digest, _today())
    return hold_back(record, check(record, text, ofdb))


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("usage: catalog-scrape <ofdb all.json> [brand]")
    with open(args[0], encoding="utf-8") as file:
        snapshot: Snapshot = json.load(file)
    hash = scrape_brand(snapshot, args[1] if len(args) > 1 else "Bambu Lab")
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
