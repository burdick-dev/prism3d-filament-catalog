"""One sheet read into a checked record: fetched, read by its maker's reader, matched to its filament,
and every value run through the checks (catalog.datasheets.checks). A sheet is a PDF, or a maker's
store page (catalog.datasheets.page)."""

import re

from catalog.datasheets.checks import OfdbFilament, check, hold_back
from catalog.datasheets.decisions import Decision, decided
from catalog.datasheets.layout import Item, items_of
from catalog.datasheets.page import is_page, page_text
from catalog.datasheets.pdf import fetch_sheet, fingerprint, has_words, text_of
from catalog.datasheets.readers import DOUBTS, Reader
from catalog.datasheets.record import Columns, DatasheetRecord, Reading, as_record
from catalog.datasheets.targets import (
    OWN_SITES,
    SHEET_PAGES,
    STORE_PAGES,
    Target,
    for_filament,
    on_own_site,
    same_product,
)

#: Why a store page with no specifications is held back: its filament's next page is tried, if it has one.
NO_SPECIFICATIONS = "the page lists no specifications; held back"
#: Why a store page that led to a file is not read: a store page is read from the page, and a PDF it
#: redirects to, perhaps on another site, is not the sheet the store names.
NOT_THE_PAGE = "the store page led to a file, not a page; held back"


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
    store_page = is_page(data)
    if target.store_page and not store_page:
        return NOT_THE_PAGE
    found = _text_and_items(target, data, store_page)
    if isinstance(found, str):
        return found
    text, items = found
    reading = _for_target(target, read(text, items), store_page, decided(target.decisions, fingerprint(data)))
    if isinstance(reading, str):
        return reading
    record = as_record(reading, target.filament, target.brand, target.name, target.url, fingerprint(data), today)
    return hold_back(record, check(record, text, ofdb, DOUBTS.get(target.brand), items))


#: Why a sheet with no word to read is held back.
NO_TEXT = "no text, in its text layer or as OCR reads it; held back"


def _text_and_items(target: Target, data: bytes, store_page: bool) -> tuple[str, list[Item]] | str:
    """A sheet's text and its pieces of text with where they sit, or a store page's specifications;
    else why it was held back."""
    if (unread := _not_its_sheet(target, store_page)) is not None:
        return unread
    if store_page:
        return _page_of(target, data)
    text = text_of(data)
    if not has_words(text):
        # Neither its text layer nor OCR has a word a quote could be checked against.
        return NO_TEXT
    return text, items_of(data)


def _not_its_sheet(target: Target, store_page: bool) -> str | None:
    """Why a sheet of a brand held to its own website (``OWN_SITES``) is not one of its sheets, or
    ``None``: it is off that website, or it is not a web page, as every one of that brand's sheets
    is, as a link on the site that redirects to a PDF elsewhere would not be."""
    if not on_own_site(target.brand, target.url):
        return f"off {target.brand}'s own website ({OWN_SITES[target.brand]}); held back"
    if target.brand in OWN_SITES and not store_page:
        return f"not a web page, as {target.brand}'s sheets are; held back"
    return None


def _page_of(target: Target, data: bytes) -> tuple[str, list[Item]] | str:
    """A web page's specifications as text, for a brand whose pages are read; else why it was held back."""
    if target.brand not in STORE_PAGES | SHEET_PAGES:
        return f"a web page, not a sheet, and {target.brand}'s store pages are not read; held back"
    page = page_text(data)
    return NO_SPECIFICATIONS if page is None else (page, [])


def _for_target(
    target: Target, read_as: Reading | Columns | None, store_page: bool, decision: Decision | None = None
) -> Reading | str:
    """The reading of ``target``'s filament: the sheet's, when its title is the filament's, or its
    column of a sheet for a product line; else why the sheet was held back. A ``decision`` on the
    sheet settles whether it is the filament's, whatever its title says."""
    if decision is not None and not decision["covers"]:
        return f'reviewed: not a sheet for "{target.name}"; held back'
    if read_as is None:
        return "not a template this reader knows; held back"
    if isinstance(read_as, Columns):
        column = _column_of(target, read_as, decision)
        return f'the sheet has no column for "{target.name}"; held back' if column is None else column
    if decision is not None:
        return read_as
    if not (page_names(target, read_as["title"]) if store_page else for_filament(target, read_as["title"])):
        return f'the sheet is for "{read_as["title"]}"; held back'
    return read_as


def _column_of(target: Target, columns: Columns, decision: Decision | None) -> Reading | None:
    """The column decided to be ``target``'s, or the one its name picks when no decision names one."""
    if decision is not None and "column" in decision:
        return columns.readings.get(decision["column"])
    return column_for(target, columns)


def column_for(target: Target, columns: Columns) -> Reading | None:
    """The column of a sheet for a product line that is ``target``'s filament, by the words of its name.

    The name must give the product line, "Panchroma". A column is the filament's when its name holds
    the column's name, as "Dual Panchroma Matte PLA" holds "Matte", or names a product the maker puts
    in it, as "Panchroma Glow PLA" is in "Others"; the plain column is the filament's when its name
    says nothing beyond the line and its material, as "Panchroma PLA". A name with a word no column
    has, as "Gradient Panchroma PLA", has no column. Nor does a filament whose recorded material is
    not the column's, as a "Panchroma PLA" the database files as PETG: the sheet is not for it. A
    brand that is the product line itself, as "Panchroma", need not be in its filaments' names.
    """
    words = _words(target.name) | (_words(target.brand) & {columns.product.lower()})
    if columns.product.lower() not in words:
        return None
    named = _named(words, columns)
    if len(named) > 1 or not _of_material(target, columns, next(iter(named), None)):
        return None
    if named:
        # A column the maker puts a product in may be missing from the sheet as read.
        return columns.readings.get(named.pop())
    if columns.plain is None:
        return None
    plain = {columns.product.lower(), columns.plain, *_words(columns.material)}
    return columns.readings[columns.plain] if words <= plain else None


def _words(name: str) -> set[str]:
    """The words of a name, in lower case."""
    return set(re.findall(r"[a-z0-9]+", name.lower()))


def _of_material(target: Target, columns: Columns, column: str | None) -> bool:
    """Whether ``target``'s filament is of the material of ``column``, the line's unless the column has
    its own, or of none the database records."""
    material = columns.material if column is None else columns.materials.get(column, columns.material)
    return target.material is None or _words(target.material) == _words(material)


def _named(words: set[str], columns: Columns) -> set[str]:
    """The columns other than the plain one that a name of ``words`` names: by a column's own name,
    or by a product the maker puts in it."""
    named = {name for name in columns.readings if name != columns.plain and name in words}
    return named | {column for member, column in columns.members.items() if _words(member) <= words}


def page_names(target: Target, title: str) -> bool:
    """Whether a store page titled ``title``, its product's own name (catalog.datasheets.page), is
    ``target``'s filament: the title names every word of the filament's name, its material included.

    A sheet's file name may say what a PDF is for, but a page's address is not a name the maker gave
    the product, so it proves nothing. And a sheet's title may leave out the filament's own material,
    as Fiberlogy's "FiberSilk" does, but a store page's title always names its product's: a page
    whose title names none, such as "Filament 1.75mm", is not taken for the filament's. A page we
    found may be the filament's by the name the maker's other page gives it (``Found``).
    """
    names = [title, *([target.named] if target.named else [])]
    return any(same_product(target.name, each, target.brand) for each in names)
