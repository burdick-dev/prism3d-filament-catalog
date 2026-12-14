"""Reads SUNLU's technical data sheets.

One template, numbered "SL-TE-WI-…", in English or in Chinese and English side by side. Page one
names the product and has one table of results, its rows headed "(X-Y)" or "(Z-X)" for how the piece
lay. Page two has the "Recommended Printing Parameters": nozzle temperatures, each beside the print
speeds it is for, then the plate and drying temperatures. Page three's note [1] says how the test
pieces were printed ("Test specimens were printed at a printing speed of …", or in the Chinese
sheets "测试样条打印速度 …"); with it, every result is kept, and without it only the properties of
the plastic itself, such as density.

The plate's and the drying temperature are read only when they are numbers: "Plate Temp. /" gives
none. The drying temperature is kept only when it is one number, as the record holds one; "60-65℃"
is left out. "Room Temp." is not read as the chamber, since the sheets do not say it is one, and
"Cooling Fan Open/Close" gives no value.
"""

import re

from catalog.datasheets.record import Range, Reading, Specimen, num, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import term_of

#: The sheet's document number, which only SUNLU's sheets carry.
_number = re.compile(r"^(?:Number|文件编号)\s+SL-TE-WI-\d+")
#: The results table's header, or its last line where the Chinese sheets wrap it.
_header = re.compile(r"Typical Values$")
#: The line under the table: its chemical resistance, which this reader does not take.
_table_end = re.compile(r"(?:^|\s)Chemical(?:\s+\d+)?$")
#: A section's name within the table, such as "Mechanical" or "热 性 能 Thermal".
_section = re.compile(r"^(?:[^A-Za-z]*\s)?(?:Mechanical|Thermal|Others)$")
#: A test method, which every row names after its label.
_method = re.compile(r"\b(?:ISO|IEC|UL|ASTM)\s*\d")
#: One of the print settings' ranges, such as "200-260", "50 -100", "≤450" or "<250mm/s".
_range = r"[<>≤≥]?\s*\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?\s*(?:°C|mm/s)?"
#: A line of the nozzle table: a temperature range, then the print speeds it is for, or "/" for none.
_nozzle_row = re.compile(rf"^(?P<nozzle>{_range})\s+(?P<speed>{_range}|/)$")
#: The note saying the results' pieces were printed, in English or in Chinese.
_printed = re.compile(r"^\[1\]\s*(?:Test specimens were printed\b|测试样条打印)")


def read_sunlu(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not SUNLU's template."""
    lines = [line.strip() for line in normalize(text).replace("≦", "≤").replace("≧", "≥").split("\n")]
    title = _title_of(lines)
    if (
        title is None
        or not any(_number.search(line) for line in lines)
        or not any(_header.search(line) for line in lines)
    ):
        return None
    # "Version A/1" under the document number, or "版本/版次 A/1".
    version = next((found[1] for line in lines if (found := re.match(r"^(?:Version|版本/版次)\s+(\S+)", line))), None)
    read = reading(title, version, _specimen_of(lines))
    _settings(read, lines)
    seen: set[str] = set()
    for row in _rows_of(lines):
        take_row(read, row, seen)
    keep_printed(read)
    return read


def _title_of(lines: list[str]) -> str | None:
    """The product the sheet names: after "Product Name:" on its line, or on the lines below it to
    "Product features". The Chinese sheets can break the name over lines with Chinese between, as
    "ABS", "阻燃" (flame retardant), "(ABS-FR)": the lines in Chinese alone are left out, and the rest
    are the name, "ABS (ABS-FR)"."""
    at = next((index for index, line in enumerate(lines) if line.startswith("Product Name:")), None)
    if at is None:
        return None
    same = lines[at].removeprefix("Product Name:").strip()
    if same:
        return same
    named: list[str] = []
    for line in lines[at + 1 :]:
        if "Product features" in line:
            break
        if re.search(r"[A-Za-z0-9]", line):
            named.append(line)
    return " ".join(named) or None


def _specimen_of(lines: list[str]) -> Specimen | None:
    """Note [1], which says how the results' pieces were printed, with the line it wraps onto."""
    at = next((index for index, line in enumerate(lines) if _printed.search(line)), None)
    if at is None:
        return None
    note = [lines[at]]
    if at + 1 < len(lines) and lines[at + 1] != "" and not lines[at + 1].startswith("["):
        note.append(lines[at + 1])
    return {"process": "printed", "source_quote": " ".join(note)}


def _settings(read: Reading, lines: list[str]) -> None:
    """The print settings, from "Recommended Printing Parameters".

    Under "Nozzle Temp." each line is a nozzle range and the print speeds it is for, as "200-210
    50-100" and "210-240 100-200": the nozzle runs from the lowest to the highest of them, and so
    does the speed.
    """
    at = next((index for index, line in enumerate(lines) if line.endswith("Nozzle Temp.")), None)
    if at is None:
        return
    nozzles: list[Range] = []
    speeds: list[Range] = []
    for line in lines[at + 1 :]:
        if re.search(r"Plate Temp\.", line):
            break
        row = _nozzle_row.match(line)
        if row is None:
            continue
        nozzle, speed = range_of(row["nozzle"]), range_of(row["speed"])
        if nozzle is not None:
            nozzles.append(nozzle)
        if speed is not None:
            speeds.append(speed)
    read["nozzle"] = _span(nozzles)
    read["print_speed"] = _span(speeds)
    read["bed"] = _setting(lines, r"Plate Temp\.")
    drying = _setting(lines, r"Drying Temp\.")
    if drying is not None and drying["min"] is not None and drying["min"] == drying["max"]:
        read["drying"] = {"temperature": drying["min"], "hours": None}


def _setting(lines: list[str], label: str) -> Range | None:
    """The first range after ``label`` on its line, such as "Plate Temp. 50-60℃"."""
    found = next((match for line in lines if (match := re.search(rf"{label}(.*)$", line))), None)
    return None if found is None else range_of(found[1])


def _span(ranges: list[Range]) -> Range | None:
    """From the lowest of ``ranges`` to the highest. An end that one of them leaves open stays open."""
    if not ranges:
        return None
    lows = [each["min"] for each in ranges]
    highs = [each["max"] for each in ranges]
    return {
        "min": None if None in lows else num(min(low for low in lows if low is not None)),
        "max": None if None in highs else num(max(high for high in highs if high is not None)),
    }


def _rows_of(lines: list[str]) -> list[str]:
    """The results table's rows.

    Each row names its test method after its label, so a line before the method continues the label
    the PDF wrapped, as "(X-Y) Izod Impact Strength of Notched", "Specimen", "ISO 180 23℃ KJ/m2 8±3".
    A line with no letter, such as the "-6" of "101 ×10" "-6", continues the row above.

    The table can run on in page two's right-hand column, below the print settings. From the page's
    header on, lines are passed over until one names a test method, which starts the table's next row.
    A label wrapped before that line is kept with it: a line naming a result, with no number, starts
    a label, and the lines after it continue it, until a line with a number and no method, such as a
    setting, shows it was no label.
    """
    rows: list[str] = []
    in_table = False
    paused = False
    label: list[str] = []
    for line in lines:
        kind = _kind(line, in_table)
        in_table = _in_table_after.get(kind, in_table)
        paused, label = _after(kind, line, (paused, label), rows)
    return rows


#: Whether a line of each kind that opens or closes a table leaves the reader in one.
_in_table_after = {"header": True, "end": False}


def _kind(line: str, in_table: bool) -> str:
    """What the line is: a table's "header" or "end", a line to "skip", a line with a "number" and no
    method, or other "text"."""
    if _header.search(line):
        return "header"
    if _table_end.search(line):
        return "end"
    return _kind_inside(line) if in_table else "skip"


def _kind_inside(line: str) -> str:
    if line == "" or _section.search(line):
        return "skip"
    return "number" if _number.search(line) else "text"


def _after(kind: str, line: str, state: tuple[bool, list[str]], rows: list[str]) -> tuple[bool, list[str]]:
    """Whether the rows are still passed over after the line, and the label wrapped so far."""
    paused, label = state
    if kind == "header":
        return False, label
    if kind == "number":
        return True, []
    if kind == "text":
        return _text_line(line, state, rows)
    return paused, label


def _text_line(line: str, state: tuple[bool, list[str]], rows: list[str]) -> tuple[bool, list[str]]:
    paused, label = state
    if paused:
        return _after_values(line, label, rows)
    if _continues_row(line, rows):
        rows[-1] += f" {line}"
    else:
        rows.append(line)
    return paused, label


def _continues_row(line: str, rows: list[str]) -> bool:
    return bool(rows) and (not _method.search(rows[-1]) or not re.search(r"[A-Za-z]", line))


def _after_values(line: str, label: list[str], rows: list[str]) -> tuple[bool, list[str]]:
    """Whether the rows are still passed over after ``line``, and the label wrapped so far. A line
    naming a test method ends the label and is the row's."""
    if _method.search(line):
        rows.append(" ".join([*label, line]))
        return False, label
    return True, _wrapped_label(line, label)


def _wrapped_label(line: str, label: list[str]) -> list[str]:
    """A line with a number and no method shows the label was none; a line naming a result starts one."""
    if re.search(r"\d", line):
        return []
    if label or term_of(line) is not None:
        return [*label, line]
    return label
