"""Only results measured on printed test pieces are kept.

A result that depends on how its test piece was made, from a sheet that does not say the pieces were
printed, is left out and listed.
"""

from catalog.datasheets.record import DatasheetRecord, Measurement, Reading
from catalog.datasheets.vocabulary import needs_printed_specimen


def keep_printed(reading: Reading | DatasheetRecord) -> None:
    """Moves every result that needs printed test pieces to ``excluded``, unless the sheet says so."""
    specimen = reading["specimen"]
    if specimen is not None and specimen["process"] == "printed":
        return
    kept: list[Measurement] = []
    for result in reading["measurements"]:
        if not needs_printed_specimen(result["property"]):
            kept.append(result)
        elif result["source_quote"] not in reading["excluded"]:
            reading["excluded"].append(result["source_quote"])
    reading["measurements"] = kept
