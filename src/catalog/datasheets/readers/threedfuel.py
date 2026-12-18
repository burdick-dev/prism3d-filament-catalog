"""Reads 3D-Fuel's "Technical Data Sheet" (three templates).

- Tough Pro PLA+ (revised October 2026): one column of results per print orientation, "XY Axis",
  "YX Axis" and "ZX Axis", each in imperial units with the metric value in brackets, "5,802 (40)".
  Its pieces were printed. As ISO/ASTM 52921 names an orientation, "ZX" stands upright (Z) and "YX"
  lies flat as "XY" does; the catalog keeps one flat result, XY's.
- Standard PLA+: a "Resin Typical Material Properties" table, "Maximum Tensile Strength, MPa ASTM D638
  41", whose footnote says its pieces were printed, and its settings in a paragraph.
- Pro PCTG and Pro PETG: one table by ASTM methods and one by ISO, each row a label, a method, a unit
  and a value. Their results come from moulded and printed pieces, and the sheet does not say which,
  so only the plastic's own properties are kept.
"""

import re

from catalog.datasheets.record import Range, Reading, reading
from catalog.datasheets.results import keep, leave_out, pass_over, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import NOT_SAID, keep_printed
from catalog.datasheets.text import normalize, range_of, rows_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

#: Why YX's results are passed over.
#: Why the results of annealed pieces are held back: three columns, of degrees of crystallinity, whose
#: numbers run together with their conversions.
ANNEALED = "from annealed pieces, in columns whose numbers its reader cannot tell apart"
SECOND_FLAT = "a second flat orientation: the catalog keeps XY's"
#: Why a Pro sheet's results are left out.
MIXED = (
    "it depends on its test piece, and the sheet's results come from moulded and printed pieces without saying which"
)

_tough_title = re.compile(r"^TECHNICAL DATA SHEET\n(.+)\nRev\. (.+?) \|", re.MULTILINE)
_columns = re.compile(r"^Mechanical Properties \(\d\) XY Axis YX Axis ZX Axis ASTM method$", re.MULTILINE)
_tough_printed = re.compile(r"printed specimens at 100% infill")
#: "Tensile Strength, psi (MPa) 5,802 (40) 4,641 (32) 3,481 (24) D638".
_directed = re.compile(r"^(?P<label>.+?\(.+?\)) (?P<values>(?:\S+ \(\S+\) ){3})(?P<method>[DE]\d+)$", re.MULTILINE)
_physical = re.compile(r"^Physical Properties \(1\)[^\n]*\n(.+?)\n\(1\)", re.MULTILINE | re.DOTALL)

_standard_title = re.compile(r"^Technical Data Sheet\n(.+)\nGeneral Information", re.MULTILINE)
_standard_table = re.compile(
    r"^Property Standard\* [^\n]+\n(.+?)\n\*(All test specimen were 3D printed)", re.MULTILINE | re.DOTALL
)
_standard_nozzle = re.compile(r"print temperature of (\d+) to (\d+) degrees Celsius")
_standard_speed = re.compile(r"Print speed should remain between\s+(\d+) and (\d+) mm/s")

_pro_title = re.compile(r"^(Pro P[A-Z]+)$", re.MULTILINE)
_pro_tables = re.compile(
    r"^Property Test Method Unit Result\n(.+?)\n(?:Physical Properties|Product Information)", re.MULTILINE | re.DOTALL
)
_gravity = re.compile(r"Specific Gravity ASTM D792 - (\d\.\d+)")


def read_3d_fuel(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is none of these templates."""
    text = normalize(text)
    if (tough := _tough_title.search(text)) and _columns.search(text):
        return _tough(text, tough)
    if standard := _standard_title.search(text):
        return _standard(text, standard[1])
    if (pro := _pro_title.search(text)) and _pro_tables.search(text):
        return _pro(text, pro[1])
    return None


def _tough(text: str, title: re.Match[str]) -> Reading:
    read = reading(title[1], title[2])
    printed = _tough_printed.search(text)
    if printed is not None:
        read["specimen"] = {"process": "printed", "source_quote": printed[0]}
    seen: set[str] = set()
    physical = _physical.search(text)
    for row in [] if physical is None else physical[1].splitlines():
        take_row(read, row, seen)
    for row in _directed.finditer(text):
        _take_directed(read, row, seen)
    keep_printed(read)
    read["nozzle"] = _range(text, r"^Nozzle Temperature (\d+-\d+ °C)")
    read["bed"] = _range(text, r"^Bed Temperature\n(\d+-\d+ °C)")
    read["print_speed"] = _range(text, r"^Print Speed (\d+-\d+ mm/s)")
    drying = re.search(r"^Drying (\d+) °C,", text, re.MULTILINE)
    read["drying"] = None if drying is None else {"temperature": int(drying[1]), "hours": None}
    return read


def _take_directed(read: Reading, row: re.Match[str], seen: set[str]) -> None:
    """One row of the orientation columns: XY's result and ZX's, each quoted by its cells."""
    if re.search(r"annealed|crystalline", row[0]):
        leave_out(read, row[0], ANNEALED, values=False)
        return
    metric = re.findall(r"\((\S+)\)", row["values"])
    for column, value in zip(("XY", "YX", "ZX"), metric, strict=True):
        quote = f"{row['label']} | {column} Axis | ({value}) | {row['method']}"
        if column == "YX":
            pass_over(read, quote, SECOND_FLAT, values=False)
            continue
        results = read_row(quote)
        if not isinstance(results, list):
            continue
        for result in results:
            keep(read, {**result, "direction": "XY" if column == "XY" else "Z"}, seen)


def _standard(text: str, title: str) -> Reading | None:
    table = _standard_table.search(text)
    if table is None:
        return None
    read = reading(title, None)
    read["specimen"] = {"process": "printed", "source_quote": table[2]}
    seen: set[str] = set()
    for row in table[1].splitlines():
        take_row(read, row, seen)
    keep_printed(read)
    nozzle, speed = _standard_nozzle.search(text), _standard_speed.search(text)
    read["nozzle"] = None if nozzle is None else {"min": int(nozzle[1]), "max": int(nozzle[2])}
    read["print_speed"] = None if speed is None else {"min": int(speed[1]), "max": int(speed[2])}
    return read


def _pro(text: str, title: str) -> Reading:
    read = reading(title, None)
    reason = MIXED if re.search(r"injection molded\s+and 3D printed parts", text) else NOT_SAID
    seen: set[str] = set()
    for table in _pro_tables.finditer(text):
        for row in rows_of(table[1].split("\n"), [re.compile(r"^[A-Z]")]):
            _take_pro_row(read, row, reason, seen)
    return read


def _take_pro_row(read: Reading, row: str, reason: str, seen: set[str]) -> None:
    if gravity := _gravity.fullmatch(row):
        read["density"] = float(gravity[1])
        return
    named = term_of(row)
    if named is not None and named.term.property is not None and needs_printed_specimen(named.term.property):
        # Its units, "Kgf/cm2", are none the row reader knows; it is never kept either way.
        leave_out(read, row, reason, values=False)
    else:
        take_row(read, row, seen)


def _range(text: str, pattern: str) -> Range | None:
    found = re.search(pattern, text, re.MULTILINE)
    return None if found is None else range_of(found[1])
