"""Reads Bambu Lab's technical data sheets (templates V1.0 to V4.0).

A title, then sections that each start with "• ", holding two- or three-column tables flattened to
one row per line.
"""

import re

from catalog.datasheets.composition import row_of
from catalog.datasheets.record import Range, Reading, Specimen, num, reading
from catalog.datasheets.results import take_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize, range_of, rows_of, sections
from catalog.datasheets.vocabulary import needs_printed_specimen

#: Rows that start a recommended setting. Others in that section continue the row above.
setting_labels = [
    re.compile(pattern)
    for pattern in [
        r"^Drying Settings",
        r"^Printing and (Storage|Keeping)",
        r"^Nozzle Size",
        r"^Nozzle Temperature",
        r"^(Build Plate Type|Bed Type)",
        r"^Bed Surface Preparation",
        r"^Bed Temperature",
        r"^Cooling Fan",
        r"^Printing Speed",
        r"^Retraction",
        r"^Chamber Temperature",
        r"^Max (Overhang|Bridging)",
        r"^Support",
        r"^Glue",
        r"^Printers Compatibility",
    ]
]

#: A table's own heading, such as "Mechanical Properties (Dry state)".
_heading = re.compile(r"^[A-Z][a-z]+( [A-Za-z]+)* Properties")

#: Rows that start a result in the Properties section.
_property_labels = [
    *(
        re.compile(pattern)
        for pattern in [
            r"^Density",
            r"^Melt Index",
            r"^Melting Temperature",
            r"^Glass Transition",
            r"^Crystallization",
            r"^Vica[rt] Softening",
            r"^Heat Deflection",
            r"^Saturated Water Absorption",
            r"^Young's Modulus",
            r"^Tensile Strength",
            r"^Breaking Elongation",
            r"^Bending (Modulus|Strength)",
            r"^Impact Strength",
        ]
    ),
    _heading,
    re.compile(r"^Subjects"),
    # V1.0 sheets put their specimen note right under the table; it is not part of the last row.
    re.compile(r"^All the specimens"),
]

#: "All the specimens were annealed and dried at 55 °C for 8 h before testing." A sheet that only says
#: how a print may be annealed says nothing of its test pieces, and "not annealed" is no annealing.
_annealed = re.compile(r"\bAll the specimens were annealed\b")


def read_bambu(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is not this template."""
    lines = normalize(text).split("\n")
    version = re.search(r"Technical Data Sheet (V\d+(\.\d+)?)", " ".join(lines))
    parts = sections(lines)
    settings = parts.get("Recommended Printing Settings")
    properties = parts.get("Properties")
    if version is None or settings is None or properties is None:
        return None
    at = next((index for index, line in enumerate(lines) if "Technical Data Sheet" in line), -1)
    title = lines[at + 1].strip() if at + 1 < len(lines) else ""
    read = reading(title, version[1], _specimen_of(parts.get("Specimen Test")))
    for row in rows_of(settings, setting_labels):
        setting(read, row)
    _results(read, properties)
    # What the "Other Physical and Chemical Properties" table's Composition row says it is made of.
    read["made_of"] = row_of(properties, "Composition")
    if _annealed.search(" ".join(" ".join(lines).split())):
        for result in read["measurements"]:
            if needs_printed_specimen(result["property"]):
                result["made"] = "annealed"
    keep_printed(read)
    return read


def _specimen_of(lines: list[str] | None) -> Specimen | None:
    """The sheet's "Specimen Printing Conditions" table: its test pieces were printed, and how."""
    if lines is None:
        return None
    at = next((index for index, line in enumerate(lines) if "Specimen Printing Conditions" in line), -1)
    if at < 0:
        return None
    table = [line for line in lines[at : at + 6] if line != "" and not line.startswith("Subjects")]
    return {"process": "printed", "source_quote": "; ".join(table)}


def setting(read: Reading, row: str) -> None:
    """One recommended setting into ``read``."""

    def range_if(label: str) -> Range | None:
        return range_of(row) if re.search(label, row) else None

    for key, label in (
        ("nozzle", r"^Nozzle Temperature"),
        ("bed", r"^Bed Temperature"),
        ("chamber", r"^Chamber Temperature"),
        ("fan", r"^Cooling Fan"),
        ("print_speed", r"^Printing Speed"),
    ):
        if read[key] is None:  # type: ignore[literal-required]
            read[key] = range_if(label)  # type: ignore[literal-required]
    if row.startswith("Nozzle Size"):
        sizes = [float(match[0]) for match in re.finditer(r"\d+(\.\d+)?", row)]
        read["min_nozzle"] = num(min(sizes)) if sizes else None
    drying = re.search(r"^Drying Settings.*?(\d+(?:\.\d+)?)\s*°C,\s*(\d+(?:\.\d+)?)", row)
    if drying and read["drying"] is None:
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}


def _results(read: Reading, lines: list[str]) -> None:
    """The Properties section's results. The first of a property and direction wins."""
    conditioning: str | None = None
    seen: set[str] = set()
    for row in rows_of(lines, _property_labels):
        if _heading.search(row):
            conditioning = "dry" if re.search(r"Dry state", row, re.IGNORECASE) else None
            continue
        if re.match(r"(Subjects|All the specimens)", row):
            continue
        take_row(read, row, seen, conditioning)
