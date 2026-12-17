"""Reads NinjaTek's "Technical Specifications" (one template, from 2016 to 2021).

Each row gives its result twice, in imperial and in metric units: "Tensile Strength, Yield ASTM D638
1,250 psi 9 Mpa". The metric one is kept, quoted by its cells. Sheets that say "All printed specimens
were created using …" printed their test pieces; the others do not say how theirs were made.
"""

import re

from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize

_title = re.compile(r"^(.+?)(?:™|®)? 3D Printing Filament$", re.MULTILINE)
_heading = re.compile(r"^General Properties Test Method Imperial Metric$", re.MULTILINE)
_printed = re.compile(r"All printed specimens were created using")
#: The imperial result is the shortest that leaves a metric one, which starts with its number.
_row = re.compile(r"^(?P<label>.+?) (?P<method>ASTM D\d+|DSC) (?P<imperial>.+?) (?P<metric>-?\d[\d.,]*.*)$")


def read_ninjatek(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title, heading = _title.search(text), _heading.search(text)
    if title is None or heading is None:
        return None
    read = reading(title[1], None)
    printed = _printed.search(text)
    if printed is not None:
        read["specimen"] = {"process": "printed", "source_quote": printed[0]}
    seen: set[str] = set()
    for line in text[heading.end() :].splitlines():
        if row := _row.fullmatch(line):
            take_row(read, f"{row['label']} | {row['method']} | {row['metric']}", seen)
    keep_printed(read)
    return read
