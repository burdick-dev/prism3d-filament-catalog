"""Only results measured on printed test pieces are kept.

A result that depends on how its test piece was made is kept when the sheet says its pieces were
printed, or when the result names the direction it was printed in, X-Y or Z: only a printed piece
has one. A direction proves nothing on a sheet that says its pieces were made otherwise, such as
eSUN's older sheets, whose results are "obtained based on the injection molding spline test", or
whose statement of how they were printed its reader doubts, such as Overture's ABS sheet, printed at
PLA's temperature. Any other such result is left out and listed.
"""

import re

from catalog.datasheets.record import DatasheetRecord, HeldBack, Measurement, Reading, held
from catalog.datasheets.vocabulary import needs_printed_specimen

_moulded = re.compile(r"(?<!non-)injection[\s-]*mou?ld", re.IGNORECASE)


def says_moulded(text: str) -> bool:
    """Whether a sheet's text says its test pieces were injection moulded."""
    return bool(_moulded.search(text))


def printed(result: Measurement, specimen_printed: bool, doubted: bool = False) -> bool:
    """Whether a result is from printed pieces: the sheet says so, or the result names its print
    direction on a sheet whose pieces are not ``doubted``."""
    return specimen_printed or (result["direction"] is not None and not doubted)


#: Why a result that depends on its test piece is held back from a sheet that does not say how its
#: pieces were made, when its row names no direction either: Vicat and heat deflection, most often.
NOT_SAID = "it depends on its test piece, and neither the sheet nor its row says the piece was printed"
#: Why from a sheet that says its pieces were injection moulded.
MOULDED = "it depends on its test piece, and the sheet says the pieces were injection moulded"


def keep_printed(
    reading: Reading | DatasheetRecord, moulded: bool = False, *, doubt: str | None = None, failed: str | None = None
) -> None:
    """Moves every result that needs printed test pieces, and is not from them, to ``excluded``, and
    holds it back with why.

    ``moulded`` is whether the sheet says its pieces were made otherwise, and ``doubt`` why its
    reader does not trust how it says they were printed: a direction then proves nothing. ``failed``
    is why the checks held back the sheet's statement that they were printed.
    """
    specimen = reading["specimen"]
    specimen_printed = specimen is not None and specimen["process"] == "printed"
    kept: list[Measurement] = []
    for result in reading["measurements"]:
        if not needs_printed_specimen(result["property"]) or printed(
            result, specimen_printed, moulded or doubt is not None
        ):
            kept.append(result)
            continue
        if result["source_quote"] not in reading["excluded"]:
            reading["excluded"].append(result["source_quote"])
        reading.setdefault("held_back", []).append(_why(result, moulded, doubt, failed))
    reading["measurements"] = kept


def _why(result: Measurement, moulded: bool, doubt: str | None, failed: str | None) -> HeldBack:
    """A result :func:`keep_printed` holds back, with why."""
    if failed is not None:
        return held(result, failed, "failed_check")
    if doubt is not None:
        return held(result, doubt, "doubted")
    return held(result, MOULDED if moulded else NOT_SAID, "excluded_by_rule")
