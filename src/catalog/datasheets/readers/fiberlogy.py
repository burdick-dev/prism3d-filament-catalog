"""Reads Fiberlogy's technical data sheets.

The first page gives the print settings and the general results, which do not say how their test
pieces were made. Newer sheets add a page headed "3D printed", with results from printed pieces and
the "Sample Printing Specifications" they were printed with. Only that page's results that depend
on a test piece are labelled printed; the first page's are labelled as not said, and its properties
of the plastic itself, such as density, are kept.

Some sheets are images with no text layer, in the same template: their text is OCR's
(catalog.datasheets.ocr), which keeps each row on one line as the text layer does.
"""

import re

from catalog.datasheets.record import Measurement, Range, Reading, Specimen, reading
from catalog.datasheets.results import NOT_EXACT, keep, pass_over, take_as_made, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

#: Lines that are part of no row: table headings, the page header and the printed page's title.
_furniture = re.compile(
    r"^((Test|Method|Test Method|Unit Typical Value|Method Unit Typical Value)$|T\s?ECHNICAL DATA SHEET|FIBERLOGY\b"
    r"|3D printed$|Fiberlab S\.A\.)"
)
#: Lines that end a table.
_table_end = re.compile(r"^(The information set forth|Sample Printing Specifications|Last update)")
#: A table's heading, "Physical Properties Test", which the PDF may break before "Test".
_table_start = re.compile(r"Properties(\s+Test|$)")


def read_fiberlogy(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not Fiberlogy's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    trade = _trade_of(lines)
    if trade is None:
        return None
    general, printed = _split_printed(lines)
    specimen = _specimen_of(printed)
    read = reading(re.sub(r"^TRADE NAME:\s*", "", trade, flags=re.IGNORECASE), _updated_of(lines), specimen)
    read["nozzle"] = _setting(general, r"^Print Temperature:")
    read["bed"] = _setting(general, r"^Bed Temperature:")
    seen: set[str] = set()
    for row in _rows_of(general):
        _take_general(read, row, seen)
    _read_printed(read, specimen, printed, seen)
    return read


def _read_printed(read: Reading, specimen: Specimen | None, printed: list[str], seen: set[str]) -> None:
    """The "3D printed" page's rows, kept only when the sheet says how its pieces were printed."""
    if specimen is not None:
        for row in _rows_of(printed):
            take_row(read, row, seen)


def _trade_of(lines: list[str]) -> str | None:
    """The sheet's "TRADE NAME: Fiberlogy …" line, when the sheet has a results table."""
    trade = next((line for line in lines if re.match(r"TRADE NAME:\s*Fiberlogy\b", line, re.IGNORECASE)), None)
    return trade if any(_table_start.search(line) for line in lines) else None


def _updated_of(lines: list[str]) -> str | None:
    updated = next((line for line in lines if line.startswith("Last update:")), None)
    return None if updated is None else re.sub(r"^Last update:\s*", "", updated)


def _split_printed(lines: list[str]) -> tuple[list[str], list[str]]:
    """The first page's lines, and those from the "3D printed" page on, if the sheet has one."""
    if "3D printed" not in lines:
        return lines, []
    at = lines.index("3D printed")
    return lines[:at], lines[at:]


def _take_general(read: Reading, row: str, seen: set[str]) -> None:
    """A row of the first page, which does not say how its pieces were made."""
    taken = read_row(row)
    if taken == "skip":
        return
    if _depends_on_piece(row):
        # The first page does not say how its pieces were made.
        take_as_made(read, row, None)
    elif taken is None:
        pass_over(read, row, NOT_EXACT)
    else:
        _keep_all(read, taken, seen)


def _depends_on_piece(row: str) -> bool:
    """Whether the row's result depends on its test piece, so it is not kept from this page, read or not."""
    named = term_of(row)
    return needs_printed_specimen("" if named is None or named.term.property is None else named.term.property)


def _keep_all(read: Reading, taken: list[Measurement], seen: set[str]) -> None:
    for result in taken:
        keep(read, result, seen)


def _setting(lines: list[str], label: str) -> Range | None:
    """A setting such as "Print Temperature: 230 °C - 26 0 °C", read without its units.

    The PDF sometimes splits a number's digits with a space; a setting's numbers are always apart
    by a unit or a dash, so digits apart by only a space are one number.
    """
    line = next((candidate for candidate in lines if re.search(label, candidate)), None)
    if line is None:
        return None
    return range_of(re.sub(r"(\d) (?=\d)", r"\1", re.sub(label, "", line, count=1).replace("°C", "")))


def _specimen_of(printed: list[str]) -> Specimen | None:
    """The printed page's "Sample Printing Specifications", which say its pieces were printed."""
    if "Sample Printing Specifications" not in printed:
        return None
    at = printed.index("Sample Printing Specifications")
    until = next((index for index, line in enumerate(printed) if index > at and line.startswith("Last update")), -1)
    table = [line for line in printed[at : at + 8 if until < 0 else until] if line != ""]
    return {"process": "printed", "source_quote": "; ".join(["3D printed", *table])}


def _rows_of(lines: list[str]) -> list[str]:
    """The rows of every results table in ``lines``.

    A line naming a result starts a row, and any other line continues it, as the PDF wraps a cell
    such as "ISO 306 / A 120 °C 110".
    """
    rows: list[list[str]] = []
    in_table = False
    for line in lines:
        if _table_start.search(line):
            in_table = True
        elif _table_end.search(line):
            in_table = False
        elif in_table and line != "" and not _furniture.search(line):
            if term_of(line) is not None or not rows:
                rows.append([line])
            else:
                rows[-1].append(line)
    return [" ".join(row) for row in rows]
