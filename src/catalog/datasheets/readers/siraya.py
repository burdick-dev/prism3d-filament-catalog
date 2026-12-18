"""Reads Siraya Tech's data sheets: the "… TDS" pages of its website, each a filament's data sheet.

The page's text (catalog.datasheets.page) gives each table's row as a line, its cells apart by
" | ". A page has one or more tables of properties under a header, "Mechanical Properties | Value |
Method", often one of specifications with the filament's density, then its print settings, in a
table on most pages and in sentences on a few. The page has no version.

No page says its test pieces were printed but the foaming Roamr's, so a result that depends on its
piece is kept only where its row names its direction: "(X-Y)", "Tested on X/Y axis" or "Break Z". A
table with a column of annealed pieces is read without it.

A foaming filament's tables give a value for each temperature it was printed at, its density and
strength falling by half from the coolest to the hottest. None of them is the filament's one
result, so they are left out; "Printed Part Density" is the print's, not the filament's.
"""

import re

from catalog.datasheets.record import Drying, Range, Reading, num, reading
from catalog.datasheets.results import leave_out, take_as_made, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import needs_printed_specimen

#: Why a foaming filament's results are left out.
FOAMED = "one of several, each printed at its own temperature: the filament foams more the hotter it is printed"

_title = re.compile(r"^(?P<name>.+?)(?: Filament)? TDS$")
#: The first cell of a table whose rows may be results.
_header = re.compile(r"^(?:(?:(?:Mechanical|Other|Material) )?Properties\b|Specifications? \|)")
#: What makes a table a foaming filament's: "Print @ 240C" in its header, or a row of temperatures.
_foamed = re.compile(r"\| Print @ \d+|^Print Temp \|")
_annealed = re.compile(r"\bannealed\b", re.IGNORECASE)
#: A cell that says nothing.
_empty = frozenset({"", "-", "/"})

#: The settings, by their row's label.
_settings = {
    "nozzle": re.compile(r"(?:Extrusion |Recommended )?nozzle temp(?:erature)?", re.IGNORECASE),
    "bed": re.compile(r"(?:Recommended )?(?:build plate|bed) temp(?:erature)?", re.IGNORECASE),
    "chamber": re.compile(r"Enclosure temperature", re.IGNORECASE),
    "fan": re.compile(r"Cooling fans?(?: speed)?", re.IGNORECASE),
    "print_speed": re.compile(r"Print speed", re.IGNORECASE),
}
#: The settings a page gives in a sentence, where no row does.
_sentences = {
    "nozzle": re.compile(r"extrusion temperatures range from (\d+°C to \d+)°C"),
    "bed": re.compile(r"heated bed temperature (?:between|ranging from) (\d+°C (?:and|to) \d+)°C"),
    "chamber": re.compile(r"heated chamber, (?:set it to|maintain temperatures between) (\d+-\d+)°C"),
    "print_speed": re.compile(r"printed at speeds between (\d+ and \d+) mm/s"),
}
_nozzle_size = re.compile(r"(?:Recommended )?nozzle(?: diameter| size)?", re.IGNORECASE)
#: The smallest of "0.4-1.0mm", "≥ 0.2 mm", "0.4mm or larger".
_smallest = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm|-)")
#: "Dry at 100°C for 4-6 hours", or "50°C - 65°C for 4-6 hours" with its lowest temperature.
_dry = re.compile(r"(?:(\d+)(?:°C)?\s*-\s*)?(\d+)°C for (?:at least )?\d")


def read_siraya(text: str) -> Reading | None:
    """A page's text, or ``None`` when it is not one of Siraya Tech's data sheets."""
    lines = normalize(text).replace("−", "-").split("\n")
    titled = _title.match(lines[0])
    if titled is None or not any(_header.match(line) for line in lines):
        return None
    read = reading(titled["name"], None)
    seen: set[str] = set()
    for table in _tables(lines):
        _take_table(read, table, seen)
    # Not specimens.says_moulded: the "injection-molded look" a page promises is of sanded parts.
    keep_printed(read)
    _take_settings(read, lines)
    return read


def _tables(lines: list[str]) -> list[list[str]]:
    """Each table whose rows may be results, its header first: a line that is no row ends one, and
    another header starts the next."""
    tables: list[list[str]] = []
    inside = False
    for line in lines:
        if " | " not in line:
            inside = False
        elif _header.match(line):
            tables.append([line])
            inside = True
        elif inside:
            tables[-1].append(line)
    return tables


def _take_table(read: Reading, table: list[str], seen: set[str]) -> None:
    """A table's results into ``read``."""
    if any(_foamed.search(line) for line in table):
        for row in table[1:]:
            _leave_out_result(read, row, FOAMED)
        return
    header = table[0].split(" | ")
    annealed = next((at for at, cell in enumerate(header) if _annealed.search(cell)), None)
    for row in table[1:]:
        cells = row.split(" | ")
        if annealed is not None and annealed < len(cells):
            cells = _without_annealed(read, cells, annealed)
        take_row(read, _joined(cells), seen)


def _without_annealed(read: Reading, cells: list[str], annealed: int) -> list[str]:
    """A row's cells but the ``annealed`` one, whose value, if it has one, is kept as a row of its own,
    labelled annealed."""
    if cells[annealed] not in _empty:
        row = _joined([cells[0], *cells[annealed:]])
        property = label_of(row)[0]
        # A property of the plastic itself is read from the row's own column.
        if property is not None and needs_printed_specimen(property):
            take_as_made(read, row, "annealed")
    return cells[:annealed] + cells[annealed + 1 :]


def _leave_out_result(read: Reading, row: str, reason: str) -> None:
    """A row left out for ``reason``, when it names a result the catalog keeps."""
    if label_of(row)[0] is not None:
        leave_out(read, row, reason)


def _joined(cells: list[str]) -> str:
    """A row's label and value, and what its other cells say, if anything."""
    return " | ".join([*cells[:2], *(cell for cell in cells[2:] if cell.strip() not in _empty)])


def _take_settings(read: Reading, lines: list[str]) -> None:
    """The print settings: each from the first row that gives it, or else from its sentence."""
    rows = [line.split(" | ") for line in lines if " | " in line]
    for name, label in _settings.items():
        values = (_range(cells[1]) for cells in rows if label.fullmatch(cells[0]))
        found = next((value for value in values if value is not None), None)
        read[name] = found or _said(name, lines)  # type: ignore[literal-required]
    read["min_nozzle"] = _min_nozzle(rows + [line.split(": ", 1) for line in lines if ": " in line])
    read["drying"] = _drying(lines)


def _said(name: str, lines: list[str]) -> Range | None:
    """A setting from the sentence that gives it, if one does."""
    sentence = _sentences.get(name)
    found = None if sentence is None else next((found for line in lines if (found := sentence.search(line))), None)
    return None if found is None else _range(found[1])


def _range(value: str) -> Range | None:
    """A setting's range, however it is written: "250°C to 270°C", "30 mm/s up to 300 mm/s" or "230 and
    260". A fan that is "Off" is at 0, and "Off or run very low (10-20%)" starts there."""
    plain = re.sub(r"\s*(?:°C|mm/s|%)", "", value)
    found = range_of(re.sub(r"(?<=\d)\s+(?:(?:up )?to|and)\s+(?=\d)", "-", plain))
    if re.match(r"off\b", value, re.IGNORECASE):
        return {"min": 0, "max": 0 if found is None else found["max"]}
    return found


def _min_nozzle(rows: list[list[str]]) -> float | None:
    """The smallest nozzle the first row to give a size names."""
    sizes = (_smallest.search(cells[1]) for cells in rows if _nozzle_size.fullmatch(cells[0]))
    return next((num(float(size[1])) for size in sizes if size is not None), None)


def _drying(lines: list[str]) -> Drying | None:
    """The drying temperature, when the first the page gives is one number and not a range, as most
    are. Its hours are always a range, "4-6 hours"."""
    found = next((found for line in lines if (found := _dry.search(line))), None)
    return None if found is None or found[1] is not None else {"temperature": num(float(found[2])), "hours": None}
