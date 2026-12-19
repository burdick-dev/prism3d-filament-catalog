"""Reads ROSA3D's data sheets, as its pages give them: a product's Astro properties, its settings and
its numbered rows (catalog.datasheets.page).

The page's text is the product's name, "FILAMENT 3D PLA Starter Black (1kg / 1.75mm)", then its
settings, "3D printing temperature [C]: 190-250", "Drying conditions [C/h]: 50/4" and the sheet's
date, "tds-datem: 14.07.2025", its version, then its rows, "Tensile modulus | 3495 | MPa | ASTM
D882": a label, often Polish and English apart by "/", a value with a decimal comma or point, a unit
and a standard. Most sheets are their resin's, and do not say how the pieces were made; one gives
pieces printed along each axis, "Tensile strength XY axis".

Rows that would be misread are passed over: an impact strength at a low temperature; a result of
pieces printed at one of two temperatures, "(220 deg C)"; a row whose label names one test and its
standard another, Izod's and Charpy's, or a tensile test's and a flexural one's; a tensile strain
that says neither at yield nor at break; a "Tensile modulus at Yield", whose value is a stress; one
of pieces printed along YX, on their edge, which the catalog has no place for; an impact strength
per metre of notch, "J/m", where the catalog keeps kJ/m²; a row out of step,
whose unit or standard cell names a property, "… notched | 6 | kJ/m2 | HDT B"; and a row its
standard lends a second number, "PN-EN ISO 179-1:2023-11, 1eA". A sheet's date before 1900,
"28.12.1800", is no version.
"""

import re

from catalog.datasheets.record import Direction, Reading, num, reading
from catalog.datasheets.results import pass_over, take_row
from catalog.datasheets.rows import label_of, read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

#: The settings, by their name in English or in Polish.
_settings = {
    "nozzle": re.compile(r"^(3D printing temperature|Temperatura dyszy) \[C\]$"),
    "bed": re.compile(r"^(Heated bed|Temperatura stołu) \[C\]$"),
    "fan": re.compile(r"^(Cooling fan|Nawiew) \[%\]$"),
}
_drying_setting = re.compile(r"^(Drying conditions \[C/h\]|Warunki suszenia \[C/godz\])$")
#: "50/4" or "60-65/4-6": the lowest temperature, then the fewest hours.
_drying = re.compile(r"^(\d+(?:[.,]\d+)?)(?:\s*-\s*\d+)?\s*/\s*(\d+(?:[.,]\d+)?)(?:\s*-\s*\d+)?$")
#: "14.07.2025".
_date = re.compile(r"^\d{2}\.\d{2}\.(\d{4})$")
#: A temperature, "-30°C", "0 °C" or "(-30 C)", in a row's label or standard.
_temperature = re.compile(r"(?<![\d.,])(-?\d+)\s?°?\s?C\b")
#: The temperature pieces were printed at, in a label: "(220 deg C)", "[260 °C]", "(220 st. C)".
_print_temperature = re.compile(r"[(\[]\s*\d{3}\s*(?:°\s?C|deg C|st\. C)?\s*[)\]]")
#: A label that names the axis its pieces were printed along: "XY axis", or in Polish "oś XY".
_axis = re.compile(r"\b(XY|YX|ZX) axis\b|\boś (XY|YX|ZX)\b")
_axes: dict[str, Direction] = {"XY": "XY", "ZX": "Z"}
#: A tensile strain that says neither at yield nor at break: "Tensile Strain", at the label's end.
_bare_strain = re.compile(r"\bTensile Strain$", re.IGNORECASE)
#: Each test a label may name, and the standards of another test that contradict it.
_other_tests = (
    (re.compile(r"\bIzod"), re.compile(r"\bISO ?179\b")),
    (re.compile(r"\bCharpy"), re.compile(r"\bISO ?180\b")),
    (re.compile(r"\b(Tensile|Elastic) modulus", re.IGNORECASE), re.compile(r"\bD ?790\b|\bISO ?178\b")),
    (re.compile(r"\bFlexural", re.IGNORECASE), re.compile(r"\bD ?638\b|\bISO ?527\b")),
)

COLD = "an impact strength at a low temperature, which the catalog has no place for"
TWO_TEMPERATURES = "one of two results, of pieces printed at different temperatures"
OTHER_TEST = "its label names one test and its standard another"
BARE_STRAIN = "a tensile strain that says neither at yield nor at break"
AT_YIELD = "a tensile modulus at yield, whose value is a stress"
ON_EDGE = "pieces printed along YX, on their edge, a direction the catalog has no place for"
OUT_OF_STEP = "its unit or standard cell names a property: the sheet's cells are out of step"
PER_METRE = "an impact strength in J/m, per metre of notch, where the catalog keeps kJ/m2"
SECOND_NUMBER = "its standard lends it a second number, which would be read as a result"
#: Reasons a row's value would be misread, as another property or with another's number: such a row
#: is held back under the property its label names, without a value.
_MISREAD = frozenset({SECOND_NUMBER, OUT_OF_STEP, BARE_STRAIN, AT_YIELD})


def read_rosa3d(text: str) -> Reading | None:
    """A page's text, or ``None`` when it is no ROSA3D product's."""
    lines = normalize(text).split("\n")
    if not lines[0].startswith("FILAMENT 3D "):
        return None
    settings = dict(line.split(": ", 1) for line in lines[1:] if ": " in line and " | " not in line)
    read = reading(lines[0], _version(settings.get("tds-datem", "")))
    for name, value in settings.items():
        _setting(read, name, value)
    seen: set[str] = set()
    for row in (line for line in lines[1:] if " | " in line):
        _read_row(read, row, seen)
    keep_printed(read)
    return read


def _version(date: str) -> str | None:
    """The sheet's date, or ``None`` when it has none, or one before 1900."""
    found = _date.match(date)
    return date if found and int(found[1]) >= 1900 else None


def _setting(read: Reading, name: str, value: str) -> None:
    """One printing setting into ``read``."""
    for key, label in _settings.items():
        if label.match(name) and read[key] is None:  # type: ignore[literal-required]
            read[key] = range_of(value)  # type: ignore[literal-required]
    drying = _drying.match(value)
    if _drying_setting.match(name) and drying and read["drying"] is None:
        read["drying"] = {"temperature": num(_number(drying[1])), "hours": num(_number(drying[2]))}


def _number(written: str) -> float:
    return float(written.replace(",", "."))


def _read_row(read: Reading, row: str, seen: set[str]) -> None:
    """One row into ``read``: passed over, when it would be misread, or read in its direction."""
    reason = _passed_over(row)
    if reason is not None:
        misread = reason in _MISREAD
        pass_over(read, row, reason, row=row.split(" | ", maxsplit=1)[0] if misread else None, values=not misread)
        return
    axis = _axis.search(row.split(" | ", maxsplit=1)[0])
    take_row(read, row, seen, direction=None if axis is None else _axes[axis[1] or axis[2]])


def _passed_over(row: str) -> str | None:
    """Why a row would be misread, or ``None`` when it would not."""
    label, _, unit, standard = row.split(" | ")
    axis = _axis.search(label)
    checks = (
        (_cold(label, standard), COLD),
        (bool(_print_temperature.search(label)), TWO_TEMPERATURES),
        (_other_test(label, standard), OTHER_TEST),
        (bool(_bare_strain.search(label)), BARE_STRAIN),
        (bool(re.search(r"\bmodulus at yield\b", label, re.IGNORECASE)), AT_YIELD),
        (axis is not None and "YX" in axis.groups(), ON_EDGE),
        (unit == "J/m", PER_METRE),
        (any(label_of(cell)[0] for cell in (unit, standard)), OUT_OF_STEP),
        (_results_of(row) > 1, SECOND_NUMBER),
    )
    return next((reason for failed, reason in checks if failed), None)


def _results_of(row: str) -> int:
    """How many results the row reader finds in a row of one value."""
    found = read_row(row)
    return len(found) if isinstance(found, list) else 0


def _cold(label: str, standard: str) -> bool:
    """Whether an impact strength, as its label names one, was tested at other than 23 °C, as its
    label or its standard says: "Charpy (-30 °C)", or "ISO 180, -30°C"."""
    tested = [int(found) for found in _temperature.findall(f"{label} {standard}")]
    return "impact" in (label_of(label)[0] or "") and any(temperature != 23 for temperature in tested)


def _other_test(label: str, standard: str) -> bool:
    """Whether the label names one test and the standard another: Izod's and Charpy's, ISO 179, or the
    reverse, ISO 180; a tensile modulus and a flexural standard, or the reverse."""
    return any(test.search(label) and other.search(standard) for test, other in _other_tests)
