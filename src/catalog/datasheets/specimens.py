"""Only results measured on printed test pieces are kept.

A result that depends on how its test piece was made is kept when the sheet says its pieces were
printed, or when the result names the direction it was printed in, X-Y or Z: only a printed piece
has one. A direction proves nothing on a sheet that says its pieces were made otherwise, such as
eSUN's older sheets, whose results are "obtained based on the injection molding spline test", or
whose statement of how they were printed its reader doubts, such as Overture's ABS sheet, printed at
PLA's temperature. Any other such result is left out and listed.
"""

import re

from catalog.datasheets.record import DatasheetRecord, Measurement, Reading
from catalog.datasheets.vocabulary import needs_printed_specimen

_moulded = re.compile(r"injection[\s-]*mou?ld", re.IGNORECASE)


def says_moulded(text: str) -> bool:
    """Whether a sheet's text says its test pieces were injection moulded."""
    return bool(_moulded.search(text))


def printed(result: Measurement, specimen_printed: bool, doubted: bool = False) -> bool:
    """Whether a result is from printed pieces: the sheet says so, or the result names its print
    direction on a sheet whose pieces are not ``doubted``."""
    return specimen_printed or (result["direction"] is not None and not doubted)


def keep_printed(reading: Reading | DatasheetRecord, doubted: bool = False) -> None:
    """Moves every result that needs printed test pieces, and is not from them, to ``excluded``.

    ``doubted`` is whether the sheet says its pieces were made otherwise, or says how they were
    printed in a way its reader does not trust: a direction then proves nothing.
    """
    specimen = reading["specimen"]
    specimen_printed = specimen is not None and specimen["process"] == "printed"
    kept: list[Measurement] = []
    for result in reading["measurements"]:
        if not needs_printed_specimen(result["property"]) or printed(result, specimen_printed, doubted):
            kept.append(result)
        elif result["source_quote"] not in reading["excluded"]:
            reading["excluded"].append(result["source_quote"])
    reading["measurements"] = kept
