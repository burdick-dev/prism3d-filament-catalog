"""Reads 3DJAKE's "Technical Data Sheet" (versions 1.0 to 2.0, one template).

Its results are in "Physical properties" and "Thermal properties", each row a label, its value and its
test method. Three sheets say how their pieces were made, under the heading: "(Printed, non-injection
molded)". Of the others only the plastic's own properties are kept. Its decimals are written with a
comma, to three places: "39,928 MPa" (catalog.datasheets.rows).
"""

import re

from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import leave_out, take_row
from catalog.datasheets.specimens import NOT_SAID, keep_printed
from catalog.datasheets.text import normalize, range_of, rows_of, spread_of

_title = re.compile(r"^Product name: 3DJAKE (.+)$", re.MULTILINE)
_version = re.compile(r"^Version: (\S+)$", re.MULTILINE)
_printed = re.compile(r"^\(Printed, non-injection molded\)$", re.MULTILINE)
_tables = re.compile(r"^Physical properties\n(.+?)\nPackaging:", re.MULTILINE | re.DOTALL)
#: A row starts with its label; a wrapped one goes on with a load, "@0,455 MPa", or a value.
_label = re.compile(r"^[A-Z]")
#: A specific gravity without a unit has none: it is the density over water's.
_gravity = re.compile(r"Specific gravity (\d),(\d+) (?:ASTM|ISO) .+")
_nozzle = re.compile(r"^Printing temperature (.+)$", re.MULTILINE)
_bed = re.compile(r"(?:heat bed temperature to print .+?:|recommended temperature is) ± (.+)")


def read_3djake(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title, tables = _title.search(text), _tables.search(text)
    if title is None or tables is None or "Technical Data Sheet" not in text:
        return None
    version, printed = _version.search(text), _printed.search(text)
    read = reading(title[1], None if version is None else version[1])
    if printed is not None:
        read["specimen"] = {"process": "printed", "source_quote": printed[0]}
    _take_results(read, rows_of(tables[1].split("\n"), [_label]))
    nozzle, bed = _nozzle.search(text), _bed.search(text)
    read["nozzle"] = None if nozzle is None else spread_of(nozzle[1])
    read["bed"] = None if bed is None else range_of(bed[1])
    return read


def _take_results(read: Reading, rows: list[str]) -> None:
    seen: set[str] = set()
    for row in rows:
        if gravity := _gravity.fullmatch(row):
            read["density"] = float(f"{gravity[1]}.{gravity[2]}")
        elif "kg / cm²" in row:
            # A unit the row reader does not know, of results from pieces no such sheet says were printed.
            leave_out(read, row, NOT_SAID, values=False)
        else:
            take_row(read, row, seen)
    keep_printed(read)
