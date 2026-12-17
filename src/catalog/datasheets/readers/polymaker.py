"""Reads Polymaker's technical data sheets (template V5.x).

"Technical Data Sheet", the version ("V5.4"), the product, then tables headed "Property Testing
Method Typical Value" under PHYSICAL, THERMAL and MECHANICAL PROPERTIES, the recommended printing
conditions, and most often a list headed "HOW TO MAKE SPECIMENS" saying how the test pieces were
printed. The text layer keeps a table's rows in order, but puts a mechanical row's test method, and
sometimes its value, on lines of their own: a line naming a result starts a row, and the lines
under it continue it.

Each mechanical row names its direction, "(X-Y)" or "(Z)", so results keep it. A sheet without the
specimen list, such as PolyLite ABS's V5.5, does not say how its pieces were made: only its
properties of the plastic itself, such as density, are kept, and the results that depend on a test
piece are excluded. Nylon sheets give a "Dry Status" and a "Wet Status" mechanical table, dry first;
the dry results are kept, and a wet result only where the dry table has none. A table whose note says
"All specimens were annealed", as both of CoPA's do, is excluded. PolySonic's sheets give a "Classic
Speed" and a "High Speed" table, whose classic results are kept, and settings for each speed, read as
one range.

CosPLA's one file holds a whole sheet for each of its two versions: :func:`read_cospla` reads both.

Polymaker's newer one-page sheets set their labels and values apart, column by column: they are
read from where their text sits (catalog.datasheets.readers.polymaker_layout). Panchroma's one sheet
for several products is neither template: catalog.datasheets.readers.polymaker_panchroma reads it.
"""

import itertools
import re
from typing import Literal

from catalog.datasheets.record import Columns, Range, Reading, Specimen, num, reading
from catalog.datasheets.results import ANNEALED, leave_out, pass_over, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

#: A results table's header.
_header = "Property Testing Method Typical Value"
#: Lines that end a results table: the next heading, the next table's header, or a note.
_table_end = re.compile(
    r"^(Property Typical Value|Parameter$|Note:|DISCLAIMER|\* ?Based on|\*All specimens"
    r"|Material (Adhesion|Compatibility)|[A-Z][A-Z ]+ (PROPERTIES|DATA|CURVE|CONDITIONS|SPECIMENS?)\b)"
)
#: Lines that continue the row above: its test method, its value, or the rest of its wrapped label.
_continues = re.compile(r"^(ISO|ASTM|GB\s*/\s*T|DIN|N/A|\(|[a-z0-9]|-\s*\d)")
#: The mechanical tables' headings on nylon sheets, in the order their tables follow.
_status = re.compile(r"^MECHANICAL PROPERTIES \((Dry|Wet) Status\)$")
#: The note saying a table's pieces were annealed.
_annealed = re.compile(r"^\*\s*All specimens were annealed\b")
#: Where one sheet of a file holding several starts.
_sheet_start = re.compile(r"^(?=Technical Data Sheet\nV\d)", re.MULTILINE)
#: A heading, such as "RECOMMENDED PRINTING CONDITIONS".
_heading = re.compile(r"[A-Z][A-Z&]*( [A-Z&]+)+:?")
#: The list saying how the test pieces were printed ends at the disclaimer.
_specimen_end = re.compile(r"^(DISCLAIMER|The typical values)")


def read_polymaker(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    if (
        len(lines) < 3
        or lines[0] != "Technical Data Sheet"
        or not re.fullmatch(r"V\d+(\.\d+)+", lines[1])
        or _header not in lines
        or not any("Polymaker" in line for line in lines)
    ):
        return None
    title = lines[2].replace("️", "")
    read = reading(title, lines[1], _specimen_of(lines))
    _settings(read, lines)
    seen: set[str] = set()
    for row, conditioning, annealed in _rows_of(lines):
        if annealed and isinstance(read_row(row), list):
            leave_out(read, row, ANNEALED)
        elif row.startswith("Low temperature"):
            # An impact strength at -30 °C: the catalog has no place for it apart from the usual one.
            pass_over(
                read, row, "an impact strength at a low temperature, which the catalog has no place for", values=False
            )
        else:
            take_row(read, row, seen, conditioning)
    absorption = next((line for line in lines if re.match(r"^Equilibrium water absorption\b", line)), None)
    if absorption is not None:
        take_row(read, absorption, seen)
    keep_printed(read)
    return read


def read_cospla(text: str) -> Columns | None:
    """CosPLA's file, a reading per version, or ``None`` when it is not that file: a sheet titled
    "PolyLite™ CosPLA Version A", then one titled "PolyLite™ CosPLA Version B"."""
    versions: dict[str, Reading] = {}
    for part in _sheet_start.split(normalize(text)):
        read = read_polymaker(part)
        named = None if read is None else re.search(r"\bCosPLA Version ([A-Z])$", read["title"])
        if read is not None and named:
            versions[named[1].lower()] = read
    # Neither version is the plain one: "CosPLA" alone does not say which it is.
    return Columns("CosPLA", None, "PLA", versions) if len(versions) > 1 else None


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The list under "HOW TO MAKE SPECIMENS", when it gives the print settings of the pieces.

    The list runs to the disclaimer or the next heading. Without either, where it ends is not
    known, and a list cut short is no quote of it: the sheet then gives no specimen.
    """
    if "HOW TO MAKE SPECIMENS" not in lines:
        return None
    at = lines.index("HOW TO MAKE SPECIMENS")
    end = next(
        (
            index
            for index, line in enumerate(lines)
            if index > at and (_specimen_end.search(line) or _heading.fullmatch(line))
        ),
        -1,
    )
    if end < 0:
        return None
    listed = [line for line in lines[at:end] if line != ""]
    if not any(line.startswith("Printing temperature") for line in listed):
        return None
    return {"process": "printed", "source_quote": "; ".join(listed)}


def _settings(read: Reading, lines: list[str]) -> None:
    """The recommended printing conditions, one to a line under "Parameter". A line "High-speed:"
    widens the range of the setting above it, given for the classic speed."""
    if "Parameter" not in lines:
        return
    above: Literal["nozzle", "print_speed"] | None = None
    for line in lines[lines.index("Parameter") + 1 :]:
        if _specimen_end.search(line) or line.startswith(("TENSILE TESTING", "HOW TO MAKE", "Printing temperature")):
            break
        classic = read[above] if above is not None else None
        if line.startswith("High-speed") and above is not None and classic is not None:
            read[above] = _widest(classic, setting_range(line))
            continue
        above = None
        if line.startswith("Nozzle temperature"):
            read["nozzle"] = setting_range(line)
            above = "nozzle"
        elif line.startswith("Build plate temperature"):
            read["bed"] = setting_range(line)
        elif line.startswith("Printing speed"):
            read["print_speed"] = setting_range(line)
            above = "print_speed"
        elif line.startswith("Drying setting"):
            drying = re.fullmatch(r"Drying setting (\d+(?:\.\d+)?)\s*[˚°]\s*C for (\d+(?:\.\d+)?)\s*h", line)
            if drying:
                read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}


def _widest(one: Range, other: Range | None) -> Range:
    """The range covering both, where each end is known."""
    if other is None:
        return one
    lows = [end for end in (one["min"], other["min"]) if end is not None]
    highs = [end for end in (one["max"], other["max"]) if end is not None]
    return {"min": min(lows, default=None), "max": max(highs, default=None)}


def setting_range(line: str) -> Range | None:
    """A setting's range; "Up to 300 (mm/s)" is only its highest."""
    found = range_of(line)
    if found is not None and re.search(r"\bUp to\b", line, re.IGNORECASE):
        return {"min": None, "max": found["max"]}
    return found


def _rows_of(lines: list[str]) -> list[tuple[str, str | None, bool]]:
    """The rows of every results table, each with how its pieces were kept when the sheet says, and
    whether they were annealed.

    A line that starts a label starts a row; a test method, a value or a wrapped label continues
    the row above. A row never runs past its table.
    """
    statuses = [
        (match[1].lower(), bool(_annealed.match(note)))
        for line, note in itertools.zip_longest(lines, lines[1:], fillvalue="")
        if (match := _status.match(line))
    ]
    mechanical = next(
        (index for index, line in enumerate(lines) if line.startswith("MECHANICAL PROPERTIES")), len(lines)
    )
    rows: list[tuple[str, str | None, bool]] = []
    in_table = False
    open = False
    conditioning: str | None = None
    annealed = False
    for index, line in enumerate(lines):
        if line == _header:
            in_table = True
            open = False
            # Each mechanical table, in order, under its heading's status.
            conditioning, annealed = statuses.pop(0) if index > mechanical and statuses else (None, False)
        elif _table_end.search(line):
            in_table = False
        elif in_table and line != "":
            if _continues.search(line) and open:
                rows[-1] = (f"{rows[-1][0]} {line}", *rows[-1][1:])
            else:
                rows.append((line, conditioning, annealed))
                open = True
    return rows
