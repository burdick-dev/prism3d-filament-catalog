"""Reads Anycubic's technical data sheets (version 3.0).

One template: the version, the product's name under "Product Name:", then tables headed "Property
Testing Method Unit Typical Value", and the recommended printing parameters. A mechanical row's method
and value stand on the lines under its label, so a line naming a property starts a row and the
lines under it continue it.

Every sheet says "*All data are based on printed test samples", so its heat deflection and Vicat
are kept too; each mechanical row names its direction, "(X-Y)" or "(Z)". High Speed PLA gives a
print speed for each range of nozzle temperatures, read as one range. The drying temperature and
hours are always ranges, so neither is kept, and no sheet lists a smallest nozzle.
"""

import re

from catalog.datasheets.record import Range, Reading, Specimen, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of, rows_of, span_of

_HEADER = "Property Testing Method Unit Typical Value"
_PRODUCT = "Product Name:"
_version = re.compile(r"Version: (\S+)")
_printed = re.compile(r"All data are based on printed test samples")
#: What ends a table: its footnote, the next table's heading, or the next page's version.
_table_end = re.compile(r"\*|Mechanical Properties$|Version:")
#: A property's name starts a row; a test method or a value continues one.
_label = re.compile(r"^(?!ISO\b|NA\b)[A-Z]")
#: High Speed PLA's print speed for each range of nozzle temperatures: "190-210°C, 50-150mm/s".
_speed_for = re.compile(r"\d+-\d+°C, (\d+-\d+)mm/s")
_settings = {
    "nozzle": "Nozzle Temperature ",
    "bed": "Bed Temperature ",
    "fan": "Fan Speed ",
    "print_speed": "Printing Speed ",
}


def read_anycubic(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not Anycubic's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    version = _version.fullmatch(lines[0])
    if version is None or _HEADER not in lines or _PRODUCT not in lines[:-1]:
        return None
    read = reading(lines[lines.index(_PRODUCT) + 1], version[1], _specimen_of(text))
    seen: set[str] = set()
    for row in rows_of(_table_lines(lines), [_label]):
        take_row(read, row, seen)
    keep_printed(read)
    for name, label in _settings.items():
        read[name] = _setting(lines, label)  # type: ignore[literal-required]
    if read["print_speed"] is None:
        read["print_speed"] = _speeds(lines)
    return read


def _setting(lines: list[str], label: str) -> Range | None:
    """The range after a setting's label on its line."""
    return next((range_of(line.removeprefix(label)) for line in lines if line.startswith(label)), None)


def _speeds(lines: list[str]) -> Range | None:
    """One range over the print speeds given for each range of nozzle temperatures."""
    return span_of([range_of(found[1]) for line in lines if (found := _speed_for.fullmatch(line))])


def _specimen_of(text: str) -> Specimen | None:
    said = _printed.search(text)
    return None if said is None else {"process": "printed", "source_quote": said[0]}


def _table_lines(lines: list[str]) -> list[str]:
    """The lines of every results table, without their headers."""
    kept: list[str] = []
    in_table = False
    for line in lines:
        if line == _HEADER:
            in_table = True
        elif _table_end.match(line):
            in_table = False
        elif in_table:
            kept.append(line)
    return kept
