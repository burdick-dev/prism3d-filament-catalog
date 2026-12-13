"""One sheet read into a checked record: fetched, read by its maker's reader, matched to its filament,
and every value run through the checks (catalog.datasheets.checks). A sheet is a PDF, or a maker's
store page (catalog.datasheets.page)."""

import re

from catalog.datasheets.checks import OfdbFilament, check, hold_back
from catalog.datasheets.layout import items_of
from catalog.datasheets.page import is_page, page_text
from catalog.datasheets.pdf import fetch_sheet, fingerprint, text_of
from catalog.datasheets.readers import DOUBTS, Reader
from catalog.datasheets.record import DatasheetRecord, as_record
from catalog.datasheets.targets import STORE_PAGES, Target, for_filament, same_product

#: Why a store page with no specifications is held back: its filament's next page is tried, if it has one.
NO_SPECIFICATIONS = "the page lists no specifications; held back"


def read_sheet(target: Target, read: Reader, ofdb: OfdbFilament | None, today: str) -> DatasheetRecord | str:
    """One sheet, fetched and read on ``today``, or why it was not taken. A value that fails a check is held back."""
    data = fetch_sheet(target.url)
    if isinstance(data, str):
        return data
    return read_fetched(target, read, ofdb, today, data)


def read_fetched(
    target: Target, read: Reader, ofdb: OfdbFilament | None, today: str, data: bytes
) -> DatasheetRecord | str:
    """A sheet already fetched, read on ``today``, or why it was not taken."""
    digest = fingerprint(data)
    store_page = is_page(data)
    if store_page:
        if target.brand not in STORE_PAGES:
            return f"a web page, not a sheet, and {target.brand}'s store pages are not read; held back"
        page = page_text(data)
        if page is None:
            return NO_SPECIFICATIONS
        text, items = page, []
    else:
        text = text_of(data)
        if not re.search(r"[^\W\d_]{2}", text):
            # Drawn as pictures of its words, the sheet has no text a quote could be checked against.
            return "no text layer (its text is an image); held back"
        items = items_of(data)
    reading = read(text, items)
    if reading is None:
        return "not a template this reader knows; held back"
    if not (page_names(target, reading["title"]) if store_page else for_filament(target, reading["title"])):
        return f'the sheet is for "{reading["title"]}"; held back'
    record = as_record(reading, target.filament, target.brand, target.name, target.url, digest, today)
    return hold_back(record, check(record, text, ofdb, DOUBTS.get(target.brand)))


def page_names(target: Target, title: str) -> bool:
    """Whether a store page titled ``title``, its product's own name (catalog.datasheets.page), is
    ``target``'s filament: the title names every word of the filament's name, its material included.

    A sheet's file name may say what a PDF is for, but a page's address is not a name the maker gave
    the product, so it proves nothing. And a sheet's title may leave out the filament's own material,
    as Fiberlogy's "FiberSilk" does, but a store page's title always names its product's: a page
    whose title names none, such as "Filament 1.75mm", is not taken for the filament's.
    """
    return same_product(target.name, title, target.brand)
