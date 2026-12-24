"""Reads Fillamentum's "Technical Data Sheet" (dated 03012019, one template).

Each table has a heading row, "Physical properties Typical Value Test Method Test Condition", and a
row is a label with its value, or a label on a line of its own followed by one line per result, as
"Tensile strength" over "39 MPa ISO 527 at yield" and "32 MPa ISO 527 at break". No sheet says how
its test pieces were made.
"""

import re

from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import keep, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"\A(.+)\nPhysical properties Typical Value Test Method")
_tables = re.compile(r"^Physical properties Typical Value.+?\n(.+?)^Printing properties", re.MULTILINE | re.DOTALL)
#: A line of results under a label of its own: a value, "no break", or a bound.
_result_line = re.compile(r"^(?:\d|[<>≤≥] ?\d|no break)")
#: A result the line says is at yield after its value: "Tensile strength | 39 MPa ISO 527 at yield, 50 mm/min".
_at_yield = re.compile(
    r"(?P<label>Tensile strength|Elongation)(?: \|)? (?P<result>.*?\d.*?) at yield\b(?P<conditions>.*)"
)
_nozzle = re.compile(r"^Print temperature (\d+-\d+ °C)", re.MULTILINE)
_bed = re.compile(r"Hot pad (\d+-\d+ °C)")
#: "Conditions to re-dry 60 °C, 3-4 hours": its hours are a range, which is none.
_drying = re.compile(r"^Conditions to re-dry (\d+) °C", re.MULTILINE)


def read_fillamentum(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title, tables = _title.search(text), _tables.search(text)
    if title is None or tables is None or "fillamentum.com" not in text:
        return None
    read = reading(title[1].strip(), None)
    _take_tables(read, tables[1])
    _take_settings(read, text)
    return read


def _take_tables(read: Reading, tables: str) -> None:
    """Each row of the tables: a label with its value, or a label's own line and its results' lines."""
    seen: set[str] = set()
    label = ""
    for line in tables.splitlines():
        if _result_line.search(line) and label:
            _take(read, f"{label} | {line}", seen)
        elif line[:1].isupper():
            label = line
            if re.search(r"\d", line):
                _take(read, line, seen)
    keep_printed(read)


def _take_settings(read: Reading, text: str) -> None:
    nozzle, bed, drying = _nozzle.search(text), _bed.search(text), _drying.search(text)
    read["nozzle"] = None if nozzle is None else range_of(nozzle[1])
    read["bed"] = None if bed is None else range_of(bed[1])
    read["drying"] = None if drying is None else {"temperature": int(drying[1]), "hours": None}


def _take(read: Reading, row: str, seen: set[str]) -> None:
    found = _at_yield.match(row)
    taken = read_row(f"{found['label']} at yield {found['result']}{found['conditions']}") if found else None
    if not isinstance(taken, list):
        take_row(read, row, seen)
        return
    for result in taken:
        keep(read, {**result, "source_quote": row}, seen)
