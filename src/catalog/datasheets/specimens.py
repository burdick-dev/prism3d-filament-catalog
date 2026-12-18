"""How each result's test pieces were made, as its sheet says.

A result that depends on how its test piece was made is labelled printed when the sheet says its
pieces were printed, or when the result names the direction it was printed in, X-Y or Z: only a
printed piece has one. A direction proves nothing on a sheet that says its pieces were made
otherwise, such as eSUN's older sheets, whose results are "obtained based on the injection molding
spline test": those are labelled moulded. Any other is labelled as not said. A result whose sheet's
statement of how its pieces were printed its reader doubts, such as Overture's ABS sheet, printed at
PLA's temperature, is held back.
"""

import re

from catalog.datasheets.record import DatasheetRecord, Measurement, Reading, held
from catalog.datasheets.vocabulary import needs_printed_specimen

#: In English, German ("an spritzgegossenen Prüfkörpern") or French ("injection plastique").
_moulded = re.compile(r"(?<!non-)injection[\s-]*(mou?ld|plastique)|spritzgegossen", re.IGNORECASE)


def says_moulded(text: str) -> bool:
    """Whether a sheet's text says its test pieces were injection moulded."""
    return bool(_moulded.search(text))


def says_injected(text: str) -> bool:
    """Whether a sheet's text speaks of injection moulded pieces at all: as Nobufil's column of
    results headed "Injection", beside its column of printed ones."""
    return says_moulded(text) or bool(re.search(r"\bInjection\b", text))


def printed(result: Measurement, specimen_printed: bool, doubted: bool = False) -> bool:
    """Whether a result is from printed pieces: the sheet says so, or the result names its print
    direction on a sheet whose pieces are not ``doubted``."""
    return specimen_printed or (result["direction"] is not None and not doubted)


#: Why a result that depends on its test piece is held back from a row whose numbers its reader
#: would misread, from a sheet that does not say how its pieces were made.
NOT_SAID = (
    "it depends on its test piece, neither the sheet nor its row says the piece was printed,"
    " and its numbers cannot be told apart"
)


def keep_printed(
    reading: Reading | DatasheetRecord, moulded: bool = False, *, doubt: str | None = None, failed: str | None = None
) -> None:
    """Labels how each result that depends on its test piece was made (``made``): printed, when the
    sheet or its row says so; moulded, when ``moulded``, the sheet saying its pieces were made so;
    and otherwise not said. A result its reader already labelled otherwise than printed keeps its label.

    ``doubt`` is why its reader does not trust how the sheet says they were printed, and ``failed``
    why the checks held back the sheet's statement that they were printed: a result that needed that
    statement is then moved to ``excluded`` and held back with why.
    """
    specimen = reading["specimen"]
    specimen_printed = specimen is not None and specimen["process"] == "printed"
    # A direction is no evidence on a sheet that says its pieces were moulded, or one its reader doubts.
    evidence = specimen_printed, moulded or doubt is not None
    holding = doubt is not None or failed is not None
    kept: list[Measurement] = []
    for result in reading["measurements"]:
        labelled = _labelled(result, evidence, moulded, holding)
        if labelled is None:
            _hold(reading, result, doubt, failed)
        else:
            kept.append(labelled)
    reading["measurements"] = kept


def _labelled(result: Measurement, evidence: tuple[bool, bool], moulded: bool, holding: bool) -> Measurement | None:
    """``result`` labelled with how its pieces were made; ``None`` when it needed the sheet's word that
    they were printed and its reader is ``holding`` it back. ``evidence`` is :func:`printed`'s: whether
    the sheet says its pieces were printed, and whether a direction is no evidence on it."""
    if _labelled_already(result):
        return result
    if printed(result, *evidence):
        return {**result, "made": "printed"}
    return None if holding else {**result, "made": "moulded" if moulded else None}


def _labelled_already(result: Measurement) -> bool:
    """Whether a result needs no label: it does not depend on its test piece, or its reader labelled
    it otherwise than printed."""
    return not needs_printed_specimen(result["property"]) or result.get("made", "printed") != "printed"


def _hold(reading: Reading | DatasheetRecord, result: Measurement, doubt: str | None, failed: str | None) -> None:
    """A result that needed the sheet's word that its pieces were printed, held back: ``failed`` the
    checks, or ``doubt``ed by its reader."""
    if result["source_quote"] not in reading["excluded"]:
        reading["excluded"].append(result["source_quote"])
    why = held(result, failed, "failed_check") if failed is not None else held(result, doubt or "", "doubted")
    reading.setdefault("held_back", []).append(why)
