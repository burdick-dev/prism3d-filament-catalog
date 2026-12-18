"""Reads Filamentive's "Technical Data Sheet" (one template, in two editions).

Its tables, "Physical", "Mechanical" and "Thermal Properties", are rows of a label, a test method and
a value, "Specific Gravity ISO 1183 1.27 g/cc"; a label too long for its cell wraps onto the lines
before the method, as "Tensile Strength at\\nYield\\nISO 527 50.4 MPa". The product's name is the line
above its tag line, above "Description". No sheet says how its test pieces were made.

The ASA sheet's text is the font's glyph codes, "(cid:31)(cid:30)…", and is not read.
"""

import re

from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import take_rows
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"^(.+)\n.+\nDescription$", re.MULTILINE)
_version = re.compile(r"Date of publication: (.+)$", re.MULTILINE)
_tables = re.compile(
    r"^Test Method Typical Value\n(.+?)(?=^Test Method Typical Value$|^Filament$|\Z)", re.MULTILINE | re.DOTALL
)
_heading = re.compile(r"^(?:(?:Physical|Mechanical|Thermal) )?Properties$|^Mechanical$")
#: Where a row ends: its test method and its value, as "ISO 527 50.4 MPa", "D882 3.5 GPa", or "-"
#: for none, as Printing Temperature's "- 195-235°C".
_method_and_value = re.compile(r"(?:\bISO|\bASTM|\b[DE]\d+|^-)\s*[\d\s]*?\s\d")
_printing = re.compile(r"^Printing Temperature - (.+)$")


def read_filamentive(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title, tables = _title.search(text), _tables.findall(text)
    if title is None or not tables:
        return None
    version = _version.search(text)
    read = reading(title[1], None if version is None else version[1].strip())
    rows = [row for table in tables for row in _joined(table.splitlines())]
    printing = next((found for row in rows if (found := _printing.match(row))), None)
    take_rows(read, [row for row in rows if not _printing.match(row)])
    keep_printed(read)
    read["nozzle"] = None if printing is None else range_of(printing[1])
    return read


def _joined(lines: list[str]) -> list[str]:
    """A table's rows, each label wrapped onto lines of its own joined to the line with its method and
    value; the table's headings left out."""
    rows: list[str] = []
    label: list[str] = []
    for line in lines:
        if _heading.match(line):
            continue
        label.append(line)
        if _method_and_value.search(line):
            rows.append(" ".join(label))
            label = []
    return rows
