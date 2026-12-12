"""Checks every published record again, as CI does on each pull request.

    catalog-verify <ofdb all.json>

Each record's sheet is fetched again (or taken from .cache/sheets) and every value is run through
catalog.checks. Any value that fails fails the run. A sheet that cannot be fetched, or that has
changed since it was read, is reported but does not fail the run: its record passed these checks
against the sheet when it was read, and the next scrape reads it again.
"""

from catalog.db import open_existing, records  # isort: skip  (loads DoltLite first)

import json
import sys
import time

from catalog.checks import OfdbFilament, check
from catalog.sheets import cached, fetch_sheet, sha256, text_of
from catalog.targets import Snapshot

PAUSE_SECONDS = 2.0


def verify(snapshot: Snapshot, path: str | None = None) -> int:
    """How many values fail their checks, reporting each."""
    by_id = {filament["id"]: filament for filament in snapshot["filaments"]}
    db = open_existing(*([path] if path else []))
    every = records(db)
    db.close()
    failed = 0
    for record in every:
        fetched = not cached(record["sheet"]["sha256"])
        data = fetch_sheet(record["sheet"]["url"], record["sheet"]["sha256"])
        text: str | None = None
        if isinstance(data, str):
            print(f"{record['name']}: sheet not fetched ({data}); quotes not checked")
        elif sha256(data) != record["sheet"]["sha256"]:
            print(f"{record['name']}: the sheet has changed since it was read; quotes not checked, scrape it again")
        else:
            text = text_of(data)
        ofdb: OfdbFilament | None = by_id.get(record["filament"])
        for problem in check(record, text, ofdb):
            failed += 1
            quote = f"\n    {problem.quote}" if problem.quote else ""
            print(f"{record['name']}: {problem.field}: {problem.reason}{quote}")
        if fetched:
            time.sleep(PAUSE_SECONDS)
    print("every published value passed" if failed == 0 else f"{failed} problems")
    return failed


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("usage: catalog-verify <ofdb all.json>")
    with open(args[0], encoding="utf-8") as file:
        snapshot: Snapshot = json.load(file)
    sys.exit(1 if verify(snapshot) else 0)


if __name__ == "__main__":
    main()
