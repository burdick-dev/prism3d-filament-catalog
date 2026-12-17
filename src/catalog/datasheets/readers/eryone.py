"""Reads Eryone's technical data sheets.

Most are "Technical Data Sheet (TDS)" version 1.0: the product's name, then "Part I: Suggests
Printing Parameters", "Part II: Physical Properties of Materials" and "Part III: Mechanical
Properties of Printed Samples", one result a row, and a note of how the pieces were printed: "All
splines are printed under the following conditions: …".

ABS's is older, "ERYONE Technical Data Sheet - ABS", and says its results are from injection moulded
pieces, so only its density and print settings are kept.

Most melt index rows state two test conditions, "220 °C, 10kg 240 °C, 2.16 kg", and one result. The
two can differ several times over, and the sheet does not say which it is, so it is held back. The
shared row reader does the same for a heat deflection row that states both loads.
"""

import re

from catalog.datasheets.record import Drying, Range, Reading, Specimen, num, reading
from catalog.datasheets.results import pass_over, take_row
from catalog.datasheets.specimens import keep_printed, says_moulded
from catalog.datasheets.text import normalize, range_of, rows_of

_TITLE = "Technical Data Sheet (TDS)"
_old_title = re.compile(r"^ERYONE Technical Data Sheet - (.+)$")
#: What starts a row of the settings or of a results table; any other line continues the row above.
_labels = [
    re.compile(
        r"^(?:Nozzle|Extruder|Bed|Build Platform|Bottom printing) temperature|^(?:Bed material|Sealed printing"
        r"|Printing speed|Fan speed|Drying)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:Density|Vicat|Heat distortion|Glass transition|Melt (?:Index|Flow)|Water absorption|Tensile|Elastic"
        r"|Elongation|Bending|Flexural|Charpy|IZOD|Continuous|Maximum)\b",
        re.IGNORECASE,
    ),
]
#: The heading over each table's rows.
_start = re.compile(
    r"^(?:Parameter Set up|Property Test.*|(?:Physical|Mechanical|Thermal) Properties|Recommended printing parameters)$"
)
#: A line that ends a table: the page's footer, the next part's heading, or what follows the table.
_end = re.compile(
    r"^(?:aasdadsd$|Shenzhen Eryone|Part |Note:|Based on|Precautions|Print test condition|Electrical Properties$)"
)
_printed = re.compile(r"^Note: All splines are printed under the following conditions:")
_load = re.compile(r"\d\s*kg\b")

TWO_CONDITIONS = "the row states two test conditions and one result, and not which of them it was measured at"


def read_eryone(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither of Eryone's templates."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    title = _title_of(lines)
    if title is None:
        return None
    version = next((found[1] for line in lines if (found := re.match(r"^version (\d.*)$", line))), None)
    read = reading(title, version, _specimen_of(lines))
    rows = _rows(lines)
    _take_settings(read, rows)
    seen: set[str] = set()
    for row in rows:
        _take(read, row, seen)
    keep_printed(read, says_moulded(text))
    return read


def _title_of(lines: list[str]) -> str | None:
    """The line after "Technical Data Sheet (TDS)", or what follows "ERYONE Technical Data Sheet - "."""
    old = next((found[1] for line in lines if (found := _old_title.match(line))), None)
    if old is not None or _TITLE not in lines[:-1]:
        return old
    title = lines[lines.index(_TITLE) + 1]
    if not re.fullmatch(r"\S(?: \S)+", title):
        return title
    # "H y p e r - S p e e d A S A": the PDF sets every letter apart, words no further than letters.
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", title.replace(" ", ""))


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The note that the pieces were printed, and how, which runs onto a second line."""
    at = next((at for at, line in enumerate(lines) if _printed.match(line)), None)
    return None if at is None else {"process": "printed", "source_quote": " ".join(lines[at : at + 2])}


def _rows(lines: list[str]) -> list[str]:
    """Every row of the sheet's tables, each with the lines it wraps onto."""
    tables: list[list[str]] = []
    in_table = False
    for line in lines:
        if _start.match(line):
            in_table = True
            tables.append([])
        elif _end.match(line):
            in_table = False
        elif in_table:
            tables[-1].append(line)
    return [row for table in tables for row in rows_of(table, _labels)]


def _take(read: Reading, row: str, seen: set[str]) -> None:
    if row.startswith("Melt") and len(_load.findall(row)) > 1:
        pass_over(read, row, TWO_CONDITIONS)
    else:
        take_row(read, row, seen)


def _take_settings(read: Reading, rows: list[str]) -> None:
    read["nozzle"] = _setting(rows, r"(?:Nozzle|Extruder) temperature")
    read["bed"] = _setting(rows, r"(?:Bed|Build Platform) temperature")
    read["print_speed"] = _setting(rows, r"Printing speed")
    read["fan"] = _setting(rows, r"Fan speed")
    read["drying"] = _drying(rows)


def _setting(rows: list[str], label: str) -> Range | None:
    """The first row so labelled: "190°C-220 °C", "0-60°C" or "≤300mm/s"."""
    row = next((found[1] for row in rows if (found := re.match(rf"{label}\s(.*)", row, re.IGNORECASE))), None)
    return None if row is None else range_of(re.sub(r"°+C", "", row))


def _drying(rows: list[str]) -> Drying | None:
    """ "Drying conditions 80°C, 12h". Most sheets give a range of temperatures, "65-75°C, 12h", which
    is not the one number kept."""
    found = next((found for row in rows if (found := re.match(r"Drying conditions (\d+)°C, (\d+)h$", row, re.I))), None)
    return None if found is None else {"temperature": num(float(found[1])), "hours": num(float(found[2]))}
