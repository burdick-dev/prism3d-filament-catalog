"""Reads Arianeplast's "Fiche Technique" (two templates, in French).

- PLA+'s: "Caractéristiques techniques de la matière", a table of rows of a label, a method, a unit
  and a value, "Densité ASTM D792 g/cm³ 1,24": "valeurs typiques du grade de matière", the plastic's
  own, which do not say how their pieces were made.
- PLA Carbone's: "Caractéristiques techniques", tables of a property on a line of its own, then a
  row for each way it was measured, "Sur matière ISO 1183 1,26 g/cm³", the row wrapping onto the lines
  before its method. Most rows say "injection plastique": their pieces were injection moulded.
"""

import re

from catalog.datasheets.record import Range, Reading, reading
from catalog.datasheets.results import take_rows
from catalog.datasheets.specimens import keep_printed, says_moulded
from catalog.datasheets.text import group_of, normalize, range_of

_named = re.compile(r"^(?:Dénomination du produit|Nom du produit :) (.+)$", re.MULTILINE)
_version = re.compile(r"^Révision :? ?(\d+(?:\.\d+)?)", re.MULTILINE)
_matter = re.compile(r"^Propriété Méthode d.essai Unité Valeur\n(.+?)\n\d+\. ", re.MULTILINE | re.DOTALL)
_technical = re.compile(r"^Section 3 : Caractéristiques techniques\n(.+?)\nSection 4", re.MULTILINE | re.DOTALL)
#: A table's heading, as "Propriétés Mécaniques Standard Valeur Unité de Mesure", and the page's footer.
_heading = re.compile(r"Standard Valeur Unité de Mesure$|^ArianePlast, ")
#: Where a row of PLA Carbone's tables ends: at its method, or at "--" for none.
_method = re.compile(r"\b(?:ISO|ASTM)\b|--")
_number = re.compile(r"\d")


def read_arianeplast(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither template."""
    text = normalize(text)
    named = _named.search(text)
    if named is None:
        return None
    read = reading(named[1].strip(), group_of(_version, text))
    if matter := _matter.search(text):
        take_rows(read, matter[1].splitlines())
    elif technical := _technical.search(text):
        take_rows(read, _rows_of(technical[1].splitlines()))
    else:
        return None
    keep_printed(read, moulded=says_moulded(text))
    _take_settings(read, text)
    return read


def _rows_of(lines: list[str]) -> list[str]:
    """PLA Carbone's rows, each with its property's line before it, apart by " | ", as the two need
    not be next to each other: a row's lines run to its method, and a line without a number that
    starts a row is the property its rows are under."""
    rows: list[str] = []
    property = ""
    row: list[str] = []
    for line in lines:
        if _heading.search(line):
            property, row = "", []
            continue
        if not row and not _number.search(line) and not _method.search(line):
            property = line
            continue
        row.append(line)
        if _method.search(line):
            rows.append(" | ".join([property, " ".join(row)]) if property else " ".join(row))
            row = []
    return rows


def _take_settings(read: Reading, text: str) -> None:
    """The nozzle, the bed and drying, as each template writes them."""

    def setting(label: str) -> Range | None:
        found = re.search(rf"^{label} (.+)$", text, re.MULTILINE)
        return None if found is None else range_of(found[1])

    read["nozzle"] = setting("Température de buse") or setting("Température d.impression")
    # PLA+'s "Non indispensable ; 50 - 70 °C selon la machine": not needed, else 50 to 70.
    read["bed"] = setting("Température de plateau")
    drying = setting("Conditions d.étuvage des filaments")
    if drying is not None:
        read["drying"] = {"temperature": drying["min"], "hours": None}
