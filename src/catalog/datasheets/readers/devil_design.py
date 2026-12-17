"""Reads Devil Design's "Product card", one template.

The product's name; its suggested hotend and bed temperatures; and, after "Physical properties of the
material", a few results, which the table of its colors may follow. No card says how its test pieces
were made, so only density and glass transition are kept. Its cooling is said in words, not a number.
"""

import re

from catalog.datasheets.record import Range, Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"^Product card: (.+?) filament for 3D printing", re.MULTILINE)
_properties = re.compile(r"^Physical properties of the material:\n(.+?)(?:^Color |^www\.)", re.MULTILINE | re.DOTALL)


def read_devil_design(text: str) -> Reading | None:
    """The card's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title, properties = _title.search(text), _properties.search(text)
    if title is None or properties is None:
        return None
    read = reading(title[1], None)
    read["nozzle"] = _setting(text, "Hotend")
    read["bed"] = _setting(text, "Heated bed")
    seen: set[str] = set()
    for row in properties[1].splitlines():
        take_row(read, row, seen)
    keep_printed(read)
    return read


def _setting(text: str, label: str) -> Range | None:
    found = re.search(rf"^{label} (.+)$", text, re.MULTILINE)
    return None if found is None else range_of(found[1])
