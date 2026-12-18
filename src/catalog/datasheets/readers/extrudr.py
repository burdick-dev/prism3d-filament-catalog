"""Reads extrudr's technical data sheets ("TECHNICAL DATA SHEET", 2024 to 2026).

One template: the product's name, the sheet's date, one or more tables headed "TEST METHOD UNIT
VALUE", and a "PRINT SETTINGS" list. No sheet says its test pieces were printed, and the PC/PBT
sheet says they were injection molded, so the results that depend on a test piece are labelled
moulded on that sheet and kept without saying how their pieces were made on the others.

Some sheets draw the print settings before the results and some after, so each is found by its own
heading, wherever it comes.
"""

import re

from catalog.datasheets.record import Drying, Range, Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed, says_moulded
from catalog.datasheets.text import normalize, range_of

_TITLE = "TECHNICAL DATA SHEET"
_TABLE = "TEST METHOD UNIT VALUE"
_SETTINGS = "PRINT SETTINGS"
#: A line that ends a results table: its footnote, the settings, a feature or a numbered heading.
_table_end = re.compile(rf"^(\*|Temperature resistance tested|{_SETTINGS}$|{_TITLE}$|•|\d\. [A-Z])")
#: The sheet's date, "2. 04. 2024" or "16.07.2025", on a line of its own.
_date = re.compile(r"^\d{1,2}\. ?\d{2}\. ?\d{4}$")


def read_extrudr(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not extrudr's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    # The title is the line after its heading, so a text that ends at the heading has none.
    if not {_TITLE, _TABLE, _SETTINGS} <= set(lines) or _TITLE not in lines[:-1]:
        return None
    read = reading(lines[lines.index(_TITLE) + 1], next(filter(_date.match, lines), None))
    _take_settings(read, lines[lines.index(_SETTINGS) + 1 :])
    seen: set[str] = set()
    for row in _rows_of(lines):
        take_row(read, row, seen)
    keep_printed(read, says_moulded(text))
    return read


def _rows_of(lines: list[str]) -> list[str]:
    """Every row of the sheet's results tables: no row wraps onto a second line."""
    rows: list[str] = []
    in_table = False
    for line in lines:
        if line == _TABLE:
            in_table = True
        elif _table_end.match(line):
            in_table = False
        elif in_table:
            rows.append(line)
    return rows


def _take_settings(read: Reading, lines: list[str]) -> None:
    read["nozzle"] = _setting(lines, r"Nozzle")
    read["bed"] = _setting(lines, r"Heatbed|Build plate")
    read["print_speed"] = _setting(lines, r"Speed|Print speed")
    read["fan"] = _setting(lines, r"Cooling")
    read["drying"] = _drying(lines)


def _setting(lines: list[str], label: str) -> Range | None:
    """A setting such as "Nozzle 200-230°C", "Speed <180mm/s" or "Speed max. 150 mm/s"."""
    line = next((found[1] for line in lines if (found := re.match(rf"(?:{label}) (.*\d.*)", line))), None)
    return None if line is None else range_of(re.sub(r"^max\.\s*", "<", line))


def _drying(lines: list[str]) -> Drying | None:
    """ "Drying temp. 65 °C". Its "Drying time 8-12 h" is a range, not the one number kept."""
    temperature = _setting(lines, r"Drying temp\.")
    return None if temperature is None else {"temperature": temperature["min"], "hours": None}
