"""Reads FormFutura's technical data sheets, of three templates.

- Its own since 2022: "Technical Data Sheet", the product's name and a date, then a table of label,
  value and test method on one line each, under "Material properties". Many give the print settings
  in a box above it, or the drying in a sentence below it.
- Its own of 2016 and 2017: "Product name: ApolloX™", and one table whose text layer is out of order,
  so its rows are rebuilt from where their text sits (catalog.datasheets.layout) and quoted with
  their cells apart by " | ". Its melting and softening temperatures are approximate, "± 230 ± 10° C",
  and are not read.
- LEHVOSS's, for the LUVOCOM filaments FormFutura sells: the unit before the value, and the print
  settings in a sentence. The "Predrying" beside them is for granulate, not filament.

No sheet says its test pieces were printed, and LUVOCOM's are molded, so only the properties of the
plastic itself are kept. Several of the sheets the Open Filament Database links are pictures without
text, read by OCR (catalog.datasheets.ocr): the logo's words share the title's lines, and the print
settings have no colon, "Nozzle temperature 185-215°C".
"""

import itertools
import re

from catalog.datasheets.layout import Item, table_rows
from catalog.datasheets.record import Drying, Range, Reading, num, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

_heading = re.compile(r"(?:Technical Data|Product Specification) Sheet", re.IGNORECASE)
_luvocom = re.compile(r"LUVOCOM®? 3F [A-Z][A-Z0-9® ]+")
_product = re.compile(r"Product name: (.+)")
#: An OCR'd sheet's title, with the logo's words read beside it: "Galaxy PLA 3D PRINTING MATERIALS"
#: under "TECHNICAL DATA SHEET AP Orns".
_ocr_heading = re.compile(r"TECHNICAL DATA SHEET\b.*")
_ocr_title = re.compile(r"(.+) 3D PRINTING MATERIALS")
#: "Date of update: 15-01-2025", or an older sheet's "Version: 1.0".
_version = re.compile(r"(?:Date of update|Version): (\S+)")

#: The line above a table of results, and the headings that may follow the table.
_table_start = re.compile(r"(?:Material|Physical) properties\b", re.IGNORECASE)
_table_end = re.compile(
    r"Electrical properties|Main features|Application Examples|Storage and handling|Product export|Buildplate adhesion"
    r"|Abrasiveness|Drying rec|Pre-drying|Food contact|Enclosure rec|What does",
    re.IGNORECASE,
)
#: The header of the 2016 table.
_header = [re.compile(rf"^{name}$") for name in ("Properties", "Typical value", "Test Method", "Test condition")]

#: The settings, from the sheet's lines run together: a box's "Heat bed: ± 90 - 100°C", or LUVOCOM's
#: "print bed temperature: > 50 °C".
_settings = {
    "nozzle": re.compile(r"\bNozzle temp(?:erature)?:? ([^°a-z]+)°C", re.IGNORECASE),
    "bed": re.compile(r"\b(?:Heat bed|(?:Print )?bed temperature):? ([^°a-z]+)°C", re.IGNORECASE),
    "fan": re.compile(r"\bFan speed:? ([^%a-z]+)%", re.IGNORECASE),
    "print_speed": re.compile(r"\bPrint(?:ing)? speed:? ([^a-z]+) mm/s", re.IGNORECASE),
}
_min_nozzle = re.compile(r"\bNozzle(?: size)?: ≥ ?(\d+(?:\.\d+)?) ?mm")
#: "Drying: ≥12 hours at 70°C", "Drying: 75°C / 24 hours", or "dry the filament at 75°C for
#: approximately 24 hours". A range of either, as in "4-6 hours @ 70-85°C", is not one.
_dry = [
    re.compile(r"\bDrying: ≥ ?(?P<hours>\d+) hours at (?P<temperature>\d+)°C"),
    re.compile(r"\bDrying: (?P<temperature>\d+)°C / (?P<hours>\d+) hours"),
    re.compile(r"\bdry the filament at (?P<temperature>\d+)°C for approximately (?P<hours>\d+) hours"),
]


def read_formfutura(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is none of these templates."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    product = next((found[1] for line in lines if (found := _product.fullmatch(line))), None)
    if product is not None:
        return _read_early(product, lines, items)
    title = _title(lines)
    start = next((at for at, line in enumerate(lines) if _table_start.match(line)), None)
    if title is None or start is None:
        return None
    read = reading(title, _version_of(lines))
    _take_results(read, _until_end(lines[start + 1 :]))
    _take_settings(read, " ".join(lines))
    return read


def _title(lines: list[str]) -> str | None:
    """The product's name: the line under the sheet's heading, an OCR'd sheet's beside the logo's
    words, or LUVOCOM's own."""
    under = next((name for line, name in itertools.pairwise(lines) if _heading.fullmatch(line)), None)
    return under or _ocr_title_of(lines) or next((line for line in lines if _luvocom.fullmatch(line)), None)


def _ocr_title_of(lines: list[str]) -> str | None:
    """The name on an OCR'd sheet's line under its heading, without the logo's "3D PRINTING MATERIALS"."""
    for line, name in itertools.pairwise(lines):
        if _ocr_heading.fullmatch(line) and (found := _ocr_title.fullmatch(name)):
            return found[1]
    return None


def _version_of(lines: list[str]) -> str | None:
    return next((found[1] for line in lines if (found := _version.search(line))), None)


def _until_end(lines: list[str]) -> list[str]:
    """``lines`` down to the heading after the table."""
    end = next((at for at, line in enumerate(lines) if _table_end.match(line)), len(lines))
    return lines[:end]


def _read_early(product: str, lines: list[str], items: list[Item]) -> Reading | None:
    """A sheet of 2016 or 2017; ``None`` when its table is not where its text says."""
    table = table_rows(items, _header)
    if not table:
        return None
    # A row whose value is "-" says nothing, and neither does any other cell that is one.
    given = [cells for cells in table if len(cells) > 1 and cells[1] != "-"]
    rows = [[normalize(cell) for cell in cells if cell != "-"] for cells in given]
    read = reading(product, _version_of(lines))
    _take_results(read, [" | ".join(cells) for cells in rows])
    read["nozzle"] = next((range_of(cells[1]) for cells in rows if cells[0] == "Print temperature"), None)
    return read


def _take_results(read: Reading, rows: list[str]) -> None:
    """The rows' results into ``read``: none is said to be from a printed piece."""
    seen: set[str] = set()
    for row in rows:
        take_row(read, row, seen)
    keep_printed(read)


def _take_settings(read: Reading, text: str) -> None:
    for name, setting in _settings.items():
        read[name] = _range(setting.search(text))  # type: ignore[literal-required]
    smallest = _min_nozzle.search(text)
    read["min_nozzle"] = None if smallest is None else num(float(smallest[1]))
    read["drying"] = _drying(text)


def _range(found: re.Match[str] | None) -> Range | None:
    return None if found is None else range_of(found[1])


def _drying(text: str) -> Drying | None:
    """The drying temperature and hours, when the sheet gives one of each: "≥12 hours" is kept as 12."""
    found = next((found for dry in _dry if (found := dry.search(text))), None)
    return (
        None
        if found is None
        else {"temperature": num(float(found["temperature"])), "hours": num(float(found["hours"]))}
    )
