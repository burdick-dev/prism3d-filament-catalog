"""Reads Add:North's technical data sheets (2017 to 2019 and later, one template).

Its text layer gives the table column by column, so each row is rebuilt from where its text sits: its
cells share a baseline (catalog.datasheets.layout). The product's name, in the "Product" column of the
box above the table, may be set on several lines.

No sheet says how its test pieces were made, so only density and glass transition are kept. The
sheets give no print settings.
"""

import itertools
from typing import NamedTuple

from catalog.datasheets.layout import Item
from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize

#: How far a piece of text may sit from its row's baseline, or from its column's start, in points.
_SLACK = 3
#: How far down the box that names the product reaches from its headings, in points.
_BOX = 50
#: How far apart the lines of a wrapped label are at most, in points.
_LINE = 25


class _Marks(NamedTuple):
    """The pieces of text the rest of the sheet is found from."""

    revision: Item
    product: Item
    #: The first row's label, and what stands below the last.
    density: Item
    below: Item


def read_add_north(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not this template."""
    marks = _marks(items)
    if marks is None or "addnor" not in text:
        return None
    read = reading(_title(items, marks), _version(items, marks))
    seen: set[str] = set()
    for cells in _rows(items, marks):
        # A value that is "-", or missing, says nothing.
        if any(character.isdigit() for character in cells[-1]):
            take_row(read, " | ".join(cells), seen)
    keep_printed(read)
    return read


def _marks(items: list[Item]) -> _Marks | None:
    found = [
        next((item for item in items if item["text"] == text), None)
        for text in ("Revision", "Product", "Density", "DATE ISSUED")
    ]
    marks = [item for item in found if item is not None]
    return _Marks(*marks) if len(marks) == len(found) else None


def _title(items: list[Item], marks: _Marks) -> str:
    """The lines under "Product"."""
    under = [item for item in _column(items, marks.product) if marks.product["y"] - item["y"] < _BOX]
    return " ".join(item["text"] for item in under[1:])


def _version(items: list[Item], marks: _Marks) -> str | None:
    """The number under "Revision", set in the middle of its column."""
    start, end, top = marks.revision["x"], marks.product["x"], marks.revision["y"]
    return next((item["text"] for item in items if start < item["x"] < end and 0 < top - item["y"] < _BOX), None)


def _column(items: list[Item], top: Item) -> list[Item]:
    """What starts where ``top`` does, from it down."""
    column = [item for item in items if abs(item["x"] - top["x"]) < _SLACK and item["y"] <= top["y"]]
    return sorted(column, key=lambda item: -item["y"])


def _rows(items: list[Item], marks: _Marks) -> list[list[str]]:
    """The table's rows, label first. A label wraps onto the line under it, which has no other cell."""
    labels = [item for item in _column(items, marks.density) if item["y"] > marks.below["y"]]
    rows: list[list[str]] = []
    for label, under in itertools.zip_longest(labels, labels[1:]):
        beside = _beside(items, label)
        if not beside:
            continue
        wraps = under is not None and label["y"] - under["y"] < _LINE and not _beside(items, under)
        name = f"{label['text']} {under['text']}" if wraps else label["text"]
        rows.append([normalize(cell) for cell in (name, *(item["text"] for item in beside))])
    return rows


def _beside(items: list[Item], label: Item) -> list[Item]:
    """The other cells of a label's row, left to right."""
    row = [item for item in items if abs(item["y"] - label["y"]) < _SLACK and item["x"] > label["x"] + _SLACK]
    return sorted(row, key=lambda item: item["x"])
