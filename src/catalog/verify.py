"""Checks every published record again, as CI does on each pull request.

    catalog-verify <ofdb all.json>

Each record's sheet is fetched again (or taken from .cache/sheets) and every value is run through
catalog.datasheets.checks. Exits 1 when any value fails. A sheet that cannot be fetched, or that has changed
since it was read, leaves its record's quotes unchecked: that is not a pass, so the run exits 2 when
nothing failed but something is unchecked. Fetch it again, or scrape the brand again for a changed
sheet.
"""

from catalog.storage.dolt import read_committed, records  # isort: skip  (loads DoltLite first)

import argparse
import json
import sys
import time
from dataclasses import dataclass

from catalog.datasheets.checks import OfdbFilament, verdict
from catalog.datasheets.layout import Item, items_of
from catalog.datasheets.page import is_page
from catalog.datasheets.pdf import cached, fetch_sheet, fingerprint, sheet_text
from catalog.datasheets.readers import DOUBTS
from catalog.datasheets.targets import STORE_PAGES, Snapshot

PAUSE_SECONDS = 2.0


@dataclass(frozen=True)
class Outcome:
    """How many values failed, and how many quotes no sheet was there to check."""

    failed: int
    unchecked: int

    @property
    def status(self) -> int:
        """The exit status: 1 when a value failed, 2 when none did but a quote is unchecked."""
        return 1 if self.failed else 2 if self.unchecked else 0


def verify(snapshot: Snapshot, path: str | None = None) -> Outcome:
    """Checks every record at the catalog's HEAD commit, reporting each value that fails or is unchecked."""
    by_id = {filament["id"]: filament for filament in snapshot["filaments"]}
    with read_committed(*([path] if path else [])) as committed:
        every = records(committed.db)
    failed = unchecked = 0
    for record in every:
        fetched = not cached(record["sheet"]["sha256"])
        data = fetch_sheet(record["sheet"]["url"], record["sheet"]["sha256"])
        text: str | None = None
        items: list[Item] | None = None
        if isinstance(data, str):
            print(f"{record['name']}: UNCHECKED: sheet not fetched ({data})")
        elif fingerprint(data) != record["sheet"]["sha256"]:
            print(f"{record['name']}: UNCHECKED: the sheet has changed since it was read; scrape it again")
        elif is_page(data) and record["brand"] not in STORE_PAGES:
            print(f"{record['name']}: UNCHECKED: a web page, and {record['brand']}'s store pages are not read")
        else:
            # A store page with no specifications has no text: its quotes are unchecked.
            text = sheet_text(data)
            items = None if is_page(data) else items_of(data)
        ofdb: OfdbFilament | None = by_id.get(record["filament"])
        found = verdict(record, text, ofdb, DOUBTS.get(record["brand"]), items)
        for problem in found.problems:
            failed += 1
            quote = f"\n    {problem.quote}" if problem.quote else ""
            print(f"{record['name']}: {problem.field}: {problem.reason}{quote}")
        if found.unchecked:
            unchecked += len(found.unchecked)
            print(f"{record['name']}: {len(found.unchecked)} quotes unchecked against the sheet")
        if fetched:
            time.sleep(PAUSE_SECONDS)
    if failed:
        print(f"{failed} problems" + (f", and {unchecked} quotes unchecked" if unchecked else ""))
    elif unchecked:
        print(f"no value failed, but {unchecked} quotes are unchecked, which is not a pass")
    else:
        print("every published value passed")
    return Outcome(failed, unchecked)


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-verify", description=__doc__.split("\n\n")[0])
    parser.add_argument("snapshot", help="the Open Filament Database's all.json")
    args = parser.parse_args()
    with open(args.snapshot, encoding="utf-8") as file:
        snapshot: Snapshot = json.load(file)
    sys.exit(verify(snapshot).status)


if __name__ == "__main__":
    main()
