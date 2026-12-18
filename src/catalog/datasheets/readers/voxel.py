"""Reads Voxel PLA's "Technical Data Sheet" (one template).

Its "MATERIAL SPECIFICATION" is rows, "Density GB/T 1033 1.27 g/cm3", a label too long for its cell
wrapped onto the lines before its values. Under "TESTING SPECIFICATION" it gives the "PRINTING
SETTING" its test pieces were printed with, so its results are from printed pieces.
"""

import re

from catalog.datasheets.record import Reading, Specimen, reading
from catalog.datasheets.results import take_rows
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"^TECHNICAL DATA SHEET (.+)$", re.MULTILINE)
_rows = re.compile(r"^UNITS\n(.+?)\nRECOMMENDED PRINTING SETTING:", re.MULTILINE | re.DOTALL)
_printed = re.compile(r"^Testing Specimen.*\n(?:.*\n)?PRINTING SETTING$", re.MULTILINE)
_has_value = re.compile(r"\d")


def read_voxel(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title, rows = _title.search(text), _rows.search(text)
    if title is None or rows is None:
        return None
    read = reading(title[1], None, _specimen_of(text))
    take_rows(read, _joined(rows[1].splitlines()))
    keep_printed(read)
    _take_settings(read, text)
    return read


def _joined(lines: list[str]) -> list[str]:
    """The table's rows, each label wrapped onto lines of its own joined to the line with its values."""
    rows: list[str] = []
    label: list[str] = []
    for line in lines:
        if _has_value.search(line):
            rows.append(" ".join([*label, line]))
            label = []
        else:
            label.append(line)
    return rows


def _specimen_of(text: str) -> Specimen | None:
    """The "Testing Specimen" heading and the "PRINTING SETTING" its pieces were printed with."""
    found = _printed.search(text)
    if found is None:
        return None
    return {"process": "printed", "source_quote": "Testing Specimen; PRINTING SETTING"}


def _take_settings(read: Reading, text: str) -> None:
    """The recommended settings, the first extruder's, as "Extruder\\nTemperature:\\n230 - 260C"."""
    nozzle = re.search(r"^Extruder\nTemperature:\n(.+)$", text, re.MULTILINE)
    read["nozzle"] = None if nozzle is None else range_of(nozzle[1])
    bed = re.search(r"^Bed Temperature: (.+)$", text, re.MULTILINE)
    read["bed"] = None if bed is None else range_of(bed[1])
    fan = re.search(r"^Fan Speed: (.+)$", text, re.MULTILINE)
    read["fan"] = None if fan is None else range_of(fan[1])
