"""Every published record checked again with the checks as they are now, against its sheet as it was read.

A stricter check, or a change to how a sheet's text is made (catalog.datasheets.ocr), can fail a value
a collect run published before. catalog-verify finds it on the next pull request; a collect run holds
it back (:func:`recheck`), every run, without fetching the sheet again: the sheet is taken from the
cache verify keeps (catalog.datasheets.pdf.CACHE), so no manual re-read is needed after a check
changes. A record whose sheet is not in the cache, or whose text cannot be had, is left as it is
until its sheet is next read: some checks need the text, as whether it says the filament is filled,
and without it would hold back a value that is right.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from catalog.datasheets.checks import OfdbFilament, check, hold_back
from catalog.datasheets.layout import Item, items_of
from catalog.datasheets.page import is_page
from catalog.datasheets.pdf import cached, fetch_sheet, fingerprint, sheet_text
from catalog.datasheets.readers import DOUBTS
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.targets import SHEET_PAGES, STORE_PAGES


@dataclass(frozen=True)
class SheetText:
    """A record's sheet as the checks take it: its text and pieces of text with where they sit, or
    ``None`` with why its quotes cannot be checked."""

    text: str | None
    items: list[Item] | None = None
    unchecked: str | None = None


def sheet_of(record: DatasheetRecord, data: bytes | str) -> SheetText:
    """The text of ``record``'s sheet from ``data``, its bytes or why they could not be had: none when
    the sheet has changed since it was read, or is a store page of a brand whose pages are not read."""
    if isinstance(data, str):
        return SheetText(None, unchecked=f"sheet not fetched ({data})")
    if fingerprint(data) != record["sheet"]["sha256"]:
        return SheetText(None, unchecked="the sheet has changed since it was read; scrape it again")
    if is_page(data) and record["brand"] not in STORE_PAGES | SHEET_PAGES:
        return SheetText(None, unchecked=f"a web page, and {record['brand']}'s store pages are not read")
    # A store page with no specifications has no text: its quotes are unchecked.
    return SheetText(sheet_text(data), None if is_page(data) else items_of(data))


def _from_cache(record: DatasheetRecord) -> SheetText:
    """``record``'s sheet from the cache alone; without its text when the cache does not hold it."""
    known = record["sheet"]["sha256"]
    if not cached(known):
        return SheetText(None, unchecked="not in the cache")
    return sheet_of(record, fetch_sheet(record["sheet"]["url"], known))


def recheck(
    published: list[DatasheetRecord],
    ofdb: Mapping[str, OfdbFilament],
    sheet: Callable[[DatasheetRecord], SheetText] | None = None,
) -> list[DatasheetRecord]:
    """Each of ``published`` that a value of now fails, with that value held back (checks.hold_back),
    as reading its sheet again would. ``sheet`` gives a record's sheet: by default from the cache."""
    changed: list[DatasheetRecord] = []
    for record in published:
        found = (sheet or _from_cache)(record)
        if found.text is None:
            continue
        problems = check(record, found.text, ofdb.get(record["filament"]), DOUBTS.get(record["brand"]), found.items)
        if problems:
            print(f"{record['brand']} {record['name']}: {len(problems)} values now fail; held back", flush=True)
            changed.append(hold_back(record, problems))
    return changed
