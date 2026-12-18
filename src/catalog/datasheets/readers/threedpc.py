"""Reads 3D Printing Canada's "Technical Data Sheet" (Rev 1.0, one template).

Its "MATERIAL PROPERTIES" are rows, "Density 1.26 g/cm³ ISO 1183". The sheet does not say how its test
pieces were made, but for one: a footnote says the "Layer Adhesion — Impact Strength (Z direction)"
pieces were printed in the Z direction, so that result is kept as Z.
"""

import re

from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import take_rows
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import group_of, normalize, setting_of

_title = re.compile(r"^3D Printing Canada (.+?) Filament - [\d.]+ mm$", re.MULTILINE)
_version = re.compile(r"^TECHNICAL DATA SHEET\n\S+ · Rev (\S+) ·", re.MULTILINE)
_rows = re.compile(r"^PROPERTY TYPICAL VALUE UNIT TEST METHOD\n(.+?)\n3D Printing Canada ·", re.MULTILINE | re.DOTALL)
_z_row = re.compile(r"\(Z direction\) ¹")
_z_note = "¹ Impact strength of specimens printed in the Z (layer) direction"


def read_3d_printing_canada(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    named, table = _title.search(text), _rows.search(text)
    if named is None or table is None:
        return None
    read = reading(named[1], group_of(_version, text))
    z_said = _z_note in text
    take_rows(read, table[1].splitlines(), lambda row: "Z" if z_said and _z_row.search(row) else None)
    keep_printed(read)
    _take_settings(read, text)
    return read


def _take_settings(read: Reading, text: str) -> None:
    read["nozzle"] = setting_of(text, "Nozzle Temperature")
    read["bed"] = setting_of(text, "Bed Temperature")
    read["fan"] = setting_of(text, "Cooling Fan")
    read["print_speed"] = setting_of(text, "Print Speed")
