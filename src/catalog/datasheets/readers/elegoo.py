"""Reads ELEGOO's store pages: the "Specifications" each filament's page lists, ELEGOO having no data
sheets.

The page's text (catalog.datasheets.page) is the product's name, such as "PLA" or "PAHT-CF", then
each category and its "title: value" lines: "Preparation Before Printing", "Recommended Printing
Settings", "Physical Properties" and "Mechanical Properties", among others. The page has no version.

The pages do not say how their test pieces were made, but each mechanical result names the
direction it was printed in, "(X-Y)" or "(Z)": those are from printed pieces. Vicat and heat
deflection name none, so they are kept without saying how their pieces were made.
"""

import re

from catalog.datasheets.record import Reading, num, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed, says_moulded
from catalog.datasheets.text import normalize, range_of

#: The categories whose lines are results.
_results = re.compile(r"Properties$")
#: The settings, by the title they are listed under.
_settings = {
    "nozzle": re.compile(r"^Nozzle Temperature\b"),
    "bed": re.compile(r"^Bed Temperature\b"),
    "chamber": re.compile(r"^Chamber Temperature\b"),
    "fan": re.compile(r"^Cooling Fan\b"),
    "print_speed": re.compile(r"^Printing Speed\b"),
}
#: "50 ± 5 °C for 8h".
_drying = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:±\s*\d+(?:\.\d+)?\s*)?°C\s*for\s*(\d+(?:\.\d+)?)\s*h$")
#: The smallest nozzle: "≥ 0.2 mm", or "Hardened Steel Nozzle, ≥ 0.4 mm".
_nozzle = re.compile(r"(?:^|,\s*)≥\s*(\d+(?:\.\d+)?)\s*mm$")


def read_elegoo(text: str) -> Reading | None:
    """A store page's text, or ``None`` when it lists neither printing settings nor properties."""
    lines = normalize(text).split("\n")
    categories = [line for line in lines[1:] if ": " not in line]
    if not any(line == "Recommended Printing Settings" or _results.search(line) for line in categories):
        return None
    read = reading(lines[0], None)
    seen: set[str] = set()
    category = ""
    for line in lines[1:]:
        if ": " not in line:
            category = line
            continue
        title, value = line.split(": ", 1)
        if _results.search(category):
            take_row(read, line, seen)
        else:
            _setting(read, title, value)
    keep_printed(read, moulded=says_moulded(text))
    return read


def _setting(read: Reading, title: str, value: str) -> None:
    """One printing setting into ``read``."""
    for key, label in _settings.items():
        if label.search(title) and read[key] is None:  # type: ignore[literal-required]
            read[key] = range_of(value)  # type: ignore[literal-required]
    nozzle = _nozzle.search(value)
    if title.startswith("Recommended Nozzle") and nozzle and read["min_nozzle"] is None:
        read["min_nozzle"] = num(float(nozzle[1]))
    drying = _drying.match(value)
    if title.startswith("Drying Settings") and drying and read["drying"] is None:
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}
