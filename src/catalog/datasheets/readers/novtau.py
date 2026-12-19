"""Reads NOVTAU's "TECHNICAL DATA SHEET" (one template, Rev. 1.0, one page a filament).

"Doc ID: TDS-PC-V1 · Rev. 1.0 · novtau.com/filaments/pc", then "NOVTAU PC 3D Printer Filament", then
"02 Recommended Print & Drying Settings": "Nozzle Temperature 250–270 °C", "Bed Temperature 90–105
°C", "Print Speed Up to 200 mm/s" and "Drying Guidance 75 °C for 6 h", read as its lowest
temperature and fewest hours when it gives a range. Most sheets publish no results: their "03"
table says "Batch COA / test data on request".

PETG Basic's sheet gives printed pieces' results, each row both directions as a range and its
average, "X-Y 40.5–41.5 MPa (avg 41.0 MPa) · Z 22.7–23.5 MPa (avg 23.1 MPa)", and the base resin's
values in a sentence: they are listed under ``unparsed``, not read.
"""

import re

from catalog.datasheets.record import Reading, num, reading
from catalog.datasheets.results import pass_over
from catalog.datasheets.text import normalize, range_of

_title = re.compile(r"^NOVTAU (.+?) 3D Printer Filament\b", re.MULTILINE)
_version = re.compile(r"^Doc ID: \S+ · (Rev\. [\d.]+) ·", re.MULTILINE)
_settings = {
    "nozzle": re.compile(r"^Nozzle Temperature (.+)$", re.MULTILINE),
    "bed": re.compile(r"^Bed Temperature (.+)$", re.MULTILINE),
    "print_speed": re.compile(r"^Print Speed (.+)$", re.MULTILINE),
}
#: "75 °C for 6 h" or "60-65 °C for 4-6 h", on its line or the next: the lowest temperature, fewest hours.
_drying = re.compile(
    r"^Drying Guidance\s+(\d+(?:\.\d+)?)(?:\s*-\s*\d+)?\s*°C for (\d+(?:\.\d+)?)(?:\s*-\s*\d+)?\s*h\b", re.MULTILINE
)
#: The results table's rows: a printed piece's property, its standard, then its values.
_result_row = re.compile(r"^.+ GB/T [\d.]+ .+$", re.MULTILINE)
NOT_READ = "both directions, each a range and its average, in one row: not read"


def read_novtau(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not NOVTAU's template."""
    text = normalize(text)
    title, version = _title.search(text), _version.search(text)
    if title is None or version is None:
        return None
    read = reading(title[1], version[1])
    _settings_of(read, text)
    for row in _result_row.findall(text):
        pass_over(read, row, NOT_READ)
    return read


def _settings_of(read: Reading, text: str) -> None:
    """The recommended print and drying settings into ``read``."""
    for key, label in _settings.items():
        if found := label.search(text):
            read[key] = range_of(found[1])  # type: ignore[literal-required]
    if drying := _drying.search(text):
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}
