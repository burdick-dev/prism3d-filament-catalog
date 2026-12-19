"""Reads AURAPOL's "DATA SHEET" (one template, in English), shared on Google Drive.

"Material properties" is a table of rows, "Density ASTM D792 1.04 g/cm³", read by the shared row
reader; "Printing properties" gives the nozzle ("Hotend temperature 230 -250°C"), the bed, the part
cooling fan and drying ("Drying material 2 - 3 hours at 80°C"). The sheet does not say how its test
pieces were made.

Its title is the line "ASA 3D Filament". ASA's sheet has none in its text; there, the material its
description names first, "Acrylonitrile styrene acrylate (ASA)", is its title. ABS's sheet is titled
"ASA 3D Filament", though its description and values are ABS's, so it is held back as another
product's sheet rather than read as ABS's on a guess.
"""

import re

from catalog.datasheets.record import Drying, Range, Reading, reading
from catalog.datasheets.results import take_rows
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"^(.+?) 3D Filament$", re.MULTILINE)
#: The material the description names first, as "Acrylonitrile styrene acrylate (ASA), also called".
_described = re.compile(r"^[A-Z][a-z]+(?: [a-z]+)+ \(([A-Z]{2,5})\)", re.MULTILINE)
_rows = re.compile(r"^Description Method Typical value\n(.+?)\nPrinting properties$", re.MULTILINE | re.DOTALL)
#: "2 - 3 hours at 80°C" or "2 - 4 hours at 80-85°C": the temperature, its lowest when a range.
_drying = re.compile(r"^Drying(?: material)? .*?\bat (\d.*°C)$", re.MULTILINE)


def read_aurapol(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not AURAPOL's template."""
    text = normalize(text)
    table = _rows.search(text)
    if not text.startswith("DATA SHEET\n") or table is None or "AURAPOL" not in text:
        return None
    title = _title.search(text) or _described.search(text)
    if title is None:
        return None
    read = reading(title[1], None)
    take_rows(read, table[1].splitlines())
    _take_settings(read, text)
    keep_printed(read)
    return read


def _take_settings(read: Reading, text: str) -> None:
    """The nozzle, bed, fan and drying from "Printing properties"."""

    def setting(label: str) -> Range | None:
        found = re.search(rf"^{label} (.+)$", text, re.MULTILINE)
        return None if found is None else range_of(found[1])

    read["nozzle"] = setting("Hotend temperature")
    read["bed"] = setting("Heatbed temperature")
    # "Cooling print object yes" says nothing of how much.
    read["fan"] = setting("Cooling print object")
    read["drying"] = _drying_of(text)


def _drying_of(text: str) -> Drying | None:
    """Drying's temperature. Its hours are a range, "2 - 3 hours", not the one number kept."""
    found = _drying.search(text)
    temperature = None if found is None else range_of(found[1])
    return None if temperature is None else {"temperature": temperature["min"], "hours": None}
