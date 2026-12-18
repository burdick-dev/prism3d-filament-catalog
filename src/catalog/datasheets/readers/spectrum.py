"""Reads Spectrum's technical data sheets ("TECHNICAL DATA SHEET", prepared 2022 to 2025).

One template: the product's name, "MATERIAL PROPERTIES", a table of label, value and test method with
no header, then "GUIDELINE FOR PRINT SETTINGS*", a list of settings, each followed by footnotes in
small type. A description beside them is not read. The text layer reads the table column by column,
so its rows are rebuilt from where their text sits (catalog.datasheets.layout), and a row's quote
lists its cells apart by " | ". A row may stand under a label of its own, as "Notched, 3D printing"
under "Charpy impact strength": its quote starts with that label.

How a result's test piece was made, a sheet says row by row: in the row's label ("3D printing",
"injection moulding", "annealed") or in the footnote its stars, or its heading's, point to. A result
that depends on its test piece is kept only where that says the piece was printed, as four sheets do
for some of theirs. PLA Tough's "*3D printed horizontal (XY axis), at 100% infill" stands under a
table none of whose rows has a star, so it speaks of them all.

The Filament, Spectrum's second brand, has the same tables without the description or the footnotes,
so none of its results from test pieces is kept.
"""

import re
from typing import NamedTuple

from catalog.datasheets.layout import Item
from catalog.datasheets.record import Drying, Made, Range, Reading, num, reading
from catalog.datasheets.results import NOT_EXACT, keep, pass_over, take_as_made
from catalog.datasheets.rows import label_of, read_row
from catalog.datasheets.specimens import says_moulded
from catalog.datasheets.text import normalize, range_of, span_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

_SHEET = "TECHNICAL DATA SHEET"
_THE_FILAMENT = "THE FILAMENT "
_RESULTS = "MATERIAL PROPERTIES"
_SETTINGS = "GUIDELINE FOR PRINT SETTINGS*"
#: Where the description beside the tables starts, in points from the left.
_tables_end = 375
#: Pieces of text this close in height are one row.
_row_slack = 2
#: Type smaller than this is a raised digit, a unit's power, or a note inside a cell.
_raised = 7
#: Type smaller than this, starting with a star, is a footnote.
_small = 8
#: The sheet's date, the one thing that tells its versions apart.
_date = re.compile(r"Preparation date: (\d{2}-\d{2}-\d{4})")
_footnote = re.compile(r"^(\*+)\s*(.+)")
#: A label that only says more of the one above it: a load, "At break" or "Notched @ 23°C".
_continues = re.compile(r"^(?:@|\d|at\b|(?:un-?)?notched\b|tensile \()", re.IGNORECASE)
_printed = re.compile(r"\b3D print(?:ed|ing)\b")
#: The one direction a footnote gives, as the sheet words it.
_flat = re.compile(r"3D printed horizontal \(XY axis\)")
#: "*** at least 12h at 80 using a hot dry air oven", with or without its "°C".
_dry = re.compile(r"at least (\d+)h at (\d+)(?:°C)? using")
#: The settings read, by how their label starts. Some sheets give a setting for standard and for
#: high speed.
_settings = {
    "nozzle": re.compile(r"Nozzle temperature"),
    "bed": re.compile(r"Bed temperature"),
    "chamber": re.compile(r"Closed chamber"),
    "fan": re.compile(r"(?:Active cooling fan|Cooling)$"),
    "print_speed": re.compile(r"Print speed|Recommended printing speed"),
}


class Row(NamedTuple):
    """One result's row: its cells, after the label it stands under if it does, and everything the
    sheet says of its test piece, its label first."""

    cells: list[str]
    said: list[str]


def read_spectrum(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not Spectrum's template."""
    return _read(_titled(text), [item for item in items if item["page"] == 1 and item["x"] < _tables_end])


def read_the_filament(text: str, items: list[Item]) -> Reading | None:
    """A sheet of The Filament, Spectrum's second brand, or ``None`` when it is not its template:
    Spectrum's tables across the whole page, under the product's name, "THE FILAMENT PLA CF"."""
    name = next((line.strip() for line in text.split("\n") if line.startswith(_THE_FILAMENT)), None)
    read = None if name is None else reading(normalize(name), _dated(text))
    return _read(read, [item for item in items if item["page"] == 1])


def _read(read: Reading | None, left: list[Item]) -> Reading | None:
    """Takes the tables among ``left``, a page's text without its description, into ``read``."""
    results, settings = _top_of(left, _RESULTS), _top_of(left, _SETTINGS)
    if read is None or results is None or settings is None:
        return None
    _take_settings(read, _between(left, 0, settings))
    _take_results(read, _between(left, settings, results))
    return read


def _titled(text: str) -> Reading | None:
    """An empty reading under the product's name and the sheet's date; none when the text is not
    Spectrum's."""
    lines = text.split("\n")
    if lines[0].strip() != _SHEET or "spectrumfilaments.com" not in text:
        return None
    return reading(normalize(lines[1]).strip(), _dated(text))


def _dated(text: str) -> str | None:
    dated = _date.search(text)
    return dated[1] if dated else None


def _between(items: list[Item], bottom: float, top: float) -> list[Item]:
    """The text between two heights of the page."""
    return [item for item in items if bottom < item["y"] < top]


def _take_results(read: Reading, table: list[Item]) -> None:
    seen: set[str] = set()
    for row in _rows(_lines(table), _footnotes(table)):
        _take_row(read, row, seen)


def _top_of(items: list[Item], heading: str) -> float | None:
    """How high a heading stands; none when the sheet has no such heading."""
    return next((item["y"] for item in items if item["text"] == heading), None)


def _lines(items: list[Item]) -> list[list[str]]:
    """The table's rows, from the top, each its cells from left to right, without the footnotes
    and without a unit's power drawn as a raised digit of its own."""
    lines: list[list[Item]] = []
    for item in sorted(items, key=lambda item: -item["y"]):
        if item["h"] < _raised or _is_footnote(item):
            continue
        if lines and lines[-1][0]["y"] - item["y"] <= _row_slack:
            lines[-1].append(item)
        else:
            lines.append([item])
    return [[normalize(item["text"]) for item in sorted(line, key=lambda item: item["x"])] for line in lines]


def _is_footnote(item: Item) -> bool:
    return item["h"] < _small and _footnote.match(item["text"]) is not None


def _footnotes(items: list[Item]) -> dict[str, str]:
    """Each footnote's words, by its stars."""
    found = (_footnote.match(normalize(item["text"])) for item in items if _is_footnote(item))
    return {note[1]: note[2] for note in found if note is not None}


def _rows(lines: list[list[str]], footnotes: dict[str, str]) -> list[Row]:
    """Each result's row, with the label it stands under and what is said of its test piece."""
    starred = {mark for cells in lines for mark in _marks(cells)}
    #: A footnote no row points to speaks of the whole table.
    of_all = [note for mark, note in footnotes.items() if mark not in starred]
    rows: list[Row] = []
    heading: list[str] = []
    above: list[str] = []
    for cells in lines:
        if _is_heading(cells):
            heading, above = cells, []
        elif len(cells) == 1:
            above = cells
        else:
            if not _continues_row(cells[0]):
                above = []
            whole = [*above, *cells]
            notes = [footnotes[mark] for mark in _marks([*heading, *whole]) if mark in footnotes]
            rows.append(Row(whole, [" ".join([*above, cells[0]]), *notes, *of_all]))
    return rows


def _marks(cells: list[str]) -> list[str]:
    """The stars in a row, each run of them pointing to a footnote."""
    return re.findall(r"\*+", " ".join(cells))


def _is_heading(cells: list[str]) -> bool:
    """Whether a row heads a part of the table, as "Thermal Properties" or "Mechanical Properties
    (dry)": it names no result and gives no number."""
    return term_of(cells[0]) is None and not any(re.search(r"\d", cell) for cell in cells)


def _continues_row(label: str) -> bool:
    """Whether a label only says more of the one above it, naming no result itself."""
    return term_of(label) is None and _continues.match(label) is not None


def _take_row(read: Reading, row: Row, seen: set[str]) -> None:
    """Keeps a row's result, or leaves it out or lists it."""
    property = label_of(" ".join(row.cells))[0]
    if property is None:
        return
    quote = " | ".join(row.cells)
    if needs_printed_specimen(property):
        made = _made(row.said)
        if made != "printed":
            take_as_made(read, quote, made)
            return
        quote = _with_direction(quote, row.said)
    _keep_exact(read, quote, row.said, seen)


def _made(said: list[str]) -> Made | None:
    """How the pieces of a result that depends on them were made, as what the sheet says of its row
    says; ``None`` when it does not say."""
    if any("annealed" in each for each in said):
        return "annealed"
    if any(says_moulded(each) for each in said):
        return "moulded"
    return "printed" if any(_printed.search(each) for each in said) else None


def _with_direction(quote: str, said: list[str]) -> str:
    """A row's quote, with the footnote's words for how its piece lay when they give its direction."""
    flat = next((found[0] for each in said if (found := _flat.search(each))), None)
    return quote if flat is None else f"{quote} | {flat}"


def _keep_exact(read: Reading, quote: str, said: list[str], seen: set[str]) -> None:
    """Each result a row states, or the row listed as not one exact result."""
    taken = read_row(quote.replace(" | ", " "))
    if taken is None:
        pass_over(read, quote, NOT_EXACT)
    elif taken != "skip":
        for result in taken:
            if needs_printed_specimen(result["property"]):
                _add_specimen(read, said)
            keep(read, {**result, "source_quote": quote}, seen)


def _add_specimen(read: Reading, said: list[str]) -> None:
    """Adds a row's word that its piece was printed to the sheet's, each once."""
    quotes = [] if read["specimen"] is None else read["specimen"]["source_quote"].split("; ")
    for each in said:
        # A row under a label of its own says it in two cells, which the sheet does not run together.
        words = re.sub(r"^.*\) (?=(?:un)?notched)", "", each, flags=re.IGNORECASE)
        if _printed.search(words) and words not in quotes:
            quotes.append(words)
    read["specimen"] = {"process": "printed", "source_quote": "; ".join(quotes)}


def _take_settings(read: Reading, items: list[Item]) -> None:
    rows = [cells for cells in _lines(items) if len(cells) > 1]
    for name, label in _settings.items():
        read[name] = span_of([_range(cells[1]) for cells in rows if label.match(cells[0])])  # type: ignore[literal-required]
    smallest = span_of([_range(cells[1]) for cells in rows if cells[0] == "Recommended nozzle"])
    read["min_nozzle"] = None if smallest is None else smallest["min"]
    read["drying"] = _drying(list(_footnotes(items).values()))


def _range(value: str) -> Range | None:
    """A setting's range: "YES (up to 100%)" is only its highest, as is "do 100%", "up to" in Polish."""
    return range_of(re.sub(r"\b(?:up to|do)\b", "<", value, flags=re.IGNORECASE))


def _drying(footnotes: list[str]) -> Drying | None:
    """The temperature and hours of the sheet's one drying footnote: "at least 12h" is kept as 12."""
    found = next((found for note in footnotes if (found := _dry.search(note))), None)
    return None if found is None else {"temperature": num(float(found[2])), "hours": num(float(found[1]))}
