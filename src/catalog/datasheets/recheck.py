"""Every published record read and checked again with the readers and checks as they are now, from its
sheet as it was read.

A stricter check, or a change to how a sheet's text is made (catalog.datasheets.ocr), can fail a value
a collect run published before. catalog-verify finds it on the next pull request; a collect run holds
it back (:func:`recheck`), every run, without fetching the sheet again: the sheet is taken from the
cache verify keeps (catalog.datasheets.pdf.CACHE), so no manual re-read is needed after a check
changes. A record whose sheet is not in the cache, or whose text cannot be had, is left as it is
until its sheet is next read: some checks need the text, as whether it says the filament is filled,
and without it would hold back a value that is right.

A changed reader, or shared row reader, reaches a record the same way: its cached sheet is read again
(:func:`_read_now`), and the reading replaces the record when it differs. A sheet the reader now trips
on or holds back whole keeps its record, which is only checked again; its next fetch says why.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace

from catalog.datasheets.checks import OfdbFilament, check, hold_back
from catalog.datasheets.layout import Item, items_of
from catalog.datasheets.page import is_page
from catalog.datasheets.pdf import cached, cached_copy, fetch_sheet, fingerprint, sheet_text
from catalog.datasheets.readers import DOUBTS, READERS
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import OWN_SITES, SHEET_PAGES, STORE_PAGES, Target, on_own_site

#: Each sheet a filament may be read from, by the filament's id and the sheet's address.
Linked = Mapping[tuple[str, str], Target]


@dataclass(frozen=True)
class SheetText:
    """A record's sheet as the checks take it: its text and pieces of text with where they sit, or
    ``None`` with why its quotes cannot be checked."""

    text: str | None
    items: list[Item] | None = None
    unchecked: str | None = None


def sheet_of(record: DatasheetRecord, data: bytes | str) -> SheetText:
    """The text of ``record``'s sheet from ``data``, its bytes or why they could not be had: none when
    the sheet has changed since it was read, is a store page of a brand whose pages are not read, or is
    off the website its brand's sheets must be on (catalog.datasheets.targets.OWN_SITES)."""
    if isinstance(data, str):
        return SheetText(None, unchecked=f"sheet not fetched ({data})")
    if fingerprint(data) != record["sheet"]["sha256"]:
        return SheetText(None, unchecked="the sheet has changed since it was read; scrape it again")
    if (unread := _not_read(record, data)) is not None:
        return SheetText(None, unchecked=unread)
    # A store page with no specifications has no text: its quotes are unchecked.
    return SheetText(sheet_text(data), None if is_page(data) else items_of(data))


def _not_read(record: DatasheetRecord, data: bytes) -> str | None:
    """Why ``record``'s sheet is not one its brand's sheets may be, or ``None`` when it is: off the
    brand's own website, not a web page when all its sheets are, or a web page its brand's are not."""
    brand, page = record["brand"], is_page(data)
    reasons = (
        (not on_own_site(brand, record["sheet"]["url"]), f"off {brand}'s own website"),
        (brand in OWN_SITES and not page, f"not a web page, as {brand}'s sheets are"),
        (page and brand not in STORE_PAGES | SHEET_PAGES, f"a web page, and {brand}'s store pages are not read"),
    )
    return next((reason for applies, reason in reasons if applies), None)


def _from_cache(record: DatasheetRecord) -> SheetText:
    """``record``'s sheet from the cache alone; without its text when the cache does not hold it."""
    known = record["sheet"]["sha256"]
    if not cached(known):
        return SheetText(None, unchecked="not in the cache")
    return sheet_of(record, fetch_sheet(record["sheet"]["url"], known))


def linked(every: Iterable[Target]) -> Linked:
    """Each sheet of ``every``, and each page one falls back to, as a target of its own."""
    return {
        (target.filament, url): replace(target, url=url, fallbacks=())
        for target in every
        for url in (target.url, *target.fallbacks)
    }


def _read_now(record: DatasheetRecord, sheets: Linked, ofdb: OfdbFilament | None) -> DatasheetRecord | None:
    """``record``'s sheet read again from the cache, on the day it was read; ``None`` when no filament
    links it now, the cache does not hold it, or its reader trips on it or holds it back whole."""
    sheet = record["sheet"]
    target = sheets.get((record["filament"], sheet["url"]))
    data = None if target is None else cached_copy(sheet["sha256"])
    if target is None or data is None:
        return None
    try:
        result = read_fetched(target, READERS[target.brand], ofdb, sheet["retrieved"], data)
    except Exception:  # any reader may trip on a sheet, and its next fetch reports it
        return None
    return None if isinstance(result, str) else result


def recheck(
    published: list[DatasheetRecord],
    ofdb: Mapping[str, OfdbFilament],
    sheet: Callable[[DatasheetRecord], SheetText] | None = None,
    sheets: Linked | None = None,
) -> list[DatasheetRecord]:
    """Each of ``published`` whose sheet, one of ``sheets``, its reader now reads otherwise, as read now;
    and each other that a value of now fails, with that value held back (checks.hold_back). ``sheet``
    gives the text a record is checked against: by default from the cache."""
    changed: list[DatasheetRecord] = []
    for record in published:
        now = _read_now(record, sheets or {}, ofdb.get(record["filament"]))
        if now is not None:
            if now != record:
                print(f"{record['brand']} {record['name']}: its reader reads it otherwise now", flush=True)
                changed.append(now)
            continue
        found = (sheet or _from_cache)(record)
        if found.text is None:
            continue
        problems = check(record, found.text, ofdb.get(record["filament"]), DOUBTS.get(record["brand"]), found.items)
        if problems:
            print(f"{record['brand']} {record['name']}: {len(problems)} values now fail; held back", flush=True)
            changed.append(hold_back(record, problems))
    return changed
