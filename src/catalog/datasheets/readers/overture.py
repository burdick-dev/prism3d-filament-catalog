"""Reads Overture's technical data sheets (Version 5.1 and 5.2).

"OVERTURE … TECHNICAL DATA SHEET", then "Physical Properties" and "Mechanical Properties" tables
headed "Property Testing method Typical value", one row per line, and "Recommended Printing
Conditions". The sheet says how its test pieces were made: "All testing specimens were printed under
the following conditions:", and on the next line the nozzle temperature, speed, bed temperature and
infill. Results that depend on a test piece are kept only with that statement, or, without it, when
their row names a direction (catalog.datasheets.specimens).

A sheet with no such title line, as Rock PLA's, is named by its opening sentence instead: "Rock
PLA is a unique PLA composite …" (catalog.datasheets.text.opening_title).

Some sheets add tables for another product, headed such as "Mechanical Properties (Carbon Fiber)",
"(Transparent)" or "(Other filament)". Which filament the database's entry is, the sheet cannot
say, so those tables' rows are listed under ``unparsed``. So are the rows of Easy Nylon's "(Wet
Status)" table; its "(Dry State)" table is read as dry.

Version 5.2 sheets draw some cells out of line, so the text runs two rows together: a row whose
label and value are not on one line is listed under ``unparsed`` or left out, never joined.

A sheet whose text holds a second statement of how its pieces were printed, apart from its own
heading, carries text it does not draw: TPU 2.0's text layer holds an older sheet's rows under the
values it shows. Such a sheet is not this reader's.

A sheet whose pieces were printed at a nozzle temperature more than ``_MARGIN`` outside the range it
recommends states conditions copied from another sheet: ABS's says 205 °C, PLA's temperature,
beside its own 245–265 °C. Its results that depend on a test piece are held back, though their rows
name a direction, and why is listed under ``unparsed``.
"""

import re

from catalog.datasheets.record import Reading, Specimen, num, reading
from catalog.datasheets.results import NOT_EXACT, keep, pass_over
from catalog.datasheets.rows import plain, read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, opening_title, range_of
from catalog.datasheets.vocabulary import term_of

_title = re.compile(r"^(OVERTURE\b.*?)\s*TECHNICAL DATA SHEET$")
#: A results table's heading, such as "Physical Properties" or "Mechanical Properties (Dry State)".
_heading = re.compile(r"^(Physical|Mechanical) Properties(?:\s*\((?P<qualifier>[^)]*)\))?$")
#: The site the sheet's footer names: how the reader knows the template, not a URL it trusts.
_site = re.compile(r"www\.overture3d\.com")
_settings_heading = "Recommended Printing Conditions"
#: Lines that end a table or the settings.
_end = re.compile(r"^(USA:|Recommended Printing Conditions|Based on|Disclaimer|Tested with|All testing specimens)")
_printed = "All testing specimens were printed under the following conditions:"
_conditions = re.compile(r"^nozzle temperature\s*=")


def read_overture(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not Overture's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    title = next((found[1] for line in lines if (found := _title.match(line))), None) or opening_title(lines)
    if title is None or not _is_overture(lines):
        return None
    read = reading(title, _footer_of(lines), _specimen_of(lines))
    _settings(read, lines)
    doubt = _doubt(read)
    _read_rows(read, lines)
    keep_printed(read, doubt=doubt)
    return read


def _is_overture(lines: list[str]) -> bool:
    """Whether the lines hold Overture's site, a results table and only drawn statements."""
    return any(_site.search(line) for line in lines) and any(_heading.match(line) for line in lines) and _drawn(lines)


def _footer_of(lines: list[str]) -> str | None:
    """The footer's "Version 5.1 August 2024"; the line above the title says "July. 2024 Version 5.1"
    but is not drawn."""
    footer = next(
        (found for line in lines if line.startswith("USA:") and (found := re.search(r"\bVersion\s+(\d.*)$", line))),
        None,
    )
    return None if footer is None else footer[1].strip()


def _read_rows(read: Reading, lines: list[str]) -> None:
    """Keeps the rows of the dry tables and lists the rest."""
    seen: set[str] = set()
    for row, qualifier in _rows_of(lines):
        if qualifier is None or re.fullmatch(r"dry\s+state", qualifier, re.IGNORECASE):
            _take_dry(read, row, qualifier, seen)
        else:
            _pass_over_other(read, row, qualifier)


def _take_dry(read: Reading, row: str, qualifier: str | None, seen: set[str]) -> None:
    taken = read_row(row, conditioning=None if qualifier is None else "dry")
    if taken == "skip":
        return
    # Each row has one value cell: a second number is a value the PDF split, as in
    # "4.85 ± 0. 35", never a second result.
    if taken is None or len(taken) != 1:
        pass_over(read, row, NOT_EXACT, values=False)
    else:
        keep(read, taken[0], seen)


def _pass_over_other(read: Reading, row: str, qualifier: str) -> None:
    why = (
        f"from the sheet's ({qualifier}) table: the dry results are read"
        if re.search(r"\bwet\b", qualifier, re.IGNORECASE)
        else f"from the sheet's ({qualifier}) table, which may be another product's"
    )
    # One value cell a row: more than one result is a value the PDF split, so none is taken.
    one = read_row(row)
    values = isinstance(one, list) and len(one) == 1
    pass_over(read, row, why, listed=f"(from the sheet's ({qualifier}) table) {row}", values=values)


#: How far, in °C, the pieces may be printed past the recommended nozzle range: Easy Nylon's are
#: printed at 265 °C beside 245–260 °C, PLA +'s at 240 °C (PETG's) beside 190–230 °C.
_MARGIN = 5


def doubts(text: str) -> bool:
    """Whether this reader doubts, from the sheet's text alone, how the sheet says its pieces were
    printed, so the checks hold back what it held back however a record was made."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    read = reading("", None, _specimen_of(lines))
    _settings(read, lines)
    return _doubt(read) is not None


def _doubt(read: Reading) -> str | None:
    """Drops the statement of how the pieces were printed when its nozzle temperature is outside the
    sheet's own recommended range, so the results that depend on it are held back, though their rows
    name a direction. Why it did, or ``None``."""
    specimen, nozzle = read["specimen"], read["nozzle"]
    if specimen is None or nozzle is None:
        return None
    printed = re.search(r"nozzle temperature\s*=\s*(\d+(?:\.\d+)?)", specimen["source_quote"])
    low, high = nozzle.get("min"), nozzle.get("max")
    if printed is None or (low is None and high is None):
        return None
    if not _outside(float(printed[1]), low, high):
        return None
    return _hold_back(read, specimen, printed[1], low, high)


def _outside(at: float, low: float | None, high: float | None) -> bool:
    """Whether ``at`` is more than ``_MARGIN`` outside the range. Rounded, so a temperature exactly
    the margin away, such as 251.1 beside 256.1, is within it."""
    below = low is not None and round(low - at, 6) > _MARGIN
    above = high is not None and round(at - high, 6) > _MARGIN
    return below or above


def _hold_back(read: Reading, specimen: Specimen, printed: str, low: float | None, high: float | None) -> str:
    read["specimen"] = None
    why = f"its pieces were printed at {printed} °C, outside the nozzle range it recommends"
    read["unparsed"].append(f"(held back: {why}) " + specimen["source_quote"])
    recommends = "–".join(f"{num(end)}" for end in (low, high) if end is not None)
    return (
        f"it depends on its test piece, and its reader doubts the sheet's word that they were printed: "
        f"at {printed} °C, outside the {recommends} °C it recommends"
    )


def _drawn(lines: list[str]) -> bool:
    """Whether every statement of how the pieces were printed sits under its own heading.

    One that does not is text the sheet carries but does not draw.
    """
    return all(at > 0 and lines[at - 1] == _printed for at, line in enumerate(lines) if _conditions.match(line))


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The first statement that the pieces were printed, and how, with the note on infill above it."""
    at = next((index for index, line in enumerate(lines) if line == _printed), -1)
    if at < 0 or at + 1 >= len(lines) or not _conditions.match(lines[at + 1]):
        return None
    infill = "Tested with 3D printed specimen of 100% infill"
    quoted = [infill] if infill in lines[:at] else []
    return {"process": "printed", "source_quote": "; ".join([*quoted, lines[at], lines[at + 1]])}


def _rows_of(lines: list[str]) -> list[tuple[str, str | None]]:
    """Each results table's rows, with what the table's heading says in brackets, if anything.

    A line naming a result is a row; any other line is left out, as the sheet wraps no cell. The
    label is named as the row reader names it, so "Young’s modulus" is one.
    """
    rows: list[tuple[str, str | None]] = []
    in_table = False
    qualifier: str | None = None
    for line in lines:
        heading = _heading.match(line)
        if heading:
            in_table = True
            qualifier = heading["qualifier"]
        elif _end.search(line):
            in_table = False
        elif in_table and term_of(plain(line)) is not None:
            rows.append((line, qualifier))
    return rows


#: What the "Recommended Printing Conditions" table's lines are, by the reading they fill.
_labels = (
    ("nozzle", r"^Nozzle temperature\b"),
    ("bed", r"^Build plate temperature\b"),
    ("fan", r"^Cooling fan\b"),
    ("print_speed", r"Printing speed\b"),
)


def _settings(read: Reading, lines: list[str]) -> None:
    """The "Recommended Printing Conditions" table's temperatures, fan, speed and drying."""
    if _settings_heading not in lines:
        return
    at = lines.index(_settings_heading) + 1
    end = _settings_end(lines, at)
    for line in (re.sub(r"[˚º]", "°", line) for line in lines[at:end]):
        _read_labelled(read, line)
        _read_drying(read, line)


def _settings_end(lines: list[str], at: int) -> int:
    return next(
        (index for index in range(at, len(lines)) if _end.search(lines[index]) or _heading.match(lines[index])),
        len(lines),
    )


def _read_labelled(read: Reading, line: str) -> None:
    for key, label in _labels:
        if re.search(label, line, re.IGNORECASE) and read[key] is None:  # type: ignore[literal-required]
            read[key] = range_of(re.sub(label, " ", line, flags=re.IGNORECASE))  # type: ignore[literal-required]


def _read_drying(read: Reading, line: str) -> None:
    drying = re.search(r"(\d+(?:\.\d+)?)\s*\(?\s*°\s*C\s*\)?\s*/\s*(\d+(?:\.\d+)?)\s*h\b", line, re.IGNORECASE)
    if re.search(r"Drying temp", line, re.IGNORECASE) and drying and read["drying"] is None:
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}
