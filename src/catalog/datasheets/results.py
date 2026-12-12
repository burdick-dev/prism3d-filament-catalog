"""How a reader keeps the results it reads, whatever maker's sheet they come from.

A reader finds its sheet's rows; these take each row through the shared row reader
(catalog.datasheets.rows) into the reading, so every maker's results are kept the same way.
"""

from catalog.datasheets.record import Measurement, Reading
from catalog.datasheets.rows import read_row


def keep(read: Reading, result: Measurement, seen: set[str]) -> None:
    """A result into ``read``: density as the filament's, and the first of a property and direction.

    ``seen`` holds the property and direction of every result kept so far from this sheet; a repeat
    is listed under ``unparsed``.
    """
    if result["property"] == "density":
        if read["density"] is None:
            read["density"] = result["value"]
        return
    key = f"{result['property']}:{result['direction']}"
    if key in seen:
        read["unparsed"].append(f"(repeated) {result['source_quote']}")
        return
    seen.add(key)
    read["measurements"].append(result)


def take_row(read: Reading, row: str, seen: set[str], conditioning: str | None = None) -> None:
    """One row of a results table into ``read``: each result it states is kept, a row that is no
    result the catalog keeps is passed over, and one that cannot be read exactly is listed under
    ``unparsed``."""
    taken = read_row(row, conditioning=conditioning)
    if taken == "skip":
        return
    if taken is None:
        read["unparsed"].append(row)
        return
    for result in taken:
        keep(read, result, seen)
