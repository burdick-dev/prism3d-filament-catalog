"""Reads Mosaic's "Technical Data Sheet" (revised 11/2025, one template).

Its "MATERIAL PROPERTIES" are rows, "Density ISO 1183 1.31 g/cc", and its "PRINTING GUIDELINES" and
"STORAGE/HANDLING CONSIDERATIONS" its settings. No sheet says how its test pieces were made, so only
the plastic's own properties are kept.
"""

import re

from catalog.datasheets.record import Reading
from catalog.datasheets.results import table_of, take_rows
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, setting_of

_title = re.compile(r"^TECHNICAL DATA SHEET\n(Mosaic .+)$", re.MULTILINE)
_version = re.compile(r"\| Revised (\S+)")
_rows = re.compile(r"^Property Standard Typical Value\n(.+?)\nMMTDS \|", re.MULTILINE | re.DOTALL)
_drying = re.compile(r"^Drying Temperature (\d+)°C\nDrying Time (\d+) Hours$", re.MULTILINE)


def read_mosaic(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    found = table_of(text, _title, _rows, _version)
    if found is None:
        return None
    read, rows = found
    take_rows(read, rows)
    keep_printed(read)
    read["nozzle"] = setting_of(text, "Nozzle Temperature")
    drying = _drying.search(text)
    read["drying"] = None if drying is None else {"temperature": int(drying[1]), "hours": int(drying[2])}
    return read
