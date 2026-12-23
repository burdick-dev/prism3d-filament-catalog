"""Reads Siddament's technical data sheets, of its first range, its V2 range and Nature3D's filaments.

Four contents, each a table of one row to a line:

- The first range's: "Property Test Method Unit Typical Value" and a list of print parameters. Each
  says its pieces were injection-moulded, so only density is kept of its results.
- V2's: "Property Value Unit Test Method", its print temperatures among the results. It does not say
  how its pieces were made, but its rows name a direction, "(XY)" or "(Z)", and those are kept.
- The Nature3D ASA-CF's: the first range's table, whose pieces a table of their own says how to print.

- V2's newer "Rev 2": "PROPERTY VALUE UNIT METHOD" for the plastic and the print temperatures, then
  a mechanical table with a column for X-Y and one for Z, whose note says how each was printed. Its
  rows do not name their direction, so each result is quoted with the table's header, which does,
  as "<header> | <row>".

A sheet that is a safety data sheet or a compliance summary instead, as two of V2's links are, is not read.
"""

import re
from collections.abc import Set

from catalog.datasheets.record import Direction, Drying, Range, Reading, Specimen, num, reading
from catalog.datasheets.results import keep, not_read, pass_over, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed, says_moulded
from catalog.datasheets.text import normalize, range_of

_maker = re.compile(r"SIDDAMENT(?: V2| × NATURE3D)?")
_kind = re.compile(r"Technical Data Sheet(?: \(TDS\))?")
_headers = frozenset({"Property Test Method Unit Typical Value", "Property Value Unit Test Method"})
#: What ends a table: the next heading, the note under it, or the foot of the page.
_table_end = re.compile(r"[A-Z ]{8,}$|Values are typical|Siddament Pty Ltd")
#: "PETG+ · V1.0", under the sheet's title: the product and the version.
_versioned = re.compile(r"(?P<name>.+) · (?P<version>[Vv]\d\S*)")
_printed = re.compile(r"Conditions used to print the test specimens for the values reported on Page 1")

_rev2 = "V2 RANGE TECHNICAL DATA SHEET"
_issued = re.compile(r"SD-V2-\S+-TDS · (Rev \d+) · Issued (.+)")
_values_header = "PROPERTY VALUE UNIT M E T H O D"
_directions_header = "PROPERTY XY Z UNIT M E T H O D"
_directions: tuple[Direction, Direction] = ("XY", "Z")
#: A cell of the table with a column per direction: a result, or the dash of one not given.
_cell = r"\d+(?:\.\d+)?(?: ± \d+(?:\.\d+)?)?|-"
_two_columns = re.compile(rf"(?P<label>.+?) (?P<XY>{_cell}) (?P<Z>{_cell}) (?P<rest>\D.*)")
_flat_and_upright = re.compile(r"XY: printed flat on the bed\. Z: tested across the layers\.")
#: What ends a Rev 2 table: the next page, a heading, spaced out, or the note under it.
_rev2_end = re.compile(r".* TDS · Rev \d|(?:[A-Z] ){4}|XY: ")

_settings = {
    "nozzle": re.compile(r"(?:Nozzle|Print) temperature (\d.*)"),
    "bed": re.compile(r"(?:Print b|B)ed temperature (\d.*)"),
    "fan": re.compile(r"(?:Model c|C)ooling fan (\d.*)"),
    "print_speed": re.compile(r"Print(?:ing)? speed (\d.*)"),
}
_nozzle_size = re.compile(r"Nozzle diameter Ø?(\d+(?:\.\d+)?)\D")
#: "dry at 50°C for 2-4 hours" or "at 80°C for at least 5 hours"; "70-80°C" is a range, not one temperature.
_dry = re.compile(
    r"\bdry (?:the filament )?(?:in a dryer )?at (\d+)°C for (?:at least )?(\d+)(-\d+)? hours", re.IGNORECASE
)


def read_siddament(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is none of these."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    if _rev2 in lines[:-1]:
        return _read_rev2(lines)
    if len(lines) < 3 or not _maker.fullmatch(lines[0]) or not _kind.fullmatch(lines[1]):
        return None
    rows = _rows_of(lines, _headers, _table_end)
    if not rows:
        return None
    versioned = _versioned.fullmatch(lines[2])
    name, version = (lines[2], None) if versioned is None else (versioned["name"], versioned["version"])
    read = reading(name, version, _specimen_of(text, _printed))
    seen: set[str] = set()
    for row in rows:
        take_row(read, row, seen)
    keep_printed(read, says_moulded(text))
    _take_settings(read, _parameters(lines))
    read["drying"] = _drying(" ".join(lines))
    return read


def _read_rev2(lines: list[str]) -> Reading | None:
    """A V2 sheet from its second revision on."""
    issued = next((found for line in lines if (found := _issued.fullmatch(line))), None)
    if issued is None or _values_header not in lines:
        return None
    text = "\n".join(lines)
    name = lines[lines.index(_rev2) + 1]
    read = reading(name, f"{issued[1]} ({issued[2]})", _specimen_of(text, _flat_and_upright))
    seen: set[str] = set()
    for row in _rows_of(lines, {_values_header}, _rev2_end):
        take_row(read, row, seen)
    for row in _rows_of(lines, {_directions_header}, _rev2_end):
        _take_directions(read, row, seen)
    keep_printed(read)
    _take_settings(read, lines)
    read["drying"] = _drying(" ".join(lines))
    return read


def _take_directions(read: Reading, row: str, seen: set[str]) -> None:
    """Both results of a row of the table with a column per direction, each as its column's."""
    quote = f"{_directions_header} | {row}"
    cells = _two_columns.fullmatch(row)
    if cells is None:
        pass_over(read, quote, "its cells are not the table's columns")
        return
    for direction in _directions:
        if cells[direction] == "-":
            continue
        text = f"{cells['label']} {cells[direction]} {cells['rest']}"
        taken = read_row(text)
        if not isinstance(taken, list):
            not_read(read, quote, text)
            return
        for result in taken:
            keep(read, {**result, "direction": direction, "source_quote": quote}, seen)


def _specimen_of(text: str, statement: re.Pattern[str]) -> Specimen | None:
    said = statement.search(text)
    return None if said is None else {"process": "printed", "source_quote": said[0]}


def _rows_of(lines: list[str], headers: Set[str], end: re.Pattern[str]) -> list[str]:
    """The rows of every table under one of ``headers``, to the line that ends it: none wraps onto a second line."""
    rows: list[str] = []
    in_table = False
    for line in lines:
        if line in headers:
            in_table = True
        elif end.match(line):
            in_table = False
        elif in_table:
            rows.append(line)
    return rows


def _parameters(lines: list[str]) -> list[str]:
    """The lines the print settings are among: those after the heading of their list, past the
    settings the test pieces were printed at, or all of V2's, which has no such list."""
    start = next((at for at, line in enumerate(lines) if line.startswith("RECOMMENDED PRINT")), 0)
    return lines[start:]


def _take_settings(read: Reading, lines: list[str]) -> None:
    for name, setting in _settings.items():
        read[name] = _range(setting, lines)  # type: ignore[literal-required]
    sizes = (_nozzle_size.match(line) for line in lines)
    read["min_nozzle"] = next((num(float(size[1])) for size in sizes if size is not None), None)


def _range(setting: re.Pattern[str], lines: list[str]) -> Range | None:
    return next((range_of(found[1]) for line in lines if (found := setting.match(line))), None)


def _drying(text: str) -> Drying | None:
    """The drying temperature, and the hours when they are not a range."""
    found = _dry.search(text)
    if found is None:
        return None
    return {"temperature": num(float(found[1])), "hours": None if found[3] else num(float(found[2]))}
