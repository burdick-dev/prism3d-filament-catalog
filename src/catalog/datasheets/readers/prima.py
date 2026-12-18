"""Reads Prima Creator's technical data sheets of its PrimaSelect and PrimaValue filaments.

One template, its supplier Kexcelled's under Prima's name: "GUIDELINE FOR PRINT SETTINGS", a list;
"MATERIAL PROPERTIES Test Method", a table whose test conditions are footnotes; then a table for each
mechanical test. The sheet's title is the product, "Select PLA Satin", which the maker sells as
"PrimaSelect PLA Satin"; its "Trade name" is the supplier's name for it.

Only the mechanical tests say their pieces were printed, so Vicat, in the table before them, is
labelled as not said; heat deflection, whose load only a footnote gives, is held back. Every
mechanical result is a range or a bound, such as "36~42", kept with its ends.

A sheet whose trade name is of another plastic than its title is not read: PC-CF's is for "PET CF10".
"""

import re

from catalog.datasheets.record import Range, Reading, Specimen, reading
from catalog.datasheets.results import leave_out, take_as_made, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import needs_printed_specimen

_PROPERTIES = "MATERIAL PROPERTIES Test Method"
_product = re.compile(r"(?:Select|Value) (?:Flex )?(?P<plastic>[A-Z]+).*")
_trade = re.compile(r"Trade name THE K\d(?:™|TM) (?P<plastic>[A-Z]+)")
#: The line under "Product code: Revision Number: …": the trade name, its revision, date and number.
_revision = re.compile(r"THE K\d.* (\d\d) (\d+/\d\d/\d{4}) KT\d+")
_printed = re.compile(r"All test specimens were printed")
_tests = re.compile(r"MECHANICAL PROPERTIES ?\|")
#: What ends a table: a footnote, the next heading, or the foot of the page.
_table_end = re.compile(r"\d\. ?(?:test conditions|notch type)|TECHNICAL DATA SHEET|FILAMENT SPECIFICATION|- \d -")
#: The footnote's mark on a label, as in "Heat deflection temperature(HDT)2 55°C".
_mark = re.compile(r"(?<=\))\s?\d(?= )")
#: Why a heat deflection is held back: its load is in a footnote, apart from its row.
FOOTNOTED_LOAD = "a heat deflection whose load only a footnote gives, which its quote cannot be checked with"
#: The load of the heat deflection footnote, "2. test conditions:0.45MPa;120°C/h."
_load = re.compile(r"2\. ?test conditions: ?(\d\.\d+ ?MPa)")
_settings = {
    "nozzle": "Nozzle temperature ",
    "bed": "Bed temperature ",
    "chamber": "Chamber temperature ",
    "fan": "Active cooling fan ",
    "print_speed": "Print speed ",
}


def read_prima(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    product = _product_of(lines)
    if product is None or _PROPERTIES not in lines:
        return None
    read = reading(f"Prima{product}", _version_of(lines), _specimen_of(text))
    for name, label in _settings.items():
        read[name] = _setting(lines, label)  # type: ignore[literal-required]
    _take_results(read, lines)
    return read


def _product_of(lines: list[str]) -> str | None:
    """The sheet's title; none when it has none, or its trade name is of another plastic. The last
    is the one the page shows: PrimaValue's is drawn over the "Select PLA" it was made from."""
    titles = [found for line in lines if (found := _product.fullmatch(line))]
    trade = next((found for line in lines if (found := _trade.match(line))), None)
    if not titles or trade is None or trade["plastic"] != titles[-1]["plastic"]:
        return None
    return titles[-1][0]


def _version_of(lines: list[str]) -> str | None:
    found = next((found for line in lines if (found := _revision.fullmatch(line))), None)
    return None if found is None else f"{found[1]} ({found[2]})"


def _specimen_of(text: str) -> Specimen | None:
    said = _printed.search(text)
    return None if said is None else {"process": "printed", "source_quote": said[0]}


def _setting(lines: list[str], label: str) -> Range | None:
    """The range after a setting's label on its line; a fan that is "OFF" is at 0."""
    value = next((line.removeprefix(label) for line in lines if line.startswith(label)), "")
    # "ON,50%~100%" gives each end its unit.
    return {"min": 0, "max": 0} if value == "OFF" else range_of(value.replace("%~", "~"))


def _take_results(read: Reading, lines: list[str]) -> None:
    seen: set[str] = set()
    load = next((f" {found[1]}" for line in lines if (found := _load.match(line))), "")
    for row in _rows_of(lines, re.compile(re.escape(_PROPERTIES))):
        property = label_of(row)[0]
        if property == "heat_deflection":
            # Read with its load, which only its footnote gives, so its quote cannot be checked alone.
            leave_out(read, row, FOOTNOTED_LOAD, row=_mark.sub("", row) + load)
        elif property is not None and needs_printed_specimen(property):
            # The sheet does not say how its pieces were made.
            take_as_made(read, row, None, row=_mark.sub("", row))
        else:
            take_row(read, row, seen)
    for row in _rows_of(lines, _tests):
        take_row(read, row, seen)


def _rows_of(lines: list[str], header: re.Pattern[str]) -> list[str]:
    """The rows of every table under a line ``header`` matches: none wraps onto a second line."""
    rows: list[str] = []
    in_table = False
    for line in lines:
        if header.match(line):
            in_table = True
        elif _table_end.match(line) or _tests.match(line):
            in_table = False
        elif in_table:
            rows.append(line)
    return rows
