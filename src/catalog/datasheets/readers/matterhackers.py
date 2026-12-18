"""Reads MatterHackers' "Technical Data Sheet" (two templates).

- One whose properties are a table of rows, "Density 1.14 g/cm3 ASTM D792", under "PROPERTY VALUE
  TEST METHOD", with its settings in a second table, as on PRO Series TPU and Ryno.
- One the PDF wrote a column at a time, every label and then every value, as on PRO Series Nylon and
  the Nylon X sheets (catalog.datasheets.text.columns_of).

No sheet says how its test pieces were made, so only the plastic's own properties are kept.
"""

import re

from catalog.datasheets.record import Drying, Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import columns_of, group_of, normalize, range_of, setting_of

_title = re.compile(r"^TECHNICAL DATA SHEET - (.+)$", re.MULTILINE)
_version = re.compile(r"^Last Updated:? (\S+)$", re.MULTILINE)
_rows = re.compile(r"^PROPERTY VALUE TEST METHOD\n(.+?)\nFilament Specifications", re.MULTILINE | re.DOTALL)
_columns = re.compile(r"^Manufacturer: .+\n((?:.+\n)+?)Diameter 1\.75mm", re.MULTILINE)
_value = re.compile(r"^(?:-?\d|-$|Untested$|No Data$)")
#: A density without its unit, as "Density | 1.14": it is in g/cm³.
_density = re.compile(r"Density \| (\d\.\d+)")
#: Ryno's density is among its filament's specifications, not its properties.
_specified_density = re.compile(r"^Density (\d\.\d+) g/cm3$", re.MULTILINE)
#: The column template's settings are values on lines of their own: "240°C - 260°C", "30 - 150 mm/s".
_nozzle = re.compile(r"^(?:Between )?(\d{3})\s*°?C?\s*(?:-|and)\s*(\d{3})\s*°?[Cc]$", re.MULTILINE)
_speed = re.compile(r"^(\d+\s*-\s*\d+\s*mm/s)$", re.MULTILINE)
_drying = re.compile(r"drying temperature (\d+)°C(?: for (\d+) hours)?", re.IGNORECASE)


def read_matterhackers(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither template."""
    text = normalize(text)
    title, rows = _title.search(text), _rows_of(text)
    if title is None or rows is None:
        return None
    read = reading(title[1], group_of(_version, text))
    seen: set[str] = set()
    for row in rows:
        if density := _density.fullmatch(row):
            read["density"] = float(density[1])
        else:
            take_row(read, row, seen)
    keep_printed(read)
    if read["density"] is None:
        specified = group_of(_specified_density, text)
        read["density"] = None if specified is None else float(specified)
    _take_settings(read, text)
    return read


def _rows_of(text: str) -> list[str] | None:
    """The rows of either template's table; ``None`` when the sheet has neither."""
    if rows := _rows.search(text):
        return rows[1].splitlines()
    if columns := _columns.search(text):
        return columns_of(columns[1].splitlines(), _value)
    return None


def _take_settings(read: Reading, text: str) -> None:
    nozzle = _nozzle.search(text)
    read["nozzle"] = (
        setting_of(text, "(?:Suggested )?Print Temperature")
        if nozzle is None
        else {"min": int(nozzle[1]), "max": int(nozzle[2])}
    )
    read["bed"] = setting_of(text, "(?:Suggested )?[Bb]ed [Tt]emperature")
    speed = _speed.search(text)
    read["print_speed"] = None if speed is None else range_of(speed[1])
    read["drying"] = _drying_of(text)


def _drying_of(text: str) -> Drying | None:
    found = _drying.search(text)
    if found is None:
        return None
    return {"temperature": int(found[1]), "hours": None if found[2] is None else int(found[2])}
