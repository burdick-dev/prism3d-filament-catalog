"""Reads nobufil's "Technical Datasheet" (versions 23.12 to 25.02, one template).

Its table has a column for printed pieces, "FDM H", and one for injection-moulded ones, "Injection".
A row may fill only one of them, and its text does not say which, so each value's column is found from
where it sits (catalog.datasheets.layout). Only printed results are kept. The sheet does not say what
its "H" stands for, so no direction is taken from it.
"""

import re

from catalog.datasheets.layout import Item
from catalog.datasheets.record import Drying, Range, Reading, reading
from catalog.datasheets.results import leave_out, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.specimens import MOULDED
from catalog.datasheets.text import normalize, spread_of
from catalog.datasheets.vocabulary import needs_printed_specimen

_PRINTED, _INJECTED = "FDM H", "Injection"
#: How far a piece of text may sit from its row's baseline, or from its column's start, in points.
_SLACK = 3

_title = re.compile(r"(?P<title>.+)\nNobufil .+ is a sustainable\b")
_version = re.compile(r"^version (\d+\.\d+)$", re.MULTILINE)
#: "Pre-dry material for 3-6 hours at 60°C (max.)." Its temperature may be a range, which is none.
_drying = re.compile(r"Pre-dry material for \S+ hours at (\d+)°C")


def read_nobufil(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not this template."""
    text = normalize(text)
    title = _title.search(text)
    columns = {name: _find(items, name) for name in ("Properties", _PRINTED, _INJECTED, "Print settings")}
    if title is None or None in columns.values():
        return None
    version = _version.search(text)
    read = reading(title["title"], None if version is None else version[1])
    read["specimen"] = {"process": "printed", "source_quote": _PRINTED}
    seen: set[str] = set()
    for row in _rows(items):
        _take(read, row, {name: at["x"] for name, at in columns.items() if at is not None}, seen)
    read["nozzle"] = _setting(text, "Print temperature")
    read["bed"] = _setting(text, "Bed temp")
    read["fan"] = _setting(text, "Fan Speed")
    read["drying"] = _drying_of(text)
    return read


def _find(items: list[Item], text: str) -> Item | None:
    return next((item for item in items if item["text"] == text), None)


def _rows(items: list[Item]) -> list[list[Item]]:
    """The table's rows, each left to right: what shares a baseline, between its header and the settings."""
    marks = [_find(items, "Properties"), _find(items, "Print settings")]
    top, bottom = (mark["y"] for mark in marks if mark is not None)
    inside = [item for item in items if bottom < item["y"] < top - _SLACK]
    labels = [item for item in inside if abs(item["x"] - min(each["x"] for each in inside)) < _SLACK]
    rows = [[item for item in inside if abs(item["y"] - label["y"]) < _SLACK] for label in labels]
    return [sorted(row, key=lambda item: item["x"]) for row in rows]


def _take(read: Reading, row: list[Item], columns: dict[str, float], seen: set[str]) -> None:
    """One row's printed result, kept, and its injection-moulded one, left out; a property of the
    plastic itself is kept from either column."""
    cells = {name: [item for item in row if abs(item["x"] - columns[name]) < _SLACK] for name in (_PRINTED, _INJECTED)}
    values = [item for each in cells.values() for item in each]
    label, *rest = [item for item in row if item not in values]
    property = label_of(label["text"])[0]
    for name, found in cells.items():
        for value in found:
            quote = " | ".join(normalize(item["text"]) for item in (label, value, *rest))
            if name == _INJECTED and property is not None and needs_printed_specimen(property):
                leave_out(read, quote, MOULDED)
            else:
                take_row(read, quote, seen)


def _setting(text: str, label: str) -> Range | None:
    """A setting's range: "260°C ± 10" is 250 to 270, and "max. 15%" only its highest."""
    found = re.search(rf"^{label} (.+)$", text, re.MULTILINE)
    return None if found is None else spread_of(found[1].replace("max. ", "< "))


def _drying_of(text: str) -> Drying | None:
    """Its temperature; the hours are always a range."""
    found = _drying.search(text)
    return None if found is None else {"temperature": int(found[1]), "hours": None}
