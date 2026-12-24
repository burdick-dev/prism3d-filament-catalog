"""Reads Filamentworld's "Datenblatt" (two templates, in German).

- ABS's: "MATERIALEIGENSCHAFTEN", a table of rows, "Dichte 1,05 g/cm³ ASTM D792", some with the
  conditions of their test after the standard, "3,2 mm, 50 mm/min". Each row is read and quoted up to
  its standard, or to the temperature of its test when that comes next: its impact strength is given
  at 23 °C and at −30 °C. The sheet says its values are "gemessen an spritzgegossenen Prüfkörpern",
  measured on injection-moulded pieces, so its results are labelled moulded.
- PETG's: the PDF wrote its table a column at a time: every label, then every value, then every
  standard. The first two labels are the print settings, whose values follow the standards.
"""

import re

from catalog.datasheets.record import Range, Reading, reading
from catalog.datasheets.results import take_rows
from catalog.datasheets.specimens import keep_printed, says_moulded
from catalog.datasheets.text import group_of, normalize, range_of

_title = re.compile(r"^(\S+) DATENBLATT$", re.MULTILINE)
_version = re.compile(r"· Stand (\S+)$", re.MULTILINE)
_rows = re.compile(r"^Eigenschaft Wert Einheit Prüfnorm Bedingung\n(.+?)\nTypische Werte", re.MULTILINE | re.DOTALL)
#: A row up to the end of its standard, with the temperature of its test when that is its first
#: condition, "ASTM D256 −30 °C, 3,2 mm", and without the others.
_to_standard = re.compile(r"^.+? (?:ASTM D\d+|UL 94)(?: [-−]?\d+ °C(?=,))?")
_settings_labels = ["Empf. Drucktemperatur", "Temperatur Druckplatte"]


def read_filamentworld(text: str) -> Reading | None:
    """The sheet's text as read from the PDF, or ``None`` when it is neither template."""
    text = normalize(text)
    title = _title.search(text)
    if title is None:
        return None
    read = reading(title[1], group_of(_version, text))
    if table := _rows.search(text):
        take_rows(read, [found[0] for line in table[1].splitlines() if (found := _to_standard.match(line))])
        _take_settings(read, text)
    elif columns := _columns_of(text.splitlines()):
        rows, settings = columns
        take_rows(read, rows)
        read["nozzle"], read["bed"] = (range_of(each) for each in settings)
    else:
        return None
    keep_printed(read, moulded=says_moulded(text))
    return read


def _columns_of(lines: list[str]) -> tuple[list[str], list[str]] | None:
    """PETG's table, written a column at a time: each property's row, its label, value and standard
    apart by " | ", and the two settings' values. ``None`` when the sheet has no such table."""
    if _settings_labels[0] not in lines:
        return None
    at = lines.index(_settings_labels[0]) + len(_settings_labels)
    end = next((index for index in range(at, len(lines)) if lines[index][:1].isdigit()), None)
    if end is None:
        return None
    labels = lines[at:end]
    count = len(labels)
    values = lines[end : end + count]
    standards = lines[end + count : end + 2 * count]
    settings = lines[end + 2 * count : end + 2 * count + len(_settings_labels)]
    if len(standards) < count or len(settings) < len(_settings_labels):
        return None
    rows = [" | ".join(cells) for cells in zip(labels, values, standards, strict=True)]
    return rows, settings


def _take_settings(read: Reading, text: str) -> None:
    """ABS's settings, each heading on a line above its value, and the fan and speed on one line."""

    def under(heading: str) -> Range | None:
        found = re.search(rf"^{heading}\n(.+)$", text, re.MULTILINE)
        return None if found is None else range_of(found[1])

    read["nozzle"] = under("DÜSENTEMPERATUR")
    read["bed"] = under("DRUCKBETT")
    advice = re.search(r"^Bauteilkühlung (.+?) Geschwindigkeit (.+)$", text, re.MULTILINE)
    if advice is not None:
        read["fan"] = range_of(advice[1])
        read["print_speed"] = range_of(advice[2])
