"""Which sheets a run fetches again, and what came of each.

Each sheet a filament links is checked again once its last check is ``STALE_DAYS`` old, at most
``BUDGET`` in a run, and at most ``STORE_BUDGET`` of one store's pages, the longest unchecked first,
so a run stays short and the whole set is spread over the days. Each site's sheets are fetched in
turn, and up to ``SITES_AT_ONCE`` sites at once, so a store asked slowly (catalog.datasheets.pdf.SLOW_SITES) does not
hold up the rest. Every sheet checked is read again by its maker's reader, and every value runs through
the checks; the records of the others are read again from the cache (catalog.datasheets.recheck). A reading that
is the filament's record apart from the day it was read leaves the record as it is: only the day it
was checked changes. A store page is pinned by its specifications' sha256, since the rest of the page
changes daily (catalog.datasheets.pdf.fingerprint). A store page that lists no specifications gives
way to the filament's next page of its own, in rank order (catalog.datasheets.targets.store_pages):
the first that lists them is read. A page given way to is fetched without following a redirect, so
it is the page the store links for that filament alone and on the brand's own site, not wherever it
leads. The record keeps the address of the page read, while the check is kept
under the filament's first page, the one its target names. A sheet that cannot be fetched or read is
reported and skipped, and the record it had is kept. One that was held back keeps the sha256 it had,
and names the bytes it held back apart, so each run reads them again from the cache
(:func:`reread_held`).
"""

import datetime
import hashlib
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.pdf import cached_copy, fetch_sheet, fingerprint, site_of
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.sheet import NO_SPECIFICATIONS, read_fetched
from catalog.datasheets.targets import Snapshot, Target, brand_targets, found_for, settled, slug

#: Seconds between two fetches, so a maker's site is not hurried.
PAUSE_SECONDS = 2.0
#: A sheet last checked this many days ago, or more, is due again.
STALE_DAYS = 30
#: The most sheets one run fetches.
BUDGET = 40
#: The most sites whose sheets are fetched at once, so a run holds only a few sheets in memory at a time.
SITES_AT_ONCE = 4
#: The most pages of one brand's store (``STORE_PAGES``) one run fetches: at the pace its site is
#: asked (catalog.datasheets.pdf.SLOW_SITES), eight take about ten minutes.
STORE_BUDGET = 8

#: The note of a sheet whose reading is the record it has.
UNCHANGED = "unchanged"

#: A sheet as one filament links it: the filament's id and the sheet's address.
Key = tuple[str, str]


@dataclass(frozen=True)
class LastCheck:
    """When a filament's sheet was last checked, the sha256 it had then (``None`` when never fetched),
    and whether that check failed: the sheet could not be fetched or read."""

    checked_at: str
    sha256: str | None
    failed: bool = False
    #: Whether it held the sheet back whole, no value read from it.
    held_back: bool = False
    #: The sha256 of the bytes it held back, so they are read again from the cache as readers change
    #: (:func:`reread_held`); ``None`` for a check made before those were kept.
    held_sha256: str | None = None
    #: Why it held the sheet back, or ``None`` when it did not, or that is not known.
    why: str | None = None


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
    #: Why the sheet was held back whole, no value read from it, such as an image with no text layer;
    #: ``None`` when it was read, or could not be fetched.
    held_back: str | None = None
    #: The fingerprint of the bytes held back whole; ``None`` when none were.
    held_sha256: str | None = None


def key(target: Target) -> Key:
    return (target.filament, target.url)


def every_target(snapshot: Snapshot) -> list[Target]:
    """Every sheet of every brand a reader reads."""
    return [target for brand in READERS for target in brand_targets(snapshot, brand)]


def settled_notes(snapshot: Snapshot) -> list[str]:
    """One note for each sheet in targets/ the Open Filament Database now links too: ours can go."""
    return [
        f"targets/{slug(brand)}.json: the Open Filament Database now links {entry['url']} for "
        f"{entry['filament']} too; drop our entry"
        for brand in READERS
        for entry in settled(snapshot, found_for(brand))
    ]


@dataclass(frozen=True)
class Schedule:
    """How often sheets are checked again, and how many a run takes: in all, and of one store."""

    stale_days: int = STALE_DAYS
    budget: int = BUDGET
    store_budget: int = STORE_BUDGET


def due(
    every: list[Target], last: Mapping[Key, LastCheck], today: str, schedule: Schedule = Schedule()
) -> list[Target]:
    """The sheets to check on ``today``: those never checked, last checked ``stale_days`` ago or more,
    or whose last check failed, at most ``budget`` of them and ``store_budget`` of one store's pages.

    A failure is often passing, a site that was down or asked us to slow down, so a sheet whose last
    check failed is due again the next day rather than in ``stale_days``. It comes after every sheet
    that is due anyway, so one that fails every day takes only what is left of the budget. Otherwise
    the longest unchecked come first. Sheets last checked on the same day are taken in an order that
    changes with ``today``, so a run that commits nothing, and so keeps no dates, does not pick the
    same ones the next day.
    """
    cutoff = (datetime.date.fromisoformat(today) - datetime.timedelta(days=schedule.stale_days)).isoformat()

    def retried(target: Target) -> bool:
        """Whether a sheet is due only because its last check failed."""
        before = last.get(key(target))
        return before is not None and before.failed and before.checked_at > cutoff

    def order(target: Target) -> tuple[bool, str, str]:
        before = last.get(key(target))
        shuffle = hashlib.sha256(f"{today}\n{target.filament}\n{target.url}".encode()).hexdigest()
        return (retried(target), "" if before is None else before.checked_at, shuffle)

    stale = [target for target in every if _is_due(last.get(key(target)), cutoff, today)]
    taken: dict[str, int] = {}
    chosen: list[Target] = []
    for target in sorted(stale, key=order):
        if len(chosen) >= schedule.budget:
            break
        if target.store_page:
            if taken.get(target.brand, 0) >= schedule.store_budget:
                continue
            taken[target.brand] = taken.get(target.brand, 0) + 1
        chosen.append(target)
    return chosen


def _is_due(before: LastCheck | None, cutoff: str, today: str) -> bool:
    """Whether a sheet is due: never checked, last checked on ``cutoff`` or before, last checked
    before ``today`` and failed, or held back whole by a check that kept no bytes to read again."""
    if before is None or before.checked_at <= cutoff:
        return True
    unkept = before.held_back and before.held_sha256 is None
    return (before.failed or unkept) and before.checked_at < today


def check_sheets(
    chosen: list[Target],
    last: Mapping[Key, LastCheck],
    ofdb: Mapping[str, OfdbFilament],
    today: str,
    *,
    held: Mapping[str, DatasheetRecord] | None = None,
    fetch: Callable[[str], bytes | str] | None = None,
    fetch_fallback: Callable[[str], bytes | str] | None = None,
) -> list[Checked]:
    """Fetches each of ``chosen`` again and reads it: one site's in turn with a pause between, and up to
    ``SITES_AT_ONCE`` sites at once. They come back in the order of ``chosen``. ``ofdb`` is
    the Open Filament Database's filaments by id, for the checks; ``held`` is the record each filament
    has, by id, so a reading that is the same is not written again. Each is reported as it is checked.
    ``fetch`` fetches a sheet, and ``fetch_fallback`` a store page given way to: by default without
    following a redirect, or with ``fetch`` when only that is given."""
    fetchers = (fetch or _slowly, fetch_fallback or fetch or _without_redirects)

    def one(target: Target) -> Checked:
        had = (held or {}).get(target.filament)
        checked = _check(target, last.get(key(target)), had, ofdb.get(target.filament), today, *fetchers)
        print(f"{target.brand} {target.name}: {checked.note}", flush=True)
        return checked

    def in_turn(positions: list[int]) -> list[tuple[int, Checked]]:
        found: list[tuple[int, Checked]] = []
        for turn, at in enumerate(positions):
            if turn:
                time.sleep(PAUSE_SECONDS)
            found.append((at, one(chosen[at])))
        return found

    sites: dict[str, list[int]] = {}
    for at, target in enumerate(chosen):
        sites.setdefault(site_of(target.url), []).append(at)
    with ThreadPoolExecutor(max_workers=max(min(len(sites), SITES_AT_ONCE), 1)) as pool:
        found = dict(pair for site in pool.map(in_turn, sites.values()) for pair in site)
    return [found[at] for at in range(len(chosen))]


def reread_held(
    every: list[Target],
    last: Mapping[Key, LastCheck],
    ofdb: Mapping[str, OfdbFilament],
    *,
    held: Mapping[str, DatasheetRecord] | None = None,
    skip: set[Key] | None = None,
) -> list[Checked]:
    """Each sheet held back whole, read again from the cache with the readers as they are now: a
    reader or OCR that came since may read it (catalog.datasheets.ocr), and it need not wait until it
    is due to be fetched again. Its check keeps the day the sheet was fetched, so it is still fetched
    again then; a reading dates its record to that day too. ``skip`` is the sheets this run already
    checked. Only a sheet now read, or held back for another reason, as once it is decided whose it is
    (catalog.datasheets.decisions), comes back: one held back as it was, or read as the record it has, is
    left as it is, its record checked again (catalog.datasheets.recheck), until it is fetched. A store
    page, whose pages give way to one another, waits until it is due, as does a sheet whose bytes are
    not in the cache, and one whose filament has a record read since it was held back."""
    found: list[Checked] = []
    for target in every:
        before = last.get(key(target))
        had = (held or {}).get(target.filament)
        if before is not None and _rereadable(target, before, had, skip or set()):
            checked = _reread(target, before, had, ofdb)
            found += [] if checked is None else [checked]
    return found


def _rereadable(target: Target, before: LastCheck, had: DatasheetRecord | None, skip: set[Key]) -> bool:
    """Whether a sheet's last check held back bytes, this run did not check it, and the filament's
    record is not one read since: older bytes do not replace a newer reading."""
    newer = had is not None and had["sheet"]["retrieved"] > before.checked_at
    return before.held_sha256 is not None and not target.store_page and key(target) not in skip and not newer


def _reread(
    target: Target, before: LastCheck, had: DatasheetRecord | None, ofdb: Mapping[str, OfdbFilament]
) -> Checked | None:
    """One held-back sheet read again from the cache; ``None`` when its reader trips on it, as it did
    not before, which the sheet's next fetch reports, and when it is not read: nothing is fetched."""
    sha = str(before.held_sha256)
    data = cached_copy(sha)
    if data is None:
        return None
    try:
        result = read_fetched(target, READERS[target.brand], ofdb.get(target.filament), before.checked_at, data)
    except Exception:  # as in _check: any reader may trip on a sheet, and its next fetch reports it
        return None
    base = Checked(target, before.checked_at, before.sha256, None, "")
    checked = _conclude(base, had, _Read(result, sha, ""))
    reworded = checked.held_back is not None and before.why is not None and checked.held_back != before.why
    if checked.record is None and not reworded:
        return None
    print(f"{target.brand} {target.name}: read again from the cache: {checked.note}", flush=True)
    return checked


def _slowly(url: str) -> bytes | str:
    """A sheet, its site asked as far apart as catalog.datasheets.pdf.SLOW_SITES says."""
    return fetch_sheet(url, slow=True)


def _without_redirects(url: str) -> bytes | str:
    """A page given way to, fetched without following a redirect, its site asked slowly too."""
    return fetch_sheet(url, redirects=False, slow=True)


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
    fetch_fallback: Callable[[str], bytes | str],
) -> Checked:
    known = None if before is None else before.sha256
    pages = (target.url, *target.fallbacks)
    at = 0
    while True:
        url = pages[at]
        page = replace(target, url=url, fallbacks=())
        # A page the filament falls back to is named in the note.
        where = f" <{url}>" if at else ""
        data = _transfer(fetch_fallback if at else fetch, url)
        if isinstance(data, str):
            return Checked(target, today, known, None, f"not fetched{where} ({data}); its record is kept", data + where)
        digest = fingerprint(data)
        try:
            result = read_fetched(page, READERS[target.brand], ofdb, today, data)
        except Exception as error:  # a sheet a reader trips on is reported, and tried again when next due
            why = f"not read{where}: {_why(error)}"
            return Checked(target, today, known, None, f"{why}; its record is kept", why)
        if result == NO_SPECIFICATIONS and at + 1 < len(pages):
            at += 1
            time.sleep(PAUSE_SECONDS)
            continue
        return _conclude(Checked(target, today, known, None, ""), had, _Read(result, digest, where))


def _transfer(fetch: Callable[[str], bytes | str], url: str) -> bytes | str:
    """A sheet's bytes, or why not. A transfer that breaks is one sheet's failure, not the run's."""
    try:
        return fetch(url)
    except Exception as error:
        return f"the transfer broke: {_why(error)}"


@dataclass(frozen=True)
class _Read:
    """What reading a sheet gave: the record, or why it was held back whole; the fingerprint of the
    bytes read; and the fallback page it was read from, in a note, or nothing."""

    result: DatasheetRecord | str
    digest: str
    where: str


def _conclude(base: Checked, had: DatasheetRecord | None, read: _Read) -> Checked:
    """What a sheet's reading comes to: held back whole, the record it already has, or a new one.
    ``base`` is the check as it stands before reading, whose sha256 is the one the last check kept,
    and ``had`` the record the filament has."""
    result, where = read.result, read.where
    if isinstance(result, str):
        # Held back: the record and the sha256 it had are kept, and the bytes held back are named, but
        # for a store page's, which may be another of its pages than the one its check is kept under.
        kept = None if base.target.store_page else read.digest
        return replace(base, note=f"{result}{where}", held_back=f"{result}{where}", held_sha256=kept)
    if had is not None and _undated(result) == _undated(had):
        return replace(base, sha256=read.digest, note=UNCHANGED)
    notes = "".join(f"\n    check: {row}" for row in result["unparsed"])
    return replace(base, sha256=read.digest, record=result, note=f"{len(result['measurements'])} results{where}{notes}")


def _undated(record: DatasheetRecord) -> DatasheetRecord:
    """A record without the day its sheet was read, to compare two readings of one sheet."""
    return {**record, "sheet": {**record["sheet"], "retrieved": ""}}
