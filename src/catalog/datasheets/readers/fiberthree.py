"""Reads FiberThree's technical data sheets (December 2024 and 2025).

One template: "technical datasheet", the product's name and a month, then tables headed "Test method
Unit Typical value". The mechanical table gives a second number beside each result, its quality grade
by VDI 3405 Part 7, which is no tolerance and is left out of the quote.

A row says "printed specimen" when its piece was one, and a note that every value is otherwise the base
material's: so a tensile strength without those words, and heat deflection, are left out. Tensile
results are given with the piece's lines along the pull, across it and at 45°, "x-y (0°)" first, which
is the one kept. The starred rows' pieces were conditioned.
"""

import re

from catalog.datasheets.record import Range, Reading, Specimen, reading
from catalog.datasheets.results import leave_out, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import needs_printed_specimen

#: Why a result the sheet does not call a printed specimen's is left out.
BASE_MATERIAL = "the sheet says a value is the base material's unless it says otherwise, and its row does not"

_TITLE = "technical datasheet"
_month = re.compile(r"[A-Z][a-z]+ \d{4}")
_table = re.compile(r"(Mechanical|Thermal|Other) properties Test method")
#: What ends a table: its footnotes, or the next one's header.
_table_end = re.compile(r"\* Test specimen|.* Test method Units?\b")
#: A row up to its result, which follows its unit: what comes after is its grade, or a remark.
_row = re.compile(r"(?P<upto>.*? (?:g/ cm³|\(k?N/mm²\)|kJ/m²|%|°C)) (?P<value>--|[<>]? ?\d[\d.,]*(?: °C)?)(?= |$)")
_printed = re.compile(r"Test specimen printed: [^;]+; v=[^;]+")
_conditioned = re.compile(r"conditioned (\d+h at \d+% R)F")
_settings = {
    "nozzle": "Temperature nozzle Fiberthree GmbH °C ",
    "bed": "Temperature build plate Fiberthree GmbH °C ",
    "chamber": "Temperature build chamber Fiberthree GmbH °C ",
    "fan": "Fan cooling Fiberthree GmbH % ",
    "print_speed": "Printing speed Fiberthree GmbH mm/s ",
}
_NOZZLE_SIZE = "Nozzle diameter Fiberthree GmbH mm ≥ "


def read_fiberthree(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    if _TITLE not in lines[:-2] or "www.fiberthree.com" not in text:
        return None
    title, month = lines[lines.index(_TITLE) + 1 :][:2]
    read = reading(title, month if _month.fullmatch(month) else None, _specimen_of(text))
    _take_results(read, _rows_of(lines), _conditioning(text))
    for name, label in _settings.items():
        read[name] = _range(_setting(lines, label))  # type: ignore[literal-required]
    smallest = _range(_setting(lines, _NOZZLE_SIZE))
    read["min_nozzle"] = None if smallest is None else smallest["min"]
    return read


def _specimen_of(text: str) -> Specimen | None:
    said = _printed.search(text)
    return None if said is None else {"process": "printed", "source_quote": said[0]}


def _conditioning(text: str) -> str | None:
    """How the starred rows' pieces were kept: "24h at 50% RH", which the sheet writes "RF", its German."""
    said = _conditioned.search(text)
    return None if said is None else f"{said[1]}H"


def _rows_of(lines: list[str]) -> list[str]:
    """The results' rows, up to their result, of every table of them: none wraps onto a second line."""
    rows: list[str] = []
    in_table = False
    for line in lines:
        if _table_end.match(line):
            in_table = _table.match(line) is not None
        elif in_table and (found := _row.match(line)) and found["value"] != "--":
            rows.append(found[0])
    return rows


def _take_results(read: Reading, rows: list[str], conditioning: str | None) -> None:
    seen: set[str] = set()
    for row in rows:
        property = label_of(row)[0]
        if property is not None and needs_printed_specimen(property) and "printed specimen" not in row:
            leave_out(read, row, BASE_MATERIAL)
        else:
            take_row(read, row, seen, conditioning if "*" in row else None)


def _setting(lines: list[str], label: str) -> str:
    """What follows a setting's label on its line; nothing when no line has it."""
    return next((line.removeprefix(label) for line in lines if line.startswith(label)), "")


def _range(setting: str) -> Range | None:
    """A setting's range: "Max. 80" and "RT - 60", from room temperature, say only its highest."""
    return range_of(re.sub(r"^(?:max\.?|RT -) ", "< ", setting, flags=re.IGNORECASE).replace(",", "."))
