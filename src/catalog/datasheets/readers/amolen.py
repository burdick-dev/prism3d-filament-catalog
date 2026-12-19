"""Reads Amolen's store pages: the "Specifications" each filament's page lists under its tabs, Amolen
having no data sheets.

The page's text (catalog.datasheets.page) is the product's name, such as "PETG Basic 1.75mm,
1KG/2.2LB", then each tab's title and its "title: value" lines: "Recommended Printing Settings",
"Physical Properties", "Mechanical Properties (XY Axis Values)", "Other Information", which may give
a TPU's Shore hardness, and "Testing Conditions Note", a sentence saying the pieces were printed:
"All mechanical properties were measured using specimens printed in the XY direction at 100%
infill, …". The mechanical results take the direction their tab names, and quote it beside their
line: "Mechanical Properties (XY Axis Values) | Tensile Strength: 48 ± 3 MPa". The page has no version.
"""

import re

from catalog.datasheets.record import Reading, Specimen, num, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

#: The tabs whose lines may be results.
_results = re.compile(r"^(Physical Properties|Mechanical Properties\b.*|Other Information)$")
#: A results tab that names the direction its pieces were printed in.
_in_xy = re.compile(r"\bXY\b")
#: The note that says how the pieces were made.
_printed = re.compile(r"\bspecimens printed\b", re.IGNORECASE)
#: The settings, by their title.
_settings = {
    "nozzle": re.compile(r"^Nozzle Temperature\b"),
    "bed": re.compile(r"^Bed Temperature\b"),
    "fan": re.compile(r"^Cooling Fan\b"),
    "print_speed": re.compile(r"^Printing Speed\b"),
}
#: "65 ± 5 °C for 6–8 hours": the temperature, and the fewest hours.
_drying = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:±\s*\d+(?:\.\d+)?\s*)?°C\s*for\s*(\d+(?:\.\d+)?)\s*(?:[–-]\s*\d+\s*)?h")


def read_amolen(text: str) -> Reading | None:
    """A store page's text, or ``None`` when it lists no results tab."""
    lines = normalize(text).split("\n")
    if not any(_results.match(line) for line in lines[1:]):
        return None
    read = reading(lines[0], None)
    read["specimen"] = _specimen_of(lines)
    seen: set[str] = set()
    tab = ""
    for line in lines[1:]:
        if ": " in line:
            _read_line(read, tab, line, seen)
        else:
            tab = line
    keep_printed(read)
    return read


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The note that says the pieces were printed, or ``None``."""
    printed = next((line for line in lines if _printed.search(line)), None)
    return None if printed is None else {"process": "printed", "source_quote": printed}


def _read_line(read: Reading, tab: str, line: str, seen: set[str]) -> None:
    """One "title: value" line, by the tab it is under: a result, a setting, or neither."""
    if _results.match(tab):
        _take(read, tab, line, seen)
    elif tab == "Recommended Printing Settings":
        _setting(read, *line.split(": ", 1))


def _take(read: Reading, tab: str, line: str, seen: set[str]) -> None:
    """One results line into ``read``. A tab that names its direction gives it to each of its
    results, which quote the tab beside their line, as the quote must say it (catalog.datasheets.checks)."""
    if not _in_xy.search(tab):
        take_row(read, line, seen)
        return
    before = len(read["measurements"])
    take_row(read, line, seen, direction="XY")
    for result in read["measurements"][before:]:
        result["source_quote"] = f"{tab} | {result['source_quote']}"


def _setting(read: Reading, title: str, value: str) -> None:
    """One printing setting into ``read``."""
    for key, label in _settings.items():
        if label.search(title) and read[key] is None:  # type: ignore[literal-required]
            read[key] = range_of(value)  # type: ignore[literal-required]
    drying = _drying.match(value)
    if title.startswith("Drying") and drying and read["drying"] is None:
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}
