"""Reads Bambu Lab's newer sheets, titled "TDS of Bambu …" (PETG Matte, PLA Pure).

Their settings read as lines, like the older template's, but their results tables read column by
column and share their lines with charts, so they are rebuilt from where their text sits
(catalog.datasheets.layout). A note beside the mechanical table says how the test pieces were printed.
"""

import re

from catalog.datasheets.layout import Item, table_rows
from catalog.datasheets.readers.bambu import setting, setting_labels
from catalog.datasheets.record import Reading, Specimen, reading
from catalog.datasheets.results import NOT_EXACT, keep, pass_over
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, rows_of

#: A results table's header: label, test method, value.
_header = [re.compile(r"^Subjects$"), re.compile(r"^Testing Methods$"), re.compile(r"^Data$")]


def read_bambu_tds(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not this template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    title = re.fullmatch(r"TDS of Bambu (.+)", lines[0]) if lines else None
    if title is None:
        return None
    version = re.fullmatch(r"V\d+(\.\d+)?", lines[1]) if len(lines) > 1 else None
    read = reading(title[1], None if version is None else version[0], _specimen_of(lines))
    if "Recommended Printing Settings" in lines and "Physical Properties" in lines:
        start, end = lines.index("Recommended Printing Settings"), lines.index("Physical Properties")
        if end > start:
            for row in rows_of(lines[start + 1 : end], setting_labels):
                setting(read, row)
    seen: set[str] = set()
    for cells in table_rows(items, _header):
        # Each piece of text is its own cell in the quote, so every one can be found in the sheet.
        plain = [normalize(cell) for cell in cells]
        quote = " | ".join(plain)
        taken = read_row(" ".join(plain))
        if taken == "skip":
            continue
        if taken is None:
            pass_over(read, quote, NOT_EXACT)
            continue
        for result in taken:
            keep(read, {**result, "source_quote": quote}, seen)
    keep_printed(read)
    return read


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The note on how the test pieces were made, when it says they were printed: from "Note The
    consumables used" to its line giving the infill."""
    at = next((index for index, line in enumerate(lines) if line.startswith("Note The consumables used")), -1)
    if at < 0:
        return None
    end = next((index for index, line in enumerate(lines) if index >= at and re.search(r"rate at \d+%", line)), -1)
    note = lines[at : at + 1 if end < 0 else end + 1]
    if not any(re.search(r"printing speed|nozzle temperature set", line, re.IGNORECASE) for line in note):
        return None
    return {"process": "printed", "source_quote": "; ".join(note)}
