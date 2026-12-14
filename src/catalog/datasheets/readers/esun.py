"""Reads eSUN's technical data sheets.

eSUN has three templates, all tables of label, test method and value under headings such as
"Physical Properties":

- The older one (Version 4.0, and Version 1.0 of 2023 and 2024), with one table headed "testing
  method Typical value". It says its results "are obtained based on the injection molding spline
  test", so only its properties of the plastic itself, such as density, are kept.
- The newer one (from 2024), with a table per heading, "Physical Properties Testing Method Data".
  Its "Test Conditions of Mechanical Properties" say the mechanical results come from "standard
  samples printed by eSUN", and give the printer and settings. Only the "Mechanical Properties"
  table's results that depend on a test piece are kept; the "Thermal Properties" table's, such as
  heat distortion, are excluded, as the sheet does not say how those pieces were made.
- PLA-Metal's (December 2026), whose "Printing performance" table is "tested using eSUN's
  standard printed samples". Its "Basic physical properties" table gives other values for the same
  results, without saying how those pieces were made: they are excluded.

The text layer of the older template reads its tables column by column, so every template's tables
are rebuilt from where their text sits (catalog.datasheets.layout): a line is the pieces of text at
one height, and a row's quote lists them apart by " | ".

Most of eSUN's melt flow rows give no unit ("15 (220℃/10kg)"), so they are not read.
"""

import re
from collections.abc import Iterator
from itertools import takewhile

from catalog.datasheets.layout import Item
from catalog.datasheets.record import Measurement, Reading, Specimen, num, reading
from catalog.datasheets.results import NOT_EXACT, keep, leave_out, pass_over
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import MOULDED, keep_printed, says_moulded
from catalog.datasheets.text import normalize, range_of
from catalog.datasheets.vocabulary import needs_printed_specimen, term_of

#: Why a result that depends on its test piece is left out of a table the sheet does not say was printed.
_NOT_PRINTED = "it depends on its test piece, from a table the sheet does not say was printed"

#: A results table's heading, such as "Physical Properties" or "Printing performance".
_heading = re.compile(
    r"^((Physical|Mechanical|Thermal|Electrical|Chemical) Properties|Basic physical properties|Printing performance)$",
    re.IGNORECASE,
)
#: The tables whose pieces the sheet says were printed, when it says so.
_printed_tables = {"mechanical properties", "printing performance"}
#: Lines that end every table.
_table_end = re.compile(
    r"^(Recommended|Print(ing)? test condition|Test Conditions|Mechanical Properties Test Conditions"
    r"|Printing Tips|Notice|Precautions)",
    re.IGNORECASE,
)
#: Where the recommended settings start, and end.
_settings_start = re.compile(r"^Recommended printing parameters", re.IGNORECASE)
_settings_end = re.compile(r"test condition|^Mechanical Properties|^Printing (Tips|Precautions)|^Notice", re.IGNORECASE)
#: A setting's value, alone in its cell: "230- 270°C", "<250 mm/s", "45~60°C", "100%".
_setting_value = re.compile(r"[<>≤≥]?\s*\d+(\.\d+)?\s*([-~]\s*\d+(\.\d+)?)?\s*(°C|%|mm/s)?")
#: The note on how the mechanical results' test pieces were made.
_conditions = re.compile(r"^(Test Conditions of Mechanical Properties|Mechanical Properties Test Conditions)$")
_printed = re.compile(r"samples printed by eSUN|standard printed samples")

#: How far apart, in points, two pieces of text may sit and still be one line.
_line_slack = 4


def read_esun(text: str, items: list[Item]) -> Reading | None:
    """The sheet as read from the PDF, or ``None`` when it is not one of eSUN's templates."""
    lines = [line.strip() for line in normalize(text).split("\n")]
    if not _is_esun(text, lines):
        return None
    rebuilt = _lines_of(items)
    title = _title_of(items)
    if title is None or not _has_heading(rebuilt):
        return None
    specimen = _specimen_of(lines)
    read = reading(title, _version_of(rebuilt), specimen)
    _settings(read, rebuilt)
    _read_rows(read, rebuilt, specimen, text)
    keep_printed(read, moulded=says_moulded(text))
    return read


def _is_esun(text: str, lines: list[str]) -> bool:
    """Whether the sheet says it is a technical data sheet and names the maker's site, which may be
    written "www.esun3d. net"."""
    return any("Technical Data Sheet" in line for line in lines) and bool(re.search(r"esun3d\.\s?(com|net)", text))


def _has_heading(rebuilt: list[list[str]]) -> bool:
    return any(_heading.search(cells[0]) for cells in rebuilt)


def _version_of(rebuilt: list[list[str]]) -> str | None:
    """The first page's top line, "Nov.2021 Version 4.0", which some sheets draw in pieces: "JUN",
    ".2024", "Version 1", ".0". A later page may give another date."""
    top = re.sub(r" (?=\.)", "", " ".join(rebuilt[0])) if rebuilt else ""
    return top if re.fullmatch(r"[A-Za-z]+\.? ?\d{4} ?Version ?\d+(\.\d+)?", top) else None


def _read_rows(read: Reading, rebuilt: list[list[str]], specimen: Specimen | None, text: str) -> None:
    seen: set[str] = set()
    for table, cells in _table_rows(rebuilt):
        _take_row(read, cells, (table, specimen, text), seen)


def _table_rows(rebuilt: list[list[str]]) -> Iterator[tuple[str, list[str]]]:
    """Each result row of the tables, with its table's lowercased heading."""
    table = ""
    for cells in rebuilt:
        if _is_boundary(cells):
            table = _table_named(cells)
        elif _is_row(table, cells):
            yield table, cells


def _table_named(cells: list[str]) -> str:
    """The lowercased heading, if the line is one; else no table, for a line that ends one."""
    return cells[0].lower() if _heading.search(cells[0]) else ""


def _is_boundary(cells: list[str]) -> bool:
    return bool(_heading.search(cells[0]) or _table_end.search(cells[0]))


def _is_row(table: str, cells: list[str]) -> bool:
    """Whether the line is a row of a table; a row the maker left empty is its label alone."""
    return table != "" and len(cells) >= 2 and term_of(cells[0]) is not None


def _take_row(read: Reading, cells: list[str], where: tuple[str, Specimen | None, str], seen: set[str]) -> None:
    """Keeps a row's results, or leaves them out or lists them. ``where`` is the table it is in, the
    sheet's specimen and the sheet's text."""
    quote = " | ".join(cells)
    taken = read_row(" ".join(cells))
    if taken == "skip":
        return
    if _lacks_specimen(cells, where):
        leave_out(read, quote, _why_left_out(where[2]))
    elif taken is None:
        pass_over(read, quote, NOT_EXACT)
    else:
        _keep_all(read, taken, quote, seen)


def _lacks_specimen(cells: list[str], where: tuple[str, Specimen | None, str]) -> bool:
    """Whether a result that depends on its test piece is in a table the sheet does not say was
    printed."""
    table, specimen, _ = where
    return needs_printed_specimen(_property_of(cells)) and (specimen is None or table not in _printed_tables)


def _property_of(cells: list[str]) -> str:
    named = term_of(cells[0])
    return "" if named is None or named.term.property is None else named.term.property


def _why_left_out(text: str) -> str:
    return MOULDED if says_moulded(text) else _NOT_PRINTED


def _keep_all(read: Reading, taken: list[Measurement], quote: str, seen: set[str]) -> None:
    for result in taken:
        keep(read, {**result, "source_quote": quote}, seen)


def _title_of(items: list[Item]) -> str | None:
    """The product's name: the largest text on the first page, with any as large beside it, as
    "PLA-Silk" and "Magic"."""
    first = [item for item in items if item["page"] == 1]
    if not first:
        return None
    largest = max(first, key=lambda item: item["h"])
    beside = [item for item in first if item["h"] >= largest["h"] * 0.9 and abs(item["y"] - largest["y"]) < 2]
    return " ".join(normalize(item["text"]) for item in sorted(beside, key=lambda item: item["x"]))


def _lines_of(items: list[Item]) -> list[list[str]]:
    """Each line of every page, as its pieces of text from left to right."""
    lines: list[list[str]] = []
    for page in sorted({item["page"] for item in items}):
        groups: list[list[Item]] = []
        for item in sorted((item for item in items if item["page"] == page), key=lambda item: -item["y"]):
            if groups and groups[-1][0]["y"] - item["y"] <= _line_slack:
                groups[-1].append(item)
            else:
                groups.append([item])
        lines.extend(
            [normalize(item["text"]) for item in sorted(group, key=lambda item: item["x"])] for group in groups
        )
    return lines


def _specimen_of(lines: list[str]) -> Specimen | None:
    """The test conditions of the mechanical results, from their heading to "*Based on …", when they
    say the pieces were printed."""
    at = next((index for index, line in enumerate(lines) if _conditions.match(line)), -1)
    if at < 0:
        return None
    end = next((index for index, line in enumerate(lines) if index > at and line.startswith("*Based on")), -1)
    if end < 0:
        return None
    note = [line for line in lines[at : end + 1] if line != ""]
    if not any(_printed.search(line) for line in note):
        return None
    return {"process": "printed", "source_quote": "; ".join(note)}


#: The reading each setting fills, by the labels the sheets give it.
_setting_labels = (
    ("nozzle", ("nozzle temperature", "extruder temperature")),
    ("bed", ("build platform temperature", "bed temperature")),
    ("fan", ("fan speed", "fan size")),
    ("print_speed", ("printing speed",)),
)


def _settings(read: Reading, lines: list[list[str]]) -> None:
    """The recommended settings. A value split over several pieces of text is not read."""
    found = _found_settings(lines)
    for key, labels in _setting_labels:
        written = _labelled(found, labels)
        read[key] = None if written is None else range_of(written)  # type: ignore[literal-required]
    _read_min_nozzle(read, found)
    _read_drying(read, found)


def _read_min_nozzle(read: Reading, found: dict[str, str]) -> None:
    sizes = found.get("nozzle size")
    if sizes is not None and re.fullmatch(r"\d+(\.\d+)?(\s*,\s*\d+(\.\d+)?)*\s*mm", sizes):
        read["min_nozzle"] = num(min(float(size) for size in re.findall(r"\d+(?:\.\d+)?", sizes)))


def _read_drying(read: Reading, found: dict[str, str]) -> None:
    drying = next((found[label] for label in ("drying preparation", "drying conditions") if label in found), None)
    temperature = None if drying is None else re.match(r"(\d+(?:\.\d+)?)\s*°C", drying)
    if temperature is not None:
        read["drying"] = {"temperature": num(float(temperature[1])), "hours": None}


def _found_settings(lines: list[list[str]]) -> dict[str, str]:
    """Each two-cell line of the settings table, by its lowercased label."""
    found: dict[str, str] = {}
    for cells in _settings_cells(lines):
        if len(cells) == 2:
            found.setdefault(cells[0].lower(), cells[1])
    return found


def _settings_cells(lines: list[list[str]]) -> list[list[str]]:
    """The lines after the settings' heading, up to the line that ends them. The heading may be drawn
    in pieces: "Recommended", "printing parameters"."""
    start = next((at for at, cells in enumerate(lines) if _is_settings_start(cells)), None)
    if start is None:
        return []
    rest = (cells for cells in lines[start + 1 :] if not _is_settings_start(cells))
    return list(takewhile(lambda cells: not _settings_end.search(cells[0]), rest))


def _is_settings_start(cells: list[str]) -> bool:
    return bool(_settings_start.match(" ".join(cells)))


def _labelled(found: dict[str, str], labels: tuple[str, ...]) -> str | None:
    """The first of ``labels`` the table has, when its value is alone in its cell."""
    written = next((found[label] for label in labels if label in found), None)
    return written if written is not None and _setting_value.fullmatch(written) else None
