"""Reads American Filament's "Technical Data Sheet" (two templates).

- Tough Pro PLA+: 3D-Fuel's Tough Pro layout (catalog.datasheets.readers.threedfuel) in capitals, one
  column of results per print orientation, "XY AXIS", "YX AXIS" and "ZX AXIS", each in imperial units
  with the metric value in brackets. Its footnote says the pieces were printed and annealed "unless
  otherwise noted": a row marked "[amorphous]" is from pieces left as printed, every other from
  annealed ones. "ZX" stands upright (Z) and "YX" lies flat as "XY" does; the catalog keeps XY's.
- PCTG: "Typical Properties", rows of a label, a method, a unit and a value, some under a heading,
  as "Izod Impact Resistance" and "Notched ISO 178/A" over "23ºC kJ/m2 5.2". It does not say how its
  pieces were made.
"""

import re

from catalog.datasheets.record import Direction, Measurement, Range, Reading, Specimen, reading
from catalog.datasheets.results import keep, pass_over, take_as_made, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of

#: Why YX's results are passed over.
SECOND_FLAT = "a second flat orientation: the catalog keeps XY's"
#: Why an impact result at a temperature below the room's is passed over.
COLD = "an impact test below room temperature: the catalog keeps the one at 23 °C"

_title = re.compile(r"^AMERICAN FILAMENT\n(.+) Technical Data Sheet$", re.MULTILINE)

_columns = re.compile(r"^MECHANICAL PROPERTIES \(\d\) XY AXIS YX AXIS ZX AXIS ASTM METHOD$", re.MULTILINE)
_printed = re.compile(r"All 3D printed parts printed at 100% infill and annealed")
#: "Tensile Strength, psi (MPa) 5,802 (40) 4,641 (32) 3,481 (24) D638".
_directed = re.compile(r"^(?P<label>.+?\(.+?\)) (?P<values>(?:\S+ \(\S+\) ){3})(?P<method>[DE]\d+)$", re.MULTILINE)
_physical = re.compile(r"^PHYSICAL PROPERTIES \(1\)[^\n]*\n(.+?)\n\(1\)", re.MULTILINE | re.DOTALL)
_distortion = re.compile(r"^(Heat Distortion Temperature \(°C\))\n(66 psi \(0\.45 MPa\))\n(\S+ E2092)$", re.MULTILINE)

_typical = re.compile(r"^PROPERTIES TEST METHODS UNITS VALUES\n(.+?)\n3D Printing Settings", re.MULTILINE | re.DOTALL)
#: A row ends in its value, "5.2", "80 - 85" or "Not Break"; a heading does not.
_row = re.compile(r" (?:\d+(?:\.\d+)?(?: - \d+(?:\.\d+)?)?|Not Break)$")
_section = re.compile(r"^[A-Z][a-z]+ Properties$")
_cold = re.compile(r"^(?!23ºC)-?\d+ºC ")


def read_american_filament(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither template."""
    text = normalize(text)
    title = _title.search(text)
    if title is None:
        return None
    if _columns.search(text):
        return _tough(text, title[1])
    if typical := _typical.search(text):
        return _typical_properties(text, title[1], typical[1])
    return None


def _tough(text: str, title: str) -> Reading:
    read = reading(title, None, _specimen_of(text))
    seen: set[str] = set()
    for row in _physical_rows(text):
        take_row(read, row, seen)
    for directed in _directed.finditer(text):
        _take_directed(read, directed, seen)
    if distortion := _distortion.search(text):
        take_as_made(read, " | ".join(distortion.groups()), "annealed")
    keep_printed(read)
    read["nozzle"] = _range(text, r"^3D Printing Temperature (\d+-\d+°C)")
    read["bed"] = _range(text, r"^Print Bed Temperature (\d+-\d+°C)")
    return read


def _specimen_of(text: str) -> Specimen | None:
    """The footnote saying the pieces were printed, and annealed."""
    printed = _printed.search(text)
    return None if printed is None else {"process": "printed", "source_quote": printed[0]}


def _physical_rows(text: str) -> list[str]:
    """The rows of the "PHYSICAL PROPERTIES" table, the plastic's own."""
    physical = _physical.search(text)
    return [] if physical is None else physical[1].splitlines()


def _take_directed(read: Reading, row: re.Match[str], seen: set[str]) -> None:
    """One row of the orientation columns: XY's result and ZX's, each quoted by its cells, from
    annealed pieces unless the row says "[amorphous]"."""
    metric = re.findall(r"\((\S+)\)", row["values"])
    annealed = "[amorphous]" not in row["label"]
    for column, value in zip(("XY", "YX", "ZX"), metric, strict=True):
        quote = f"{row['label']} | {column} AXIS | ({value}) | {row['method']}"
        if column == "YX":
            pass_over(read, quote, SECOND_FLAT, values=False)
        else:
            _take_column(read, quote, "XY" if column == "XY" else "Z", annealed, seen)


def _take_column(read: Reading, quote: str, direction: Direction, annealed: bool, seen: set[str]) -> None:
    """One orientation's cell, quoted by ``quote``, in ``direction``: listed under ``unparsed`` when
    it cannot be read."""
    results = read_row(quote)
    if not isinstance(results, list):
        take_row(read, quote, seen)
        return
    for result in results:
        directed: Measurement = {**result, "direction": direction}
        if annealed:
            directed["made"] = "annealed"
        keep(read, directed, seen)


def _typical_properties(text: str, title: str, table: str) -> Reading:
    read = reading(title, None)
    seen: set[str] = set()
    for row in _rows_of(table.splitlines()):
        if _cold.match(row.rsplit(" | ", 1)[-1]):
            pass_over(read, row, COLD)
        else:
            take_row(read, row, seen)
    keep_printed(read)
    read["nozzle"] = _range(text, r"^Nozzle Temperature ºC (.+)$")
    read["bed"] = _range(text, r"^Print Bed Temperature ºC (.+)$")
    read["print_speed"] = _range(text, r"^Print Speed mm/s (.+)$")
    return read


def _rows_of(lines: list[str]) -> list[str]:
    """The table's rows, each under its headings joined by " | ": a section's name, as "Thermal
    Properties", ends them; a heading with no number, as "Izod Impact Resistance", starts a group; and
    one with a method, as "Notched ISO 178/A", is the group's second."""
    rows: list[str] = []
    heads: list[str] = []
    for line in lines:
        if _row.search(line):
            rows.append(" | ".join([*heads, line]))
        else:
            heads = _heads_after(heads, line)
    return rows


def _heads_after(heads: list[str], line: str) -> list[str]:
    """The headings over the rows after ``line``, a line that is no row."""
    if _section.match(line):
        return []
    if not re.search(r"\d", line):
        return [line]
    # A heading with a method is the second under a group's name, or a group of its own.
    return [heads[0], line] if heads and not re.search(r"\d", heads[0]) else [line]


def _range(text: str, pattern: str) -> Range | None:
    found = re.search(pattern, text, re.MULTILINE)
    return None if found is None else range_of(found[1])
