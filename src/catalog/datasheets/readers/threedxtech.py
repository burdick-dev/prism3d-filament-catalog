"""Reads 3DXTech's technical data sheets (TDS Rev 1.0 to 3.1).

Tables headed "… Properties Standard Unit Typical Value" (or "… Metric"), and most often a "Printed
Specimen Conditions" list saying how the test pieces were printed. A sheet without that list, such as
THERMAX™ PES's or WearX™ PA6's, does not say how its pieces were made: only its properties of the
plastic itself, such as density and glass transition, are kept, and the results that depend on a test
piece are excluded.

The list gives the pieces' orientation ("XY Flat"), but a result's own row does not, so those
sheets' results keep no direction: the checks take a direction only from the row it is quoted from.

Newer sheets, such as ESD-PLA's Rev 1.0, give each mechanical result its orientation in a column of
its own: "Vertical", "Flat" or "Edge", one cell serving a strength row and the modulus row under it.
Flat and Edge pieces are loaded along their layers, X-Y; Vertical ones stand upright, Z: these
results keep that direction. A row the
cell serves without holding it quotes it as a cell of its own, apart by " | ". They say how their
pieces were printed in a table, "Printer Nozzle Temp (°C) … Infill" and its row, such as "Bambu P1S
240 55 246 0.20 Solid".
"""

import re

from catalog.datasheets.record import Direction, Reading, Specimen, reading
from catalog.datasheets.results import NOT_EXACT, keep, pass_over, take_row
from catalog.datasheets.rows import label_of, read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize
from catalog.datasheets.vocabulary import term_of

#: A table's header, such as "Thermal Properties Standard Unit Metric" or
#: "Fire Testing* Standard Unit Typical Value".
#: "Mechanical Property Testing Standard Orientation Unit Typical Value", or the last line of a
#: header the PDF wraps, "Unit Typical Value".
_header = re.compile(r"(?:\bStandard (?:Orientation )?|^)Unit (Typical Value|Metric)$")
#: The orientation a newer sheet gives a result in a column of its own, and its direction.
_orientations: dict[str, Direction] = {"Vertical": "Z", "Flat": "XY", "Edge": "XY"}
#: A qualified orientation, as "Vertical xz", is named but says no direction this reader knows.
_orientation = re.compile(r"\b(Vertical|Flat|Edge)\b(?P<qualified>\s+[xyz]{2}\b)?")
#: 3DXTech's mark, on its product lines' names (3DXSTAT™, 3DXMAX™) and its own.
_mark = re.compile(r"\b3DX(?:STAT|MAX|TECH)\b|www\.3dxtech\.com", re.IGNORECASE)
#: The newer sheets' table of how their pieces were printed.
_printer = re.compile(r"^Printer Nozzle Temp \(°C\) Bed Temp \(°C\)")
#: A row whose result is given as none, as in "... °C N/A": it is complete without a number.
_no_result = re.compile(r"(?:\bN/A|(?:^|\s)[/-])$")
#: Lines that end a table.
_table_end = re.compile(
    r"^(www\.3dxtech\.com|Technical Data Sheet|Tech Data Sheet|TDS Rev|Disclaimer|Printed Specimen Conditions"
    # The start of a header the PDF wraps: "Thermal Properties", "Testing", "Standard".
    r"|[A-Z][a-z]+ Propert(?:y|ies)$|Testing$|Standard$)"
)
#: A row's test method, which a strength row and the modulus row under it share.
_method = re.compile(r"\b(?:ASTM|ISO)\s*[A-Z]?\d+")


def read_threedxtech(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    title = _title_of(lines)
    specimen = _specimen_of(lines)
    if title is None or not _is_mine(lines, specimen):
        return None
    revision = next((line for line in lines if line.startswith("TDS Rev ")), None)
    read = reading(title, None if revision is None else re.sub(r"^TDS ", "", revision), specimen)
    _read_rows(read, lines)
    keep_printed(read)
    return read


def _title_of(lines: list[str]) -> str | None:
    """The product: "Technical Data Sheet: CarbonX™ …", or the line above "Tech Data Sheet"."""
    title = next(
        (re.sub(r"^Technical Data Sheet:\s*", "", line) for line in lines if line.startswith("Technical Data Sheet:")),
        None,
    )
    if title is None and "Tech Data Sheet" in lines and lines.index("Tech Data Sheet") > 0:
        return lines[lines.index("Tech Data Sheet") - 1]
    return title


def _is_mine(lines: list[str], specimen: Specimen | None) -> bool:
    """Whether the sheet is 3DXTech's: its "Printed Specimen Conditions" list, or else the maker's
    mark, says so, and it has a results table. A table of how pieces were printed is no sign alone:
    other makers print one under the same header."""
    listed = specimen is not None and specimen["source_quote"].startswith("Printed Specimen Conditions")
    mine = listed or any(_mark.search(line) for line in lines)
    return mine and any(_header.search(line) for line in lines)


def _read_rows(read: Reading, lines: list[str]) -> None:
    seen: set[str] = set()
    for table in _tables_of(lines):
        for row, orientation in _oriented(table):
            if orientation is None:
                take_row(read, row, seen)
            else:
                _take_oriented(read, row, orientation, seen)


def _oriented(rows: list[str]) -> list[tuple[str, str | None]]:
    """Each row of a table with the orientation its pieces had: the one it names, or, for a row naming
    none under one that names one by the same test method, as a modulus row under its strength row,
    the one that row's cell serves both. A qualified orientation, as "Vertical xz", gives none."""
    oriented: list[tuple[str, str | None]] = []
    #: The test method and orientation of the row above, when it names both.
    above: tuple[str, str] | None = None
    for row in rows:
        named = _orientation.search(row)
        method = _method.search(row)
        if named is not None:
            orientation = None if named["qualified"] else named[1]
            oriented.append((row, orientation))
            above = None if method is None or orientation is None else (method[0], orientation)
        else:
            oriented.append(_served(row, method, above))
            above = None
    return oriented


def _served(row: str, method: re.Match[str] | None, above: tuple[str, str] | None) -> tuple[str, str | None]:
    """A row naming no orientation, with the one the row above serves it, when both are by one method
    and the row states no direction of its own, as "(X-Y)"."""
    if above is not None and method is not None and method[0] == above[0] and label_of(row)[1] is None:
        return f"{row} | {above[1]}", above[1]
    return row, None


def _take_oriented(read: Reading, row: str, orientation: str, seen: set[str]) -> None:
    """A result whose pieces' orientation the row gives, kept with its direction."""
    taken = read_row(row.replace(" | ", " "))
    if taken == "skip":
        return
    if taken is None:
        pass_over(read, row, NOT_EXACT)
        return
    for result in taken:
        keep(read, {**result, "direction": _orientations[orientation], "source_quote": row}, seen)


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The "Printed Specimen Conditions" list, to its orientation; or the newer sheets' table of how
    their pieces were printed, its header and its row."""
    return _printer_table(lines) or _specimen_list(lines)


def _printer_table(lines: list[str]) -> Specimen | None:
    """The newer sheets' table of how their pieces were printed: its header, and its row of numbers."""
    printer = next((at for at, line in enumerate(lines) if _printer.match(line)), None)
    if printer is None or printer + 1 >= len(lines) or not re.search(r"\d", lines[printer + 1]):
        return None
    return {"process": "printed", "source_quote": "; ".join(lines[printer : printer + 2])}


def _specimen_list(lines: list[str]) -> Specimen | None:
    """The "Printed Specimen Conditions" list, to its orientation."""
    if "Printed Specimen Conditions" not in lines:
        return None
    at = lines.index("Printed Specimen Conditions")
    end = next(
        (index for index, line in enumerate(lines) if index > at and line.startswith("Specimen Orientation:")), -1
    )
    listed = [line for line in lines[at : at + 7 if end < 0 else end + 1] if line != ""]
    return {"process": "printed", "source_quote": "; ".join(listed)}


def _tables_of(lines: list[str]) -> list[list[str]]:
    """The rows of each table.

    A line naming a result starts a row, and a line that names none continues it, as "Deflection
    Temperature at 0.45" wraps to "MPa (66psi) ISO 75 °C 76". A row never runs past its table.
    """
    tables: list[list[list[str]]] = []
    in_table = False
    current: list[str] | None = None
    has_digit = False
    for line in lines:
        if _header.search(line):
            in_table = True
            current = None
            tables.append([])
        elif _table_end.search(line) or line == "":
            in_table = in_table if line == "" else False
            current = None
        elif in_table:
            # A label wrapped before its values absorbs the next line, even if it names a result.
            if (current is None or has_digit or _no_result.search(current[-1])) and term_of(line) is not None:
                current = []
                tables[-1].append(current)
                has_digit = False
            if current is not None:
                current.append(line)
                has_digit = has_digit or bool(re.search(r"\d", line))
    return [[" ".join(row) for row in table] for table in tables]
