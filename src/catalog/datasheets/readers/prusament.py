"""Reads Prusament's technical data sheets ("Technical datasheet … by Prusa Polymers", 2021 to 2025).

One template: an "Identification" list whose "Chemical Name" says what the filament is made of
(catalog.datasheets.composition), "Recommended print settings", a "Typical material properties" table, and most often a
table of "Mechanical properties of 3D printed testing specimens", whose footnote says how its pieces
were printed. The first table does not say how its pieces were made: only its properties of the
plastic itself, such as density, are kept, and the results that depend on a test piece are excluded.

The printed table has a column per print direction, "Horizontal" and "Vertical xz". Its rows do
not name their direction, so each result is quoted with the table's header, which does, and its
row, as "<header> | <row>". The horizontal results are X-Y, as other makers' sheets label pieces
printed flat. The vertical ones are excluded: Prusa's vertical pieces stand on their edge and are
still loaded along their layers, so they are not the database's Z.
"""

import re

from catalog.datasheets.composition import row_of
from catalog.datasheets.record import Range, Reading, Specimen, num, reading
from catalog.datasheets.results import NOT_EXACT, keep, leave_out, pass_over, stated, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

#: The printed table's heading, and the mark of the footnote that says how its pieces were printed.
_printed_heading = re.compile(r"^Mechanical properties of 3D printed testing specimens\((\d)\)$")
#: The printed table's header, which names its columns.
_printed_header = re.compile(r"^Property\\Print Direction (Horizontal(?: Vertical xz)?) Method$")
#: One cell of a printed table's row: a result, or none.
_cell = r"\d+(?:\.\d+)?(?: ± \d+(?:\.\d+)?)?|not applicable|no break|NB\*|N/A"
#: A row of a table with one column, or with two.
_one_column = re.compile(rf"^(?P<label>.+?) (?P<horizontal>{_cell}) (?P<method>ISO .+)$")
_two_columns = re.compile(rf"^(?P<label>.+?) (?P<horizontal>{_cell}) (?P<vertical>{_cell}) (?P<method>ISO .+)$")
#: A footnote, "(1) 2.16 kg; 210 °C", and a line that ends a table.
#: Why a result from "Typical material properties" that depends on its test piece is left out.
_GENERAL = "it depends on its test piece, from the general table, which does not say how its pieces were made"
_footnote = re.compile(r"^\((\d)\)")
_table_end = re.compile(r"^(\(\d\)|\d+$|\*|Mechanical properties|Radiation shielding|Disclaimer)")


def read_prusament(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not Prusament's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    trade = _trade_of(lines)
    if trade is None:
        return None
    read = reading(trade.removeprefix("Trade Name "), _version_of(lines), _specimen_of(lines))
    _settings(read, lines)
    seen: set[str] = set()
    for row in _rows_after(lines, lines.index("Typical Value Method")):
        _general(read, row, lines, seen)
    _read_printed(read, lines, seen)
    read["made_of"] = row_of(lines, "Chemical Name", wrapped=True)
    return read


def _trade_of(lines: list[str]) -> str | None:
    """The sheet's "Trade Name Prusament …" line, when it has the template's two table markers."""
    trade = next((line for line in lines if line.startswith("Trade Name Prusament ")), None)
    return trade if _has_tables(lines) else None


def _has_tables(lines: list[str]) -> bool:
    return "Technical datasheet" in lines and "Typical Value Method" in lines


def _version_of(lines: list[str]) -> str | None:
    """The sheet's "Version: 1.2" and "Last update: 2025-01-01", as "1.2 (2025-01-01)"."""
    joined = "\n".join(lines)
    version = re.search(r"^Version: (\S+)", joined, re.MULTILINE)
    updated = re.search(r"Last update: (\S+)", joined)
    parts = []
    if version is not None:
        parts.append(version[1])
    if updated is not None:
        parts.append(f"({updated[1]})")
    return " ".join(parts) or None


def _read_printed(read: Reading, lines: list[str], seen: set[str]) -> None:
    """The rows of the printed table, kept when its footnote says how its pieces were printed."""
    header = _header_at(lines)
    if header < 0:
        return
    for row in _rows_after(lines, header):
        if _names_property(row):
            _take_printed(read, row, lines[header], seen)


def _header_at(lines: list[str]) -> int:
    return next((at for at, line in enumerate(lines) if _printed_header.match(line)), -1)


def _names_property(row: str) -> bool:
    named = term_of(row)
    return named is not None and named.term.property is not None


def _take_printed(read: Reading, row: str, header: str, seen: set[str]) -> None:
    if read["specimen"] is None:
        # A table whose footnote does not say how its pieces were printed.
        _unprinted(read, row, header)
    else:
        _printed(read, row, header, seen)


def _unprinted(read: Reading, row: str, header: str) -> None:
    """A row of the printed table whose footnote does not say how its pieces were printed: left out,
    each column's result held back on its own, quoted with the header that names its column."""
    why = "from a table of printed specimens whose footnote does not say how they were printed"
    cells = (_two_columns if "Vertical xz" in header else _one_column).match(row)
    if cells is None:
        leave_out(read, row, why)
        return
    read["excluded"].append(row)
    for column in ("horizontal", "vertical"):
        value = cells.groupdict().get(column)
        if value is None or not re.match(r"\d", value):
            continue
        for held in stated(f"{header} | {row}", why, row=f"{cells['label']} {value} {cells['method']}"):
            read["held_back"].append({**held, "direction": "XY"} if column == "horizontal" else held)


def _settings(read: Reading, lines: list[str]) -> None:
    """The "Recommended print settings", such as "Nozzle Temperature [°C] 250 ± 10"."""
    for key, label in (
        ("nozzle", "Nozzle Temperature [°C] "),
        ("bed", "Heatbed Temperature [°C] "),
        ("chamber", "Chamber Temperature [°C] "),
        ("fan", "Cooling Fan Speed [%] "),
        ("print_speed", "Print Speed [mm/s] "),
    ):
        line = next((line for line in lines if line.startswith(label)), None)
        if line is not None:
            read[key] = _setting(line.removeprefix(label))  # type: ignore[literal-required]


def _setting(value: str) -> Range | None:
    """ "250 ± 10" as 240 to 260, "up to 200" as at most 200, and "20 (0-30*)" as the 20 it recommends."""
    value = re.sub(r"\s*\(.*$", "", value)
    around = re.fullmatch(r"(\d+(?:\.\d+)?) ± (\d+(?:\.\d+)?)", value)
    if around:
        middle, spread = float(around[1]), float(around[2])
        return {"min": num(middle - spread), "max": num(middle + spread)}
    up_to = re.fullmatch(r"up to (\d+(?:\.\d+)?)", value)
    if up_to:
        return {"min": None, "max": num(float(up_to[1]))}
    if not re.fullmatch(r"\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?", value):
        return None
    return range_of(value)


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The printed table's heading and its footnote, such as "Original Prusa i3 MK3 3D printer was
    used to print testing specimens", with the settings they were printed with."""
    at = next((index for index, line in enumerate(lines) if _printed_heading.match(line)), -1)
    if at < 0:
        return None
    mark = _printed_heading.match(lines[at])
    assert mark is not None
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if index > at and line.startswith(f"({mark[1]}) ") and "printer was used to" in line
        ),
        -1,
    )
    if start < 0:
        return None
    end = next(
        (index for index, line in enumerate(lines) if index > start and re.match(r"^(\(\d\)|Disclaimer)", line)),
        len(lines),
    )
    note = [line for line in lines[start:end] if line != ""]
    return {"process": "printed", "source_quote": "; ".join([lines[at], *note])}


def _rows_after(lines: list[str], header: int) -> list[str]:
    """A table's rows, one to a line, from the line after its header to the first that ends it."""
    rows: list[str] = []
    for line in lines[header + 1 :]:
        if _table_end.match(line):
            break
        if line != "":
            rows.append(line)
    return rows


def _general(read: Reading, row: str, lines: list[str], seen: set[str]) -> None:
    """A row of "Typical material properties", which does not say how its pieces were made."""
    if re.search(r"\bnot applicable\b|\bN/A\b", row):
        return
    named = term_of(row)
    property = "" if named is None or named.term.property is None else named.term.property
    if property != "" and needs_printed_specimen(property):
        leave_out(read, row, _GENERAL)
        return
    if property == "melt_flow_rate":
        # Its test conditions are a footnote: "MFR [g/10 min](1) 14.7 ISO 1133" and "(1) 230 °C; 2.16 kg".
        mark = re.search(r"\]\((\d)\)", row)
        note = None if mark is None else next((line for line in lines if line.startswith(f"({mark[1]}) ")), None)
        if note is None or not re.search(r"\bkg\b", note):
            pass_over(read, row, "a melt flow rate whose footnote does not give its test load")
            return
        taken = read_row(f"{row}; {note}")
        if not isinstance(taken, list):
            pass_over(read, f"{row}; {note}", NOT_EXACT)
            return
        for result in taken:
            standard = result["standard"]
            keep(read, {**result, "standard": None if standard is None else re.sub(r"\s+", " ", standard)}, seen)
        return
    take_row(read, row, seen)


def _printed(read: Reading, row: str, header: str, seen: set[str]) -> None:
    """A row of the printed table naming a result: its horizontal result is kept as X-Y, quoted
    with the header that says so, and its vertical one excluded."""
    two = "Vertical xz" in header
    cells = (_two_columns if two else _one_column).match(row)
    if cells is None:
        pass_over(read, row, "its cells are not the table's columns")
        return
    if two and re.match(r"\d", cells["vertical"]):
        leave_out(
            read,
            f"{header} | {row}",
            "Vertical xz: Prusa's vertical pieces stand on their edge, still loaded along their layers, so not Z",
            listed=f"(Vertical xz) {row}",
            row=f"{cells['label']} {cells['vertical']} {cells['method']}",
        )
    horizontal = cells["horizontal"]
    if not re.match(r"\d", horizontal):
        return
    # "Impact S.Charpy notch." is notched, which the row reader knows only as "notched".
    if re.search(r"notch(?!ed)", cells["label"], re.IGNORECASE):
        pass_over(read, row, "a notched impact result the row reader cannot name as notched")
        return
    taken = read_row(f"{cells['label']} {horizontal} {cells['method']}")
    if taken == "skip":
        return
    if taken is None:
        pass_over(read, row, NOT_EXACT)
        return
    for result in taken:
        keep(read, {**result, "direction": "XY", "source_quote": f"{header} | {row}"}, seen)
