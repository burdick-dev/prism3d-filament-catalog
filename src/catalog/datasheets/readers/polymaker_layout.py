"""Reads Polymaker's newer one-page data sheets: ASA's and PLA Pro's V6.0, LW-PLA's V7.0, HT-PLA Pro's
V1.0 and PETG's V3.0.

"TECHNICAL DATA SHEET", the version, the product, then sections under titles in spaced capitals,
such as "P H Y S I C A L P R O P E R T I E S", each a table headed "PROPERTY", "TESTING METHOD" and
"TYPICAL VALUE", beside charts. "HOW TO MAKE SPECIMENS" lists how the test pieces were printed, as the
V5.x sheets do (catalog.datasheets.readers.polymaker). The text layer reads these tables column by
column, so they are rebuilt from where their text sits (catalog.datasheets.layout), and a row's quote
lists its cells apart by " | ".

A test method may sit between the X-Y row and the Z row it serves, as one cell spanning both: it is
quoted in each. Each mechanical row names its direction, "(X-Y)" or "(Z)". HT-PLA Pro gives its Vicat
and heat deflection "(as printed)" and "(annealed)": the annealed results are excluded. The ASA and
PETG sheets draw a result's ± as two marks, "+" over "_", apart from its numbers ("2379 157 MPa"):
those rows cannot be read exactly, and are left out.

Polymaker's multi-page sheets (HT-PLA's and HT-PLA-GF's V1.1, PA12-CF's V5.1.1) draw their product's
name and every heading as pictures, so their text cannot say which product a sheet is for, which
table holds the annealed results, or that the pieces were printed: they are not read.
"""

import itertools
import re

from catalog.datasheets.layout import Item
from catalog.datasheets.readers.polymaker import setting_range
from catalog.datasheets.record import Measurement, Reading, Specimen, num, reading
from catalog.datasheets.results import NOT_EXACT, keep, leave_out, pass_over, take_row
from catalog.datasheets.rows import read_row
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
#: The settings read, by their label.
_settings = {
    "nozzle temperature": "nozzle",
    "build plate temperature": "bed",
    "printing speed": "print_speed",
}


def read_polymaker_layout(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not this template."""
    if not _is_layout(text, items):
        return None
    page = sorted(items, key=lambda item: (-item["y"], item["x"]))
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


def _read_tables(read: Reading, tables: list[list[list[str]]], seen: set[str]) -> None:
    for row in (row for table in tables for row in table):
        _take_row(read, row, seen)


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


def _take_row(read: Reading, row: list[str], seen: set[str]) -> None:
    """Keeps a row's results, or leaves them out or lists them."""
    quote = " | ".join(row)
    taken = read_row(" ".join(row))
    if taken == "skip" or _set_aside(read, row, quote):
        return
    if taken is None:
        pass_over(read, quote, NOT_EXACT)
    else:
        _keep_all(read, taken, quote, seen)


def _keep_all(read: Reading, taken: list[Measurement], quote: str, seen: set[str]) -> None:
    for result in taken:
        keep(read, {**result, "source_quote": quote}, seen)


def _set_aside(read: Reading, row: list[str], quote: str) -> bool:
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
    if re.search(r"\(annealed\)", quote):
        # The catalog keeps a result as printed; one from annealed pieces has no place in it.
        leave_out(read, quote, "from annealed pieces: the catalog keeps results as printed")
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
    return " ".join(normalize(item["text"]) for item in sorted(line, key=lambda item: item["x"]))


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
    listed = _section(page, "HOWTOMAKESPECIMENS")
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


def _tables(page: list[Item]) -> list[list[list[str]]]:
    """Every results table's rows, each its cells: label, test method, value, and any note beside it."""
    tables: list[list[list[str]]] = []
    for first in (item for item in page if _letters(item["text"]) == _header[0]):
        line = [item for item in page if abs(item["y"] - first["y"]) < _line_slack]
        columns = [next((item for item in line if _letters(item["text"]) == name), None) for name in _header]
        if any(column is None for column in columns):
            # The chemical resistance table, with no test method, gives no result.
            continue
        tables.append(_rows_under(page, first, sorted(column["x"] for column in columns if column is not None)))
    return tables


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
    header's text, or the header again."""
    return next(
        (
            item
            for item in below
            if _column_of(starts, item) == 0 and (item["h"] >= header["h"] * 1.3 or item["text"] == header["text"])
        ),
        None,
    )


def _body_under(page: list[Item], header: Item, starts: list[float]) -> list[Item]:
    """The table's text below its header, down to the next section's title or a repeat of the header."""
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
