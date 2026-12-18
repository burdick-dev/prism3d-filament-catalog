"""Reads kexcelled's "Technical Data Sheet" (one template).

Its results are ranges, "20~30g/10min". "MATERIAL PROPERTIES" are rows of a label, a value and a
method, a footnote's number after the label: footnote 2 gives the heat deflection's load,
"0.45MPa". Its tensile, impact and flexural tests are tables of three columns, by how the pieces
were printed: "X,Y-axis" flat (X-Y), "X,Z-axis" on edge, and "Z,X-axis" upright (Z). The sheet
says "All test specimens were printed". A piece on its edge is loaded along its layers too, so its
column is held back beside the flat one's X-Y. The flexural table calls its strength "Maximum force",
which names no result outside that table, so those rows are left out too. Each cell is quoted with its
row's label, unit and column heading, as "Tensile strength | (Mpa) | 32~36 | X,Y-axis".
"""

import re

from catalog.datasheets.record import Direction, Range, Reading, Specimen, reading
from catalog.datasheets.results import NOT_EXACT, keep, leave_out, pass_over, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import group_of, normalize, range_of

_title = re.compile(r"^Trade name (.+)$", re.MULTILINE)
_version = re.compile(
    r"^Product code: Revision Number: Revision date: TDS No\.:\n.+ (\d+) \d\d/\d\d/\d{4} \S+$", re.MULTILINE
)
_properties = re.compile(r"^MATERIAL PROPERTIES Test Method\n(.+?)\n(?:Odor|Solubility|1\.)", re.MULTILINE | re.DOTALL)
#: A footnote's number after a label, as "(MFR) 1 20~30" or "(HDT)2 91°C".
_footnote = re.compile(r"(?<=\))\s?(\d)(?= )")
_note = re.compile(r"^(\d)\. ?test conditions: ?(.+)$", re.MULTILINE)
_printed = re.compile(r"^All test specimens were printed using a$", re.MULTILINE)
#: A row of a test's table: its label with its unit in brackets, and a cell for each column.
_column_row = re.compile(r"^(?P<label>[A-Za-z][A-Za-z ]+?)\d?\s?(?P<unit>\([^)]+\)) (?P<cells>\S+ \S+ \S+)$")
#: Each column's direction, by its heading: flat, on edge (held back), and upright.
_columns: list[tuple[Direction | None, str]] = [("XY", "X,Y-axis"), (None, "X,Z-axis"), ("Z", "Z,X-axis")]
ON_EDGE = "printed on edge (X,Z-axis): the flat pieces' result is kept as X-Y"
MAXIMUM_FORCE = '"Maximum force", the flexural strength only by the table it is in'


def read_kexcelled(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text).replace("™", "")
    title, properties = _title.search(text), _properties.search(text)
    if title is None or properties is None:
        return None
    read = reading(title[1], group_of(_version, text), _specimen_of(text))
    notes = dict(_note.findall(text))
    seen: set[str] = set()
    for line in properties[1].splitlines():
        _take_property(read, line, notes, seen)
    for line in text.splitlines():
        if found := _column_row.match(line):
            _take_columns(read, found, seen)
    keep_printed(read)
    _take_settings(read, text)
    return read


def _take_property(read: Reading, line: str, notes: dict[str, str], seen: set[str]) -> None:
    """A "MATERIAL PROPERTIES" row, without its footnote's number, quoted as its label and the rest
    apart; a heat deflection's footnote gives its load, and is quoted with it."""
    footnote = _footnote.search(line)
    if footnote is None:
        take_row(read, line, seen)
        return
    quote = f"{line[: footnote.start()]} | {line[footnote.end() :].strip()}"
    row = quote.replace(" | ", " ")
    note = notes.get(footnote[1], "")
    if "MPa" in note:
        quote = f"{quote}; {footnote[1]}. test conditions:{note}"
        row = f"{row} {note.split(';')[0]}"
    _take_quoted(read, quote, row, seen)


def _take_columns(read: Reading, found: re.Match[str], seen: set[str]) -> None:
    """A row of a test's table: the flat and upright columns kept in their directions, the on-edge one,
    and "Maximum force", held back."""
    label = found["label"].strip()
    for cell, (direction, heading) in zip(found["cells"].split(), _columns, strict=True):
        quote = f"{label} | {found['unit']} | {cell} | {heading}"
        row = quote.replace(" | ", " ").replace("Maximum force", "Flexural strength")
        held = MAXIMUM_FORCE if label == "Maximum force" else ON_EDGE if direction is None else None
        if held is None:
            _take_quoted(read, quote, row, seen)
        elif read_row(row) != "skip":
            leave_out(read, quote, held, row=row)


def _take_quoted(read: Reading, quote: str, row: str, seen: set[str]) -> None:
    """The results read from ``row``, each quoting ``quote``, the sheet's own words for it."""
    taken = read_row(row)
    if taken == "skip":
        return
    if taken is None:
        pass_over(read, quote, NOT_EXACT, row=row)
        return
    for result in taken:
        keep(read, {**result, "source_quote": quote}, seen)


def _specimen_of(text: str) -> Specimen | None:
    found = _printed.search(text)
    return None if found is None else {"process": "printed", "source_quote": found[0]}


def _take_settings(read: Reading, text: str) -> None:
    """The "GUIDELINE FOR PRINT SETTINGS"."""

    def setting(label: str) -> Range | None:
        found = re.search(rf"^{label} ?(.+)$", text, re.MULTILINE)
        # "250~290°C", and "0%~60%", whose first "%" would end the range.
        return None if found is None else range_of(found[1].replace("~", "-").replace("%", ""))

    read["nozzle"] = setting("Nozzle temperature")
    read["bed"] = setting("Bed temperature")
    read["fan"] = setting(r"Active cooling fan ON,")
    read["print_speed"] = setting("Print speed")
