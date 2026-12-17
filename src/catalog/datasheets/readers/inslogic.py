"""Reads Inslogic's technical data sheets (2024 and 2025).

One template: the revision's date, "TECHNICAL DATA SHEET", the product's name, a list of recommended
print settings, then tables headed "Property Method Metric". No sheet says how its test pieces were
made, so a result that depends on its piece is kept only where its row names the direction, which
only the impact strength does, on the sheets that write "(X - Y, 23 °C)".

A sheet may give a nozzle temperature for each printing speed, one to a line, read as one range, and
two ways to dry the filament, "90 °C for 12h, 110 °C for 4h", of which the first is kept.
"""

import re

from catalog.datasheets.record import Drying, Range, Reading, num, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of, span_of

_TITLE = "TECHNICAL DATA SHEET"
_HEADER = "Property Method Metric"
_revised = re.compile(r"Date / Revised: (\S+)")
#: What ends a table: the foot of its page, or the maker's address after the last one.
_table_end = re.compile(r".*www\.inslogic3d\.com|Contact$")
_temperatures = re.compile(r"\d+ ?- ?\d+ ?°C")
_speeds = re.compile(r"(?:≤ ?)?\d+(?: ?- ?\d+)? ?mm/s")
#: "50 °C, 4h" or "90 °C for 12h"; the hours of "50 °C, 4-6h" are a range, not one number.
_dry = re.compile(r"(\d+) °C(?:,| for) (\d+)( ?- ?\d+)? ?h")


def read_inslogic(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not Inslogic's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    if _TITLE not in lines[:-1] or _HEADER not in lines or "www.inslogic3d.com" not in text:
        return None
    revised = next((found[1] for line in lines if (found := _revised.fullmatch(line))), None)
    read = reading(lines[lines.index(_TITLE) + 1], revised)
    seen: set[str] = set()
    for row in _rows_of(lines):
        take_row(read, row, seen)
    keep_printed(read)
    _take_settings(read, lines[: lines.index(_HEADER)])
    return read


def _rows_of(lines: list[str]) -> list[str]:
    """The rows of both results tables: none wraps onto a second line."""
    rows: list[str] = []
    in_table = False
    for line in lines:
        if line == _HEADER:
            in_table = True
        elif _table_end.match(line):
            in_table = False
        elif in_table:
            rows.append(line)
    return rows


def _take_settings(read: Reading, lines: list[str]) -> None:
    nozzle = _nozzle_lines(lines)
    read["nozzle"] = _span(_temperatures, nozzle)
    read["print_speed"] = _span(_speeds, [*nozzle, _setting(lines, "Printing Speed ")])
    read["bed"] = range_of(_setting(lines, "Bed Temperature "))
    fan = _setting(lines, "Cooling Fan Speed ")
    # "Off. Set the auxiliary part cooling fan to 20%": the part's own fan is off.
    read["fan"] = {"min": 0, "max": 0} if fan.startswith("Off") else range_of(fan)
    smallest = range_of(_setting(lines, "Nozzle Size "))
    read["min_nozzle"] = None if smallest is None else smallest["min"]
    read["drying"] = _drying(_setting(lines, "Drying Settings "))


def _setting(lines: list[str], label: str) -> str:
    """What follows a setting's label on its line; nothing when no line has it."""
    return next((line.removeprefix(label) for line in lines if line.startswith(label)), "")


def _nozzle_lines(lines: list[str]) -> list[str]:
    """The nozzle temperature's line, and those under it for higher speeds."""
    start = next((at for at, line in enumerate(lines) if line.startswith("Nozzle Temperature")), len(lines))
    end = next((at for at, line in enumerate(lines) if at > start and not line[:1].isdigit()), len(lines))
    return lines[start:end]


def _span(pattern: re.Pattern[str], lines: list[str]) -> Range | None:
    """One range over every one ``pattern`` finds in ``lines``."""
    return span_of([range_of(each) for line in lines for each in pattern.findall(line)])


def _drying(setting: str) -> Drying | None:
    found = _dry.match(setting)
    if found is None:
        return None
    return {"temperature": num(float(found[1])), "hours": None if found[3] else num(float(found[2]))}
