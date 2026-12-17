"""Reads Francofil's "Données techniques - Technical Data Sheet" (one template, in French and English).

Its second page holds the results, one per line: a test method, a value and a label, in either order,
as "ISO 527 2612 MPA Module en traction - tensile modulus" or "Module en traction - tensile modulus
1502 MPA ISO 527". Sheets that list "Paramètres d'impression des éprouvettes - specimen printing
settings" printed their test pieces; the others do not say how theirs were made.
"""

import re

from catalog.datasheets.record import Range, Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"\AFRANCOFIL - .+\n(.+)\n")
_heading = "DONNÉES TECHNIQUES - TECHNICAL DATA SHEET"
_printed = re.compile(r"^Paramètres d’impression des éprouvettes - specimen printing settings$", re.MULTILINE)
_row = re.compile(r"\b(?:ISO|ASTM)\b")
#: A density without its unit, as on the TPU sheets: it is in g/cm³.
_density = re.compile(r"^ISO 1183\S* (\d+),(\d+) Densité - Density$")


def read_francofil(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title = _title.search(text)
    if title is None or text.count(_heading) < 2:
        return None
    read = reading(title[1].strip(), None)
    printed = _printed.search(text)
    if printed is not None:
        read["specimen"] = {"process": "printed", "source_quote": printed[0]}
    seen: set[str] = set()
    for line in text[text.index(_heading, text.index(_heading) + 1) :].splitlines():
        if density := _density.fullmatch(line):
            read["density"] = float(f"{density[1]}.{density[2]}")
        elif _row.search(line):
            take_row(read, line, seen)
    keep_printed(read)
    # The recommended settings come first; the test pieces' own come after them.
    read["nozzle"] = _setting(text, "printing temperature")
    read["bed"] = _setting(text, "printing surface temperature")
    read["print_speed"] = _setting(text, "extrusion speed")
    return read


def _setting(text: str, label: str) -> Range | None:
    found = re.search(rf"- {label} : (.+)$", text, re.MULTILINE)
    return None if found is None else range_of(found[1])
