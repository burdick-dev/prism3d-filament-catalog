"""Reads Nebula Filaments' technical data sheets, in Polish, and its Colorfil's.

"KARTA TECHNICZNA", the technical sheet, and the product's name; a list of settings; then one of four
tables of results, each row a label and its value, which a wide cell wraps onto the next line. Their
labels are in the shared vocabulary (catalog.datasheets.vocabulary).

No sheet says how its test pieces were made, and most are the plastic's own maker's values in psi with
MPa beside them, so only density, melt flow rate and glass transition are kept.
"""

import re

from catalog.datasheets.record import Range, Reading, reading
from catalog.datasheets.results import leave_out, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.specimens import NOT_SAID
from catalog.datasheets.text import normalize, range_of, rows_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

_heading = re.compile(r"KARTA TECHNICZNA (.+)")
_material = re.compile(r"materiał ", re.IGNORECASE)
_table_start = re.compile(r"(?:WŁAŚCIWOŚCI (?:JEDNOSTKI|W 23°C)|WŁA[SŚ]CIWOŚĆ$|Właściwości Metoda|PHYSICAL PROPERTIES)")
_table_end = re.compile(r"PALNOŚĆ|KARTA TECHNICZNA")
#: A line that starts a row of the tables, or a heading between them. A row of the sheets whose text
#: layer puts a value before its label starts at the value.
_labels = [
    re.compile(
        r"^(?:CIĘŻAR|GĘSTOŚĆ|MFR|TEMPERATURA|WYTRZYMAŁOŚĆ|WYDŁUŻENIE|MODUŁ|UDERZENIE|UDARNOŚĆ)\b", re.IGNORECASE
    ),
    re.compile(r"^(?:SPECIFIC|GLASS|TENSILE|NOTCHED|FLEXURAL|HEAT|RELATIVE|MECHANICAL)\b"),
    re.compile(r"^(?:WZGLĘDNA|LEPKOŚĆ|SKALA|SK[ÓU]RCZ|WŁAŚCIWOŚCI|METODA)\b", re.IGNORECASE),
    re.compile(r"^[\d.,-]+ [DE]\d+\b"),
]
#: PLA 607's density, which its text layer sets apart from its label: D792 is a test of nothing else.
_density = re.compile(r"(\d\.\d+) D792")
_nozzle = re.compile(r"temperatura druku (.+)", re.IGNORECASE)
_bed = re.compile(r"temperatura sto(?:łu|lika) (.+)", re.IGNORECASE)


def read_nebula(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not one of these."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    title = _title(lines)
    start = next((at for at, line in enumerate(lines) if _table_start.match(line)), None)
    if title is None or start is None:
        return None
    read = reading(title, None)
    read["nozzle"] = _setting(lines, _nozzle)
    read["bed"] = _setting(lines, _bed)
    _take_results(read, _rows(lines[start + 1 :]))
    return read


def _title(lines: list[str]) -> str | None:
    """The product's name: the heading's, or the line above its material where that says more."""
    heading = next((found[1] for line in lines if (found := _heading.fullmatch(line))), None)
    if heading is None:
        return None
    material = next((at for at, line in enumerate(lines) if _material.match(line)), 0)
    return max(heading, lines[material - 1] if material else "", key=len)


def _setting(lines: list[str], label: re.Pattern[str]) -> Range | None:
    return next((range_of(found[1]) for line in lines if (found := label.fullmatch(line))), None)


def _rows(lines: list[str]) -> list[str]:
    end = next((at for at, line in enumerate(lines) if _table_end.match(line)), len(lines))
    return rows_of(lines[:end], _labels)


def _take_results(read: Reading, rows: list[str]) -> None:
    seen: set[str] = set()
    for row in rows:
        property = label_of(row)[0]
        if found := _density.fullmatch(row):
            read["density"] = float(found[1])
        elif property == "density" and read["density"] is not None:
            # The label that PLA 607's density is set apart from.
            continue
        elif property is not None and needs_printed_specimen(property):
            leave_out(read, row, NOT_SAID, values=False)
        elif term_of(row) is not None:
            take_row(read, row, seen)
