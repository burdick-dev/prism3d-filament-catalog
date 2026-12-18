"""Reads Snapmaker's technical data sheets (V1.0.0 to V1.0.2).

"Technical Data Sheet", then the product ("| ABS"), then numbered sections: Recommended Printing
Settings, Properties (a Physical and a Mechanical table, "Subjects Testing Methods Data", then
"Other Physical and Chemical Properties", whose Composition row says what the filament is made of,
catalog.datasheets.composition), and a Specimen Test page. That page gives the "Specimen Printing
Conditions" and names each printed test piece by its method, as "Tensile Testing Specimen" over
"ISO 527, GB/T 1040". The sheet's version is its last line, such as "V1.0.2".

A result that depends on its test piece is kept only when its row cites a method the Specimen Test
page shows a printed piece for. Others, such as heat deflection (ISO 75), or rows citing a method
the page does not show, such as TPU 90A's ISO 37, are kept without saying how. When the page has no printing
conditions, only those whose row names a direction are kept (catalog.datasheets.specimens). Rows
give their direction, "(X-Y)" or "(Z)". An impact result is read only when its row says
"(Notched)": some sheets mark it and some do not, so an unmarked one could be either.
"""

import re

from catalog.datasheets.composition import row_of
from catalog.datasheets.record import Range, Reading, Specimen, num, reading
from catalog.datasheets.results import pass_over, take_as_made, take_row
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of, rows_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

#: Lines that start a row of the Recommended Printing Settings. Page numbers, table headings and the
#: printing tips start rows too, so they do not run into the row above; those rows are passed over.
_setting_labels = [
    re.compile(pattern)
    for pattern in [
        r"^Drying Settings",
        r"^Printing and Storage",
        r"^Nozzle Size",
        r"^Nozzle Temperature",
        r"^Bed Type",
        r"^Bed Surface Preparation",
        r"^Bed Temperature",
        r"^Cooling Fan",
        r"^Printing Speed",
        r"^Retraction",
        r"^Chamber Temperature",
        r"^Max (Overhang|Bridging)",
        r"^Support",
        r"^Subjects",
        r"^Printing Tips",
        r"^Please Note",
        r"^\(continued\)",
        r"^\d{1,2}$",
    ]
]

#: Lines that start a row of the Properties tables, with the same furniture as above.
_property_labels = [
    re.compile(pattern)
    for pattern in [
        r"^Density",
        r"^Melt Index",
        r"^Melting Temperature",
        r"^Glass Transition",
        r"^Decomposition",
        r"^Crystallization",
        r"^Vica[rt] Softening",
        r"^Heat Deflection",
        r"^Saturated Water Absorption",
        r"^Shore Hardness",
        r"^Young's Modulus",
        r"^Tensile Strength",
        r"^Breaking Elongation",
        r"^Stress at",
        r"^Bending (Modulus|Strength)",
        r"^Impact Strength",
        r"^(Physical|Mechanical|Other Physical and Chemical) Properties",
        r"^Subjects",
        r"^Printing Tips",
        r"^\d{1,2}$",
    ]
]

#: An impact row giving the notched result first, then another: "… 4.95 ± 0.55 kJ/m² (Notched); 20.24 ± 3.95 kJ/m²".
_notched_first = re.compile(r"^(.*\(Notched\));\s*\S")


def read_snapmaker(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not Snapmaker's template."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    if len(lines) < 2 or lines[0] != "Technical Data Sheet" or "www.snapmaker.com" not in lines:
        return None
    settings_at = _index(lines, "3 Recommended Printing Settings")
    properties_at = _index(lines, "4 Properties")
    specimen_at = _index(lines, "5 Specimen Test")
    if settings_at < 0 or properties_at < settings_at or specimen_at < properties_at:
        return None
    title = re.sub(r"^\|\s*", "", lines[1])
    version = next((line for line in reversed(lines) if re.fullmatch(r"V\d+(\.\d+)+", line)), None)
    specimen, methods = _specimen_of(lines[specimen_at:])
    read = reading(title, version, specimen)
    for row in rows_of(lines[settings_at + 1 : properties_at], _setting_labels):
        _setting(read, row)
    seen: set[str] = set()
    for row in rows_of(lines[properties_at + 1 : specimen_at], _property_labels):
        _result(read, row, methods, seen)
    read["made_of"] = row_of(lines[properties_at + 1 : specimen_at], "Composition")
    keep_printed(read)
    return read


def _index(lines: list[str], line: str) -> int:
    return lines.index(line) if line in lines else -1


def _specimen_of(lines: list[str]) -> tuple[Specimen | None, list[str]]:
    """The Specimen Test page's printing conditions, and the method of each test piece it shows.

    The conditions run from "Specimen Printing Conditions" to the note "Based on 0.4 mm nozzle. …",
    which the PDF may wrap. Each piece is named, as "Tensile Testing Specimen", over its method.
    """
    pieces = [
        (line, lines[at + 1])
        for at, line in enumerate(lines[:-1])
        if re.fullmatch(r"\w+ Testing Specimen", line) and re.match(r"(ISO|ASTM)\b", lines[at + 1])
    ]
    methods = [method for _, method in pieces]
    if "Specimen Printing Conditions" not in lines:
        return None, methods
    table: list[str] = []
    note = 0
    for line in lines[lines.index("Specimen Printing Conditions") :]:
        if line == "" or line.startswith("Subjects"):
            continue
        if note:
            # The note wraps onto two or three lines at most; one that runs on is not this note.
            if table[-1].endswith("diameters.") or note == 3:
                break
            table[-1] += f" {line}"
            note += 1
        elif len(table) < 8:
            table.append(line)
            note = 1 if line.startswith("Based on") else 0
        else:
            break
    if not table[-1].startswith("Based on") or not table[-1].endswith("diameters."):
        # No note closes the conditions: not the page this reader knows.
        return None, methods
    listed = [*table, *(part for piece in pieces for part in piece)]
    return {"process": "printed", "source_quote": "; ".join(listed)}, methods


def _setting(read: Reading, row: str) -> None:
    """One recommended setting into ``read``."""

    def range_if(label: str) -> Range | None:
        # "Up to 200 mm/s" is a highest speed, as "< 200 mm/s" is.
        return range_of(re.sub(r"\bUp to\b", "<", row)) if re.search(label, row) else None

    for key, label in (
        ("nozzle", r"^Nozzle Temperature"),
        ("bed", r"^Bed Temperature"),
        ("chamber", r"^Chamber Temperature"),
        ("fan", r"^Cooling Fan"),
        ("print_speed", r"^Printing Speed"),
    ):
        if read[key] is None:  # type: ignore[literal-required]
            read[key] = range_if(label)  # type: ignore[literal-required]
    if row.startswith("Nozzle Size") and read["min_nozzle"] is None:
        sizes = [float(match[0]) for match in re.finditer(r"\d+(\.\d+)?", row)]
        read["min_nozzle"] = num(min(sizes)) if sizes else None
    drying = re.search(r"^Drying Settings.*?(\d+(?:\.\d+)?)\s*°C\s*,\s*(\d+(?:\.\d+)?)\s*h\b", row)
    if drying and read["drying"] is None:
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}


def _result(read: Reading, row: str, methods: list[str], seen: set[str]) -> None:
    """One row of the Properties tables into ``read``.

    A result that depends on its test piece is kept only when the row cites a method the sheet
    shows a printed piece for; otherwise it is labelled as not said. An impact result is read only when its row
    says "(Notched)", and of a row giving the notched result first and an unmarked one after it, the
    notched one alone.
    """
    if read_row(row) == "skip":
        return
    named = term_of(row)
    property = "" if named is None or named.term.property is None else named.term.property
    if needs_printed_specimen(property) and not any(method in row for method in methods):
        # The sheet shows no printed piece for its method.
        take_as_made(read, row, None)
        return
    if property == "impact_strength" and "(Notched)" not in row:
        # Some sheets mark the notched result and some do not: an unmarked one could be either.
        why = "the row does not say whether its pieces were notched"
        pass_over(read, row, why, listed=f"(not read: {why}) {row}", values=False)
        return
    notched = _notched_first.match(row)
    if notched:
        why = "the unnotched result beside the notched one: only the notched result is read"
        # The second result alone, after the row's label and direction, so its value is kept.
        label = re.match(r"^.*?\((?:X-?Y|Z)\)", row) or re.match(r"^\D*", row)
        second = row[notched.end(1) + 1 :].strip()
        pass_over(
            read,
            row,
            why,
            listed=f"(only the notched result is read) {row}",
            row=f"{'' if label is None else label[0].strip()} {second}",
        )
        row = notched[1]
    take_row(read, row, seen)
