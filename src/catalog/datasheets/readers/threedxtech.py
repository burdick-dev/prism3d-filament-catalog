"""Reads 3DXTech's technical data sheets (TDS Rev 1.0 to 3.1).

Tables headed "… Properties Standard Unit Typical Value" (or "… Metric"), and most often a "Printed
Specimen Conditions" list saying how the test pieces were printed. A sheet without that list, such as
THERMAX™ PES's or WearX™ PA6's, does not say how its pieces were made: only its properties of the
plastic itself, such as density and glass transition, are kept, and the results that depend on a test
piece are excluded.

The list gives the pieces' orientation ("XY Flat"), but a result's own row does not, so results keep
no direction: the checks take a direction only from the row it is quoted from.
"""

import re

from catalog.datasheets.record import Reading, Specimen, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize
from catalog.datasheets.vocabulary import term_of

#: A table's header, such as "Thermal Properties Standard Unit Metric" or
#: "Fire Testing* Standard Unit Typical Value".
_header = re.compile(r"\bStandard Unit (Typical Value|Metric)$")
#: A row whose result is given as none, as in "... °C N/A": it is complete without a number.
_no_result = re.compile(r"(?:\bN/A|(?:^|\s)[/-])$")
#: Lines that end a table.
_table_end = re.compile(
    r"^(www\.3dxtech\.com|Technical Data Sheet|Tech Data Sheet|TDS Rev|Disclaimer|Printed Specimen Conditions)"
)


def read_threedxtech(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    # "Technical Data Sheet: CarbonX™ …", or the product on the line above "Tech Data Sheet".
    title = next(
        (re.sub(r"^Technical Data Sheet:\s*", "", line) for line in lines if line.startswith("Technical Data Sheet:")),
        None,
    )
    if title is None and "Tech Data Sheet" in lines and lines.index("Tech Data Sheet") > 0:
        title = lines[lines.index("Tech Data Sheet") - 1]
    specimen = _specimen_of(lines)
    # The list, or else the maker's address, says the sheet is 3DXTech's.
    mine = specimen is not None or any("www.3dxtech.com" in line for line in lines)
    if title is None or not mine or not any(_header.search(line) for line in lines):
        return None
    revision = next((line for line in lines if line.startswith("TDS Rev ")), None)
    read = reading(title, None if revision is None else re.sub(r"^TDS ", "", revision), specimen)
    seen: set[str] = set()
    for row in _rows_of(lines):
        take_row(read, row, seen)
    keep_printed(read)
    return read


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The "Printed Specimen Conditions" list, to its orientation."""
    if "Printed Specimen Conditions" not in lines:
        return None
    at = lines.index("Printed Specimen Conditions")
    end = next(
        (index for index, line in enumerate(lines) if index > at and line.startswith("Specimen Orientation:")), -1
    )
    listed = [line for line in lines[at : at + 7 if end < 0 else end + 1] if line != ""]
    return {"process": "printed", "source_quote": "; ".join(listed)}


def _rows_of(lines: list[str]) -> list[str]:
    """The rows of every table.

    A line naming a result starts a row, and a line that names none continues it, as "Deflection
    Temperature at 0.45" wraps to "MPa (66psi) ISO 75 °C 76". A row never runs past its table.
    """
    rows: list[list[str]] = []
    in_table = False
    current: list[str] | None = None
    has_digit = False
    for line in lines:
        if _header.search(line):
            in_table = True
            current = None
        elif _table_end.search(line) or line == "":
            in_table = in_table if line == "" else False
            current = None
        elif in_table:
            # A label wrapped before its values absorbs the next line, even if it names a result.
            if (current is None or has_digit or _no_result.search(current[-1])) and term_of(line) is not None:
                current = []
                rows.append(current)
                has_digit = False
            if current is not None:
                current.append(line)
                has_digit = has_digit or bool(re.search(r"\d", line))
    return [" ".join(row) for row in rows]
