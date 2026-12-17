"""Reads Proteor Print's "Technical Data Sheet" (two templates, the second Mitsubishi Chemical's).

- PET-G's: a "Material Properties" table of rows, "Specific Gravity ISO 1183 1.27 g/cc".
- CPX-PP's and EVA+'s: a table the PDF wrote a column at a time, its headings "Physical",
  "Mechanical" and "Hardness", then every label and every value (catalog.datasheets.text.columns_of).

No sheet says how its test pieces were made, so only the plastic's own properties are kept.
"""

import re

from catalog.datasheets.record import Reading, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import columns_of, normalize, spread_of

_rows_title = re.compile(r"^\| (.+)$", re.MULTILINE)
_rows = re.compile(r"^Description Test Method Typical value\n(.+?)\n\| ", re.MULTILINE | re.DOTALL)
_printing = re.compile(r"^Printing Temp\. Internal method (.+)$", re.MULTILINE)
_columns_title = re.compile(r"^Technical Data Sheet\n(.+)\n")
_columns = re.compile(
    r"^Physical\nMechanical\n(?:Hardness\n)?(?:Typical Value\n)+((?:.+\n)+?)Filament Specs\.", re.MULTILINE
)
_value = re.compile(r"^\d")


def read_proteor(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither template."""
    text = normalize(text)
    if (columns := _columns.search(text)) and (title := _columns_title.search(text)):
        read = reading(title[1], None)
        rows = columns_of(columns[1].splitlines(), _value)
    elif (table := _rows.search(text)) and (named := _rows_title.search(text)):
        read = reading(named[1], None)
        rows = [row for row in table[1].splitlines() if not _printing.fullmatch(row)]
        printing = _printing.search(text)
        read["nozzle"] = None if printing is None else spread_of(printing[1])
    else:
        return None
    seen: set[str] = set()
    for row in rows:
        take_row(read, row, seen)
    keep_printed(read)
    return read
