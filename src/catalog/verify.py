"""Checks every published record again, as CI does on each pull request.

    catalog-verify [--data-unchanged] <ofdb all.json>

Each record's sheet is fetched again (or taken from .cache/sheets) and every value is run through
catalog.datasheets.checks. Exits 1 when any value fails, unless ``--data-unchanged`` says the pull
request leaves catalog.db as it is: a value that fails then is one a stricter check now fails, which
the next collect run holds back, and it is reported as a warning. A pull request cannot hold it back
itself, as only collect writes catalog.db. A sheet that cannot be fetched, or that has changed
since it was read, leaves its record's quotes unchecked: that is not a pass, so the run exits 2 when
nothing failed but something is unchecked. Fetch it again, or scrape the brand again for a changed
sheet.

Each sheet fetched rather than taken from the cache is named as it is, with how long it took, and
the run ends with where its time went: fetching, by site, reading and checking, and the pauses
between fetches. Every line is written at once, so CI's log shows when each happened.
"""

from catalog.storage.dolt import read_committed, records  # isort: skip  (loads DoltLite first)

import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass, field

from catalog.datasheets.checks import OfdbFilament, verdict
from catalog.datasheets.layout import Item, items_of
from catalog.datasheets.page import is_page
from catalog.datasheets.pdf import cached, fetch_sheet, fingerprint, sheet_text, site_of
from catalog.datasheets.readers import DOUBTS
from catalog.datasheets.targets import SHEET_PAGES, STORE_PAGES, Snapshot

PAUSE_SECONDS = 2.0


@dataclass
class Timings:
    """Where a run's time went: each site's fetches, the sheets the cache held, reading and checking
    them, and the pauses between fetches."""

    fetching: dict[str, float] = field(default_factory=dict)
    fetches: Counter[str] = field(default_factory=Counter)
    cached: int = 0
    checking: float = 0.0
    pausing: float = 0.0

    def fetched(self, url: str, seconds: float) -> str:
        """Counts one sheet fetched from its site, and names it for the log."""
        site = site_of(url)
        self.fetching[site] = self.fetching.get(site, 0.0) + seconds
        self.fetches[site] += 1
        return f"fetched {url} in {seconds:.1f} s"

    def summary(self) -> str:
        """The run's time, the slowest sites first."""
        sites = ", ".join(
            f"{site} {self.fetches[site]} in {seconds:.1f} s"
            for site, seconds in sorted(self.fetching.items(), key=lambda kept: -kept[1])
        )
        return (
            f"{self.cached} sheets from the cache, {sum(self.fetches.values())} fetched"
            + (f" ({sites})" if sites else "")
            + f"; reading and checking {self.checking:.1f} s; pauses {self.pausing:.1f} s"
        )


@dataclass(frozen=True)
class Outcome:
    """How many values failed, and how many quotes no sheet was there to check; and whether a value
    that failed fails the run, which it does unless the data is unchanged."""

    failed: int
    unchecked: int
    strict: bool = True

    @property
    def status(self) -> int:
        """The exit status: 1 when a value failed and the run is strict, 2 when none did but a quote
        is unchecked."""
        return 1 if self.failed and self.strict else 2 if self.unchecked else 0


def _sheet(name: str, url: str, known: str, timings: Timings) -> tuple[bool, bytes | str]:
    """A record's sheet, and whether it was fetched rather than taken from the cache: a fetch is
    timed and named in the log."""
    if cached(known):
        timings.cached += 1
        return False, fetch_sheet(url, known)
    started = time.monotonic()
    data = fetch_sheet(url, known)
    print(f"{name}: {timings.fetched(url, time.monotonic() - started)}")
    return True, data


def verify(snapshot: Snapshot, path: str | None = None, *, data_unchanged: bool = False) -> Outcome:
    """Checks every record at the catalog's HEAD commit, reporting each value that fails or is
    unchecked; with ``data_unchanged``, a value that fails as a warning the next collect resolves."""
    warning = "::warning::" if data_unchanged else ""
    by_id = {filament["id"]: filament for filament in snapshot["filaments"]}
    with read_committed(*([path] if path else [])) as committed:
        every = records(committed.db)
    failed = unchecked = 0
    timings = Timings()
    for record in every:
        fetched, data = _sheet(record["name"], record["sheet"]["url"], record["sheet"]["sha256"], timings)
        started = time.monotonic()
        text: str | None = None
        items: list[Item] | None = None
        if isinstance(data, str):
            print(f"{record['name']}: UNCHECKED: sheet not fetched ({data})")
        elif fingerprint(data) != record["sheet"]["sha256"]:
            print(f"{record['name']}: UNCHECKED: the sheet has changed since it was read; scrape it again")
        elif is_page(data) and record["brand"] not in STORE_PAGES | SHEET_PAGES:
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
            print(f"{warning}{record['name']}: {problem.field}: {problem.reason}{quote}")
        if found.unchecked:
            unchecked += len(found.unchecked)
            print(f"{record['name']}: {len(found.unchecked)} quotes unchecked against the sheet")
        timings.checking += time.monotonic() - started
        if fetched:
            time.sleep(PAUSE_SECONDS)
            timings.pausing += PAUSE_SECONDS
    if failed:
        print(f"{failed} problems" + (f", and {unchecked} quotes unchecked" if unchecked else ""))
        if data_unchanged:
            print("catalog.db is unchanged: the next collect run holds these back, so they do not fail this run")
    elif unchecked:
        print(f"no value failed, but {unchecked} quotes are unchecked, which is not a pass")
    else:
        print("every published value passed")
    print(timings.summary())
    return Outcome(failed, unchecked, strict=not data_unchanged)


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-verify", description=__doc__.split("\n\n")[0])
    parser.add_argument("snapshot", help="the Open Filament Database's all.json")
    parser.add_argument(
        "--data-unchanged",
        action="store_true",
        help="the pull request leaves catalog.db as it is: a value that fails is a warning, not a failure",
    )
    args = parser.parse_args()
    # Each line as it is written, so CI's log times when it happened rather than the run's end.
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    with open(args.snapshot, encoding="utf-8") as file:
        snapshot: Snapshot = json.load(file)
    sys.exit(verify(snapshot, data_unchanged=args.data_unchanged).status)


if __name__ == "__main__":
    main()
