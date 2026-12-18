"""Reads Polymaker's newer one-page data sheets: ASA's and PLA Pro's V6.0, LW-PLA's V7.0, HT-PLA Pro's
V1.0, PETG's V3.0, PolyLite ABS's V5.6 and every sheet of its Fiberon brand.

"TECHNICAL DATA SHEET", the version, the product, then sections under titles in spaced capitals,
such as "P H Y S I C A L P R O P E R T I E S", each a table headed "PROPERTY", "TESTING METHOD" and
"TYPICAL VALUE", beside charts. "HOW TO MAKE SPECIMENS" lists how the test pieces were printed, as the
V5.x sheets do (catalog.datasheets.readers.polymaker). The text layer reads these tables column by
column, so they are rebuilt from where their text sits (catalog.datasheets.layout), and a row's quote
lists its cells apart by " | ".

A test method may sit between the X-Y row and the Z row it serves, as one cell spanning both: it is
quoted in each. Each mechanical row names its direction, "(X-Y)" or "(Z)". HT-PLA Pro gives its Vicat
and heat deflection "(as printed)" and "(annealed)": the annealed results are labelled so. The ASA and
PETG sheets draw a result's ± as two marks, "+" over "_", apart from its numbers ("2379 157 MPa"):
those rows cannot be read exactly, and are left out.

A footnote under a table, "*All specimens were annealed at 100°C for 16h.", says its pieces were
annealed, so the whole table's results are labelled annealed: most of Fiberon's mechanical tables
have one. PPS-GF20's
"*The HDT test specimens were annealed" speaks of its table's heat deflection rows alone. A footnote
speaks only of its own table: PET-GF15's thermal table gives results both "(as printed)" and
"(annealed)" over a mechanical table that was all annealed.

Polymaker's multi-page sheets (HT-PLA's and HT-PLA-GF's V1.1, PA12-CF's V5.1.1) draw their product's
name and every heading as pictures, so their text cannot say which product a sheet is for, which
table holds the annealed results, or that the pieces were printed: they are not read.
"""

import itertools
import re
from typing import NamedTuple

from catalog.datasheets.layout import Item
from catalog.datasheets.readers.polymaker import setting_range
from catalog.datasheets.record import Measurement, Reading, Specimen, num, reading
from catalog.datasheets.results import NOT_EXACT, keep, pass_over, take_as_made, take_row
from catalog.datasheets.rows import label_of, read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize

#: A results table's header, its letters spaced out: one piece of text per column.
_header = ("PROPERTY", "TESTINGMETHOD", "TYPICALVALUE")
#: A section's title, its letters spaced out: "H O W T O M A K E SP E CI M EN S".
_spaced = re.compile(r"(?:[A-Z&]{1,3} )+[A-Z&]{1,3}")
#: How far a cell may start from its column's start, in points.
_column_slack = 20
#: How far right of the value column's start a table's text may sit: beyond it is a chart.
_value_width = 140
#: Pieces of text this close in height are one line.
_line_slack = 3
#: In a table's cell, where a raised digit, a unit's power, shares the line of the text it follows.
_cell_line_slack = 6
#: How far, in its own heights, a cell may sit from its row.
_row_reach = 0.9
#: A cell this much nearer one row than another, in points, is that row's alone; else it spans both.
_span_slack = 2.5
#: The footnotes saying a table's pieces, or only its heat deflection pieces, were annealed.
_all_annealed = re.compile(r"^\*\s*All specimens were annealed\b")
_hdt_annealed = re.compile(r"^\*\s*The HDT test specimens were annealed\b")
#: The drawings of the test pieces, under the list of how they were printed.
_drawing = re.compile(r"(?:FLEXURAL|TENSILE|IMPACT) TESTING SPECIMEN")
#: A chart's axis title, set on its side, is one letter a piece, one above the other: this many
#: letters within this reach above and below, in points.
_axis_letters = 4
_axis_reach = 45
#: The settings read, by their label.
_settings = {
    "nozzle temperature": "nozzle",
    "build plate temperature": "bed",
    "printing speed": "print_speed",
}


class Table(NamedTuple):
    """A results table: its rows, each its cells, and the first line of its footnote, or nothing."""

    rows: list[list[str]]
    footnote: str


def read_polymaker_layout(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not this template."""
    if not _is_layout(text, items):
        return None
    page = sorted(_without_axis_titles(items), key=lambda item: (-item["y"], item["x"]))
    named = _header_of(page)
    tables = _tables(page)
    if named is None or not tables:
        return None
    title, version = named
    read = reading(title, version, _specimen_of(page))
    _read_settings(read, page)
    seen: set[str] = set()
    _read_tables(read, tables, seen)
    _read_absorption(read, page, seen)
    keep_printed(read)
    return read


def _read_tables(read: Reading, tables: list[Table], seen: set[str]) -> None:
    for table in tables:
        for row in table.rows:
            _take_row(read, row, seen, table.footnote)


def _is_annealed(row: list[str], footnote: str) -> bool:
    """Whether a row, or its table's footnote, says its pieces were annealed."""
    if any("(annealed)" in cell for cell in row):
        return True
    heat_deflection = (label_of(row[0])[0] or "").startswith("heat_deflection")
    return bool(_all_annealed.match(footnote) or (heat_deflection and _hdt_annealed.match(footnote)))


def _without_axis_titles(items: list[Item]) -> list[Item]:
    """``items`` without the charts' axis titles set on their side, whose letters would fall in the
    rows of a table beside the chart."""
    single = [item for item in items if len(item["text"]) == 1]

    def in_axis_title(item: Item) -> bool:
        near = [
            other for other in single if abs(other["x"] - item["x"]) < 1 and abs(other["y"] - item["y"]) <= _axis_reach
        ]
        return sum(other["text"].isalpha() for other in near) >= _axis_letters

    return [item for item in items if len(item["text"]) != 1 or not in_axis_title(item)]


def _is_layout(text: str, items: list[Item]) -> bool:
    """Whether the sheet is one page, from Polymaker."""
    return bool(items) and all(item["page"] == 1 for item in items) and "Polymaker" in text


def _header_of(page: list[Item]) -> tuple[str, str] | None:
    """The product's name and the sheet's version, when the top of the page is this template's."""
    top = [_letters(item["text"]) for item in page[:3]]
    version = _version_of(page)
    title = _title_of(page)
    if top[:2] != ["TECHNICAL", "DATASHEET"] or not re.fullmatch(r"V\d+(\.\d+)+", version) or title is None:
        return None
    return title, version


def _version_of(page: list[Item]) -> str:
    return page[2]["text"] if len(page) > 2 else ""


def _take_row(read: Reading, row: list[str], seen: set[str], footnote: str) -> None:
    """Keeps a row's results, or leaves them out or lists them."""
    quote = " | ".join(row)
    taken = read_row(" ".join(row))
    if taken == "skip" or _set_aside(read, row, quote, footnote):
        return
    if taken is None:
        pass_over(read, quote, NOT_EXACT)
    else:
        _keep_all(read, taken, quote, seen)


def _keep_all(read: Reading, taken: list[Measurement], quote: str, seen: set[str]) -> None:
    for result in taken:
        keep(read, {**result, "source_quote": quote}, seen)


def _set_aside(read: Reading, row: list[str], quote: str, footnote: str) -> bool:
    """Passes over or leaves out a row that cannot be kept as it is read, and says whether it did."""
    if any(cell in ("+", "_") for cell in row):
        # A ± drawn as "+" over "_", apart from the numbers it stands between.
        pass_over(
            read,
            quote,
            "its ± is drawn as two marks apart from its numbers, so they cannot be told apart",
            values=False,
        )
        return True
    if _is_annealed(row, footnote):
        take_as_made(read, quote, "annealed")
        return True
    return False


def _read_absorption(read: Reading, page: list[Item], seen: set[str]) -> None:
    absorption = next(
        (item for item in page if re.match(r"^\*?Equilibrium water absorption\b", item["text"], re.IGNORECASE)), None
    )
    if absorption is not None:
        take_row(read, normalize(absorption["text"]), seen)


def _letters(text: str) -> str:
    """A title's letters without the spaces the sheet sets between them."""
    return re.sub(r"\s+", "", text)


def _title_of(page: list[Item]) -> str | None:
    """The product's name: the topmost text smaller than "TECHNICAL DATA SHEET" but taller than a
    section's title, with any as large on its line, as "POLYMAKER" and "HT-PLA Pro"."""
    tallest = max(item["h"] for item in page)
    names = [item for item in page if tallest * 0.55 <= item["h"] < tallest * 0.8]
    if not names:
        return None
    line = [item for item in names if abs(item["y"] - names[0]["y"]) < _line_slack]
    return _product(" ".join(normalize(item["text"]) for item in sorted(line, key=lambda item: item["x"])))


def _product(title: str) -> str:
    """The product's name as a title gives it. Fiberon's sheets space its letters out:
    "F I B E R O N PA 6 - C F 2 0" is "FIBERON PA6-CF20"."""
    fiberon = re.fullmatch(r"FIBERON(?:™|TM)?(.+)", _letters(title))
    return f"FIBERON {fiberon[1]}" if fiberon else title


def _lines(items: list[Item], slack: float = _line_slack) -> list[list[Item]]:
    """``items``, from the top, as lines of text, each from left to right."""
    lines: list[list[Item]] = []
    for item in sorted(items, key=lambda item: -item["y"]):
        if lines and lines[-1][0]["y"] - item["y"] <= slack:
            lines[-1].append(item)
        else:
            lines.append([item])
    return [sorted(line, key=lambda item: item["x"]) for line in lines]


def _section(page: list[Item], title: str) -> list[list[str]]:
    """The lines under a section's title, down to the next title, footnote or note."""
    at = next((item for item in page if _letters(item["text"]) == title), None)
    if at is None:
        return []
    below = [item for item in page if item["y"] < at["y"] - 1]
    end = next(
        (
            item
            for item in below
            if _spaced.fullmatch(item["text"]) or item["h"] > at["h"] * 0.7 or item["text"].startswith(("*", "NOTE"))
        ),
        None,
    )
    inside = [item for item in below if end is None or item["y"] > end["y"] + 1]
    return [[normalize(item["text"]) for item in line] for line in _lines(inside)]


def _specimen_of(page: list[Item]) -> Specimen | None:
    """The list under "HOW TO MAKE SPECIMENS", when it gives the print settings of the pieces."""
    listed = list(
        itertools.takewhile(
            lambda cells: not any(_drawing.fullmatch(cell) for cell in cells), _section(page, "HOWTOMAKESPECIMENS")
        )
    )
    if not any(cells[0] == "Printing temperature" for cells in listed):
        return None
    heading = next(item["text"] for item in page if _letters(item["text"]) == "HOWTOMAKESPECIMENS")
    return {"process": "printed", "source_quote": "; ".join([heading, *(" | ".join(cells) for cells in listed)])}


def _read_settings(read: Reading, page: list[Item]) -> None:
    """The recommended printing conditions: a label and its value, two to a line. A value whose
    label the sheet draws as a picture has no label in its text, and is not read."""
    for cells in _section(page, "RECOMMENDEDPRINTINGCONDITIONS"):
        for label, value in itertools.pairwise(cells):
            key = _settings.get(label.lower())
            if key is not None:
                read[key] = setting_range(value)  # type: ignore[literal-required]
            elif label.lower() == "drying temp. and time":
                drying = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°C\s*/\s*(\d+(?:\.\d+)?)\s*H", value, re.IGNORECASE)
                if drying:
                    read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}


def _tables(page: list[Item]) -> list[Table]:
    """Every results table: its rows' cells are the label, test method, value, and any note beside it."""
    tables: list[Table] = []
    for first in (item for item in page if _letters(item["text"]) == _header[0]):
        starts = _starts_of(page, first)
        if starts is not None:
            tables.append(Table(_rows_under(page, first, starts), _footnote_under(page, first, starts)))
    return tables


def _starts_of(page: list[Item], first: Item) -> list[float] | None:
    """Where each column starts in the table whose header's first cell is ``first``; none when the
    header lacks one: the chemical resistance table, with no test method, gives no result."""
    line = {_letters(item["text"]): item["x"] for item in page if abs(item["y"] - first["y"]) < _line_slack}
    return sorted(line[name] for name in _header) if line.keys() >= set(_header) else None


def _column_of(starts: list[float], item: Item) -> int:
    """The last column whose start the item's text is at or beyond, allowing the slack, or -1."""
    return max((at for at, start in enumerate(starts) if item["x"] >= start - _column_slack), default=-1)


def _below(page: list[Item], header: Item, starts: list[float]) -> list[Item]:
    """The text under the header that sits in a column and not beyond the value column, where a chart is."""
    return [
        item
        for item in page
        if item["y"] < header["y"] - 1 and _column_of(starts, item) >= 0 and item["x"] < starts[-1] + _value_width
    ]


def _end_of(below: list[Item], header: Item, starts: list[float]) -> Item | None:
    """The first text in the first column that ends the table: a section's title, taller than the
    header's text, a footnote, or the header again."""
    return next((item for item in below if _column_of(starts, item) == 0 and _ends_table(item, header)), None)


def _ends_table(item: Item, header: Item) -> bool:
    """Whether first-column text is below a table rather than in it."""
    return item["h"] >= header["h"] * 1.3 or item["text"] == header["text"] or _is_footnote(item)


def _is_footnote(item: Item) -> bool:
    return item["text"].startswith("*")


def _footnote_under(page: list[Item], header: Item, starts: list[float]) -> str:
    """The first line of the footnote that ends the table below its header, or nothing when none does."""
    end = _end_of(_below(page, header, starts), header, starts)
    return normalize(end["text"]) if end is not None and _is_footnote(end) else ""


def _body_under(page: list[Item], header: Item, starts: list[float]) -> list[Item]:
    """The table's text below its header, down to the next section's title, a footnote or a repeat of
    the header."""
    below = _below(page, header, starts)
    end = _end_of(below, header, starts)
    return [item for item in below if end is None or item["y"] > end["y"] + 1]


def _rows_of(item: Item, labels: list[Item]) -> list[int]:
    """The rows a cell belongs to: the one it is nearest, and any other it is as near as the slack
    allows, as a cell between two rows is. None when it sits too far from every row."""
    distances = [abs(label["y"] - item["y"]) for label in labels]
    nearest = min(distances)
    if nearest > item["h"] * _row_reach:
        return []
    return [at for at, distance in enumerate(distances) if distance <= nearest + _span_slack]


def _cells_by_row(body: list[Item], labels: list[Item]) -> list[list[Item]]:
    """Each label's row: the label, then the cells at its height, or between it and a neighbour."""
    cells: list[list[Item]] = [[label] for label in labels]
    given = {id(label) for label in labels}
    for item in body:
        if id(item) not in given:
            for at in _rows_of(item, labels):
                cells[at].append(item)
    return cells


def _keeps(item: Item, label: Item, quoted: list[str]) -> bool:
    """Whether a cell's text is quoted. A raised digit is a unit's power: it completes the unit it
    follows, as "kJ/m" "2". After a cell ending otherwise it sits inside that cell, as in "g/cm\u00b3 at
    23\u00b0C", and is left out."""
    raised = re.fullmatch(r"[23]", item["text"]) and item["y"] - label["y"] >= 2
    return not raised or quoted[-1].endswith("m")


def _quote_column(quoted: list[str], items: list[Item], label: Item) -> None:
    """Adds one column's cells to a row's text, line by line."""
    for line in _lines(items, _cell_line_slack):
        for item in line:
            if _keeps(item, label, quoted):
                quoted.append(normalize(item["text"]))


def _quoted_row(row: list[Item], starts: list[float]) -> list[str]:
    """A row's cells as text: its label, then each other column's lines in turn."""
    label, rest = row[0], row[1:]
    quoted = [normalize(label["text"])]
    for column in range(1, len(starts)):
        _quote_column(quoted, [item for item in rest if _column_of(starts, item) == column], label)
    return quoted


def _rows_under(page: list[Item], header: Item, starts: list[float]) -> list[list[str]]:
    """The rows below one header, down to the next section's title.

    A row is a label in the first column. Another cell belongs to the row at its height, or, when it
    sits between two rows, to both: a cell spanning them, as one test method serving an X-Y row and
    the Z row under it.
    """
    body = _body_under(page, header, starts)
    labels = [item for item in body if _column_of(starts, item) == 0 and abs(item["x"] - starts[0]) <= _column_slack]
    if not labels:
        return []
    return [_quoted_row(row, starts) for row in _cells_by_row(body, labels)]
