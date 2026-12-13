"""Which sheets a run fetches again, and what came of each.

Each sheet a filament links is checked again once its last check is ``STALE_DAYS`` old, at most
``BUDGET`` in a run, the longest unchecked first, so a run stays short and the whole set is spread
over the days. Every sheet checked is read again by its maker's reader, and every value runs through
the checks, so a reader or check that changed reaches each sheet the next time it is checked. A reading that
is the filament's record apart from the day it was read leaves the record as it is: only the day it
was checked changes. A store page is pinned by its specifications' sha256, since the rest of the page
changes daily (catalog.datasheets.pdf.fingerprint). A store page that lists no specifications gives
way to the filament's next page of its own, in rank order (catalog.datasheets.targets.store_pages):
the first that lists them is read, and its record keeps that page's address, while the check is kept
under the filament's first page, the one its target names. A sheet that cannot be fetched or read is
reported and skipped, and the record it had is kept. One that was held back keeps the sha256 it had.
"""

import datetime
import hashlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.pdf import fetch_sheet, fingerprint
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.sheet import NO_SPECIFICATIONS, read_fetched
from catalog.datasheets.targets import Snapshot, Target, found_for, targets

#: Seconds between two fetches, so a maker's site is not hurried.
PAUSE_SECONDS = 2.0
#: A sheet last checked this many days ago, or more, is due again.
STALE_DAYS = 30
#: The most sheets one run fetches.
BUDGET = 40

#: The note of a sheet whose reading is the record it has.
UNCHANGED = "unchanged"

#: A sheet as one filament links it: the filament's id and the sheet's address.
Key = tuple[str, str]


@dataclass(frozen=True)
class LastCheck:
    """When a filament's sheet was last checked, and the sha256 it had then (``None`` when never fetched)."""

    checked_at: str
    sha256: str | None


@dataclass(frozen=True)
class Checked:
    """What checking one sheet came to."""

    #: The sheet as the filament links it: a store page's first page, whichever of its pages was read.
    target: Target
    checked_at: str
    #: The fingerprint of the bytes fetched, of the page read when a store page gave way to the next;
    #: the earlier one when they could not be fetched or read, or were held back.
    sha256: str | None
    #: The filament's new record, when the sheet was read and its reading is not the record it had.
    record: DatasheetRecord | None
    #: What to report of it.
    note: str
    #: Why it could not be fetched or read; ``None`` when it was.
    failure: str | None = None


def key(target: Target) -> Key:
    return (target.filament, target.url)


def every_target(snapshot: Snapshot) -> list[Target]:
    """Every sheet of every brand a reader reads."""
    return [target for brand in READERS for target in targets(snapshot, brand, found_for(brand))]


def due(
    every: list[Target],
    last: Mapping[Key, LastCheck],
    today: str,
    stale_days: int = STALE_DAYS,
    budget: int = BUDGET,
) -> list[Target]:
    """The sheets to check on ``today``: those never checked, or last checked ``stale_days`` ago or more,
    the longest unchecked first, at most ``budget`` of them.

    Sheets last checked on the same day are taken in an order that changes with ``today``, so a run
    that commits nothing, and so keeps no dates, does not pick the same ones the next day.
    """
    cutoff = (datetime.date.fromisoformat(today) - datetime.timedelta(days=stale_days)).isoformat()

    def order(target: Target) -> tuple[str, str]:
        before = last.get(key(target))
        shuffle = hashlib.sha256(f"{today}\n{target.filament}\n{target.url}".encode()).hexdigest()
        return ("" if before is None else before.checked_at, shuffle)

    stale = [target for target in every if key(target) not in last or last[key(target)].checked_at <= cutoff]
    return sorted(stale, key=order)[: max(budget, 0)]


def check_sheets(
    chosen: list[Target],
    last: Mapping[Key, LastCheck],
    ofdb: Mapping[str, OfdbFilament],
    today: str,
    *,
    held: Mapping[str, DatasheetRecord] | None = None,
    fetch: Callable[[str], bytes | str] | None = None,
) -> list[Checked]:
    """Fetches each of ``chosen`` again, one at a time with a pause between, and reads it. ``ofdb`` is
    the Open Filament Database's filaments by id, for the checks; ``held`` is the record each filament
    has, by id, so a reading that is the same is not written again. Each is reported as it is checked."""
    found: list[Checked] = []
    for at, target in enumerate(chosen):
        if at:
            time.sleep(PAUSE_SECONDS)
        had = (held or {}).get(target.filament)
        checked = _check(target, last.get(key(target)), had, ofdb.get(target.filament), today, fetch or fetch_sheet)
        print(f"{target.brand} {target.name}: {checked.note}", flush=True)
        found.append(checked)
    return found


def _why(error: Exception) -> str:
    """An error's message, or its type's name when it has none."""
    return str(error) or type(error).__name__


def _check(
    target: Target,
    before: LastCheck | None,
    had: DatasheetRecord | None,
    ofdb: OfdbFilament | None,
    today: str,
    fetch: Callable[[str], bytes | str],
) -> Checked:
    known = None if before is None else before.sha256
    pages = (target.url, *target.fallbacks)
    for at, url in enumerate(pages):
        if at:
            time.sleep(PAUSE_SECONDS)
        page = replace(target, url=url, fallbacks=())
        # A page the filament falls back to is named in the note.
        where = f" <{url}>" if at else ""
        try:
            data = fetch(url)
        except Exception as error:  # a transfer that breaks is one sheet's failure, not the run's
            data = f"the transfer broke: {_why(error)}"
        if isinstance(data, str):
            return Checked(target, today, known, None, f"not fetched{where} ({data}); its record is kept", data + where)
        digest = fingerprint(data)
        try:
            result = read_fetched(page, READERS[target.brand], ofdb, today, data)
        except Exception as error:  # a sheet a reader trips on is reported, and tried again when next due
            why = f"not read{where}: {_why(error)}"
            return Checked(target, today, known, None, f"{why}; its record is kept", why)
        if result == NO_SPECIFICATIONS and at + 1 < len(pages):
            continue
        if isinstance(result, str):
            # Held back: the record and the sha256 it had are kept.
            return Checked(target, today, known, None, f"{result}{where}")
        if had is not None and _undated(result) == _undated(had):
            return Checked(target, today, digest, None, UNCHANGED)
        notes = "".join(f"\n    check: {row}" for row in result["unparsed"])
        return Checked(target, today, digest, result, f"{len(result['measurements'])} results{where}{notes}")
    raise AssertionError("a target names at least one page")


def _undated(record: DatasheetRecord) -> DatasheetRecord:
    """A record without the day its sheet was read, to compare two readings of one sheet."""
    return {**record, "sheet": {**record["sheet"], "retrieved": ""}}
