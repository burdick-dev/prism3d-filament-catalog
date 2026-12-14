"""Tables rebuilt from where their text sits on the page.

For sheets whose text layer reads a table column by column, or runs a chart's axis numbers into its
rows. A table is found by its header row, such as "Subjects | Testing Methods | Data". Its cells are
the pieces of text that start where a header's column starts; text anywhere else on the page, such
as a chart or a note beside the table, is not part of it. A label the sheet wraps onto two lines is
one row, and each other cell belongs to the row whose label it sits beside.
"""

import io
import itertools
import math
import re
from dataclasses import dataclass, field
from typing import Any, TypedDict

import pdfplumber


class Item(TypedDict):
    """One piece of text: its page, where it starts (PDF points, y up), and its height."""

    page: int
    x: float
    y: float
    h: float
    text: str


def items_of(data: bytes) -> list[Item]:
    """Every piece of text in a PDF, page by page, in the order the page draws it.

    A piece is a run of characters on one line with no gap as wide as a column's between them, so a
    cell such as "Testing Methods" is one piece and the next column's text another. A gap wider
    than a letter's spacing is a space, whether or not the PDF draws one.
    """
    items: list[Item] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            items.extend(_runs(number, page.chars))
    return items


def _runs(page: int, chars: list[dict[str, Any]]) -> list[Item]:
    """A page's characters, in the order it draws them, as pieces of text."""
    runs: list[list[dict[str, Any]]] = []
    for char in chars:
        last = runs[-1][-1] if runs else None
        if last is not None and _gap(last, char) < float(last["size"]) * _column_gap:
            runs[-1].append(char)
        else:
            runs.append([char])
    items: list[Item] = []
    for run in runs:
        text = str(run[0]["text"])
        for before, char in itertools.pairwise(run):
            if _gap(before, char) > float(before["size"]) * _space_gap and not text.endswith(" "):
                text += " "
            text += str(char["text"])
        # The ligatures a font draws as one glyph, spelled out as the sheet's text spells them.
        text = re.sub(r"\s+", " ", text.translate(_ligatures)).strip()
        if text:
            # The baseline, in PDF points from the page's foot, and the type's size, as PDF.js gives
            # them: pdfminer's size is the glyphs' box, about a fifth short of the type's.
            first = run[0]
            items.append(
                {
                    "page": page,
                    "x": float(first["x0"]),
                    "y": float(first["matrix"][5]),
                    "h": float(first["size"]) * _em,
                    "text": text,
                }
            )
    return items


def _gap(before: dict[str, Any], char: dict[str, Any]) -> float:
    """How far ``char`` starts after ``before`` ends on the same line; infinite on another line."""
    size = max(float(before["size"]), 1.0)
    if abs(float(char["matrix"][5]) - float(before["matrix"][5])) >= size * 0.3:
        return math.inf
    gap = float(char["x0"]) - float(before["x1"])
    return math.inf if gap < -size * 0.2 else gap


#: Ligatures, as pdfplumber spells them out in a page's text.
_ligatures = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})

#: A type's size, in pdfminer's glyph boxes.
_em = 1.25
#: A gap this wide, in a character's size, is a space between words; this wide, between columns.
_space_gap = 0.12
_column_gap = 0.8

#: How far a cell may start from its column's start, in points.
_column_slack = 20


def table_rows(items: list[Item], header: list[re.Pattern[str]]) -> list[list[str]]:
    """The rows of every table whose header is ``header``, one pattern per column, left to right.

    Each row is its cells, label first, each piece of text a cell of its own, in reading order.
    """
    rows: list[list[str]] = []
    for first in (item for item in items if header[0].search(item["text"])):
        columns = [
            next(
                (
                    item
                    for item in items
                    if item["page"] == first["page"]
                    and abs(item["y"] - first["y"]) < 2
                    and pattern.search(item["text"])
                ),
                None,
            )
            for pattern in header
        ]
        found = [column for column in columns if column is not None]
        if len(found) < len(columns):
            continue
        rows.extend(_rows_under(items, first, sorted(column["x"] for column in found)))
    return rows


@dataclass
class _Row:
    middle: float
    cells: dict[int, list[str]] = field(default_factory=dict)


def _rows_under(items: list[Item], header: Item, starts: list[float]) -> list[list[str]]:
    """The rows below one header, down to the next title or header in the label column."""
    below = _below(items, header, starts)
    cells = _cut_at_next_header(_cut_at_end(below, header, starts), header)
    rows = _label_rows([item for item in cells if _column_of(item, starts) == 0])
    for item in (cell for cell in cells if _column_of(cell, starts) > 0):
        _place(rows, item, _column_of(item, starts))
    return [[text for column in sorted(row.cells) for text in row.cells[column]] for row in rows]


def _column_of(item: Item, starts: list[float]) -> int:
    """The column ``item`` starts in, or -1 when it starts in none."""
    return next((at for at, start in enumerate(starts) if abs(item["x"] - start) <= _column_slack), -1)


def _below(items: list[Item], header: Item, starts: list[float]) -> list[Item]:
    """The header's page's text below it that starts in a column, from the top, left to right."""
    return sorted(
        (
            item
            for item in items
            if item["page"] == header["page"] and item["y"] < header["y"] - 1 and _column_of(item, starts) >= 0
        ),
        key=lambda item: (-item["y"], item["x"]),
    )


def _cut_at_end(below: list[Item], header: Item, starts: list[float]) -> list[Item]:
    """``below`` down to a title or another header: taller than a row's text, in the label column."""
    end = next((item for item in below if _column_of(item, starts) == 0 and item["h"] >= header["h"] * 1.1), None)
    return [item for item in below if end is None or item["y"] > end["y"] + 1]


def _cut_at_next_header(body: list[Item], header: Item) -> list[Item]:
    """``body`` down to a repeat of the header, as a table the page breaks has at its top."""
    following = next((item for item in body if item["text"] == header["text"]), None)
    return [item for item in body if following is None or item["y"] > following["y"] + 1]


def _label_rows(labels: list[Item]) -> list[_Row]:
    """A row to each label, a label wrapped onto two lines being one."""
    blocks = _label_blocks(labels)
    return [_Row((block[0]["y"] + block[-1]["y"]) / 2, {0: [label["text"] for label in block]}) for block in blocks]


def _label_blocks(labels: list[Item]) -> list[list[Item]]:
    """The labels, a line close under the one above being the same label wrapped."""
    blocks: list[list[Item]] = []
    for label in labels:
        if blocks and blocks[-1][-1]["y"] - label["y"] <= label["h"]:
            blocks[-1].append(label)
        else:
            blocks.append([label])
    return blocks


def _place(rows: list[_Row], item: Item, column: int) -> None:
    """Adds ``item`` to the row it sits beside, unless it is too far from them all."""
    nearest = min(rows, key=lambda row: abs(row.middle - item["y"]), default=None)
    if nearest is not None and abs(nearest.middle - item["y"]) <= item["h"] * 1.5:
        nearest.cells.setdefault(column, []).append(item["text"])
