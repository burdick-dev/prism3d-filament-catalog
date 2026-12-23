"""Reads Polymaker's Panchroma™ data sheet (V2), one sheet for the whole Panchroma line.

"P R O D U C T D AT A S HE E T", the version ("V2.1"), and a "D A T A T A B L E" with a column of
values per finish: "B A S I C", "C OP E", "M A T T E", "S A T I N", "S I L K" and "O T H E R S",
headed on the "C O L OR R AN G E" line. A row gives one value per column, or one value for every
column, as the printing temperature does. The text layer reads the table column by column, so it is
rebuilt from where its text sits (catalog.datasheets.layout), and a row's quote lists its cells
apart by " | ". "H O W T O M A K E S P E C I M EN S" lists how the test pieces were printed.

The sheet is read into one reading per column (``Columns``); which column is a filament's, its name
says (catalog.datasheets.sheet.column_for).
"""

import re

from catalog.datasheets.layout import Item
from catalog.datasheets.readers.polymaker import setting_range
from catalog.datasheets.record import Columns, Reading, Specimen, num, reading
from catalog.datasheets.results import keep, not_read, pass_over
from catalog.datasheets.rows import read_row
from catalog.datasheets.specimens import keep_printed
from catalog.datasheets.text import normalize

#: The product line, as filament names give it.
PRODUCT = "Panchroma"
#: The column for the plain product, "Panchroma PLA".
PLAIN = "basic"
#: The line's material: Panchroma is Polymaker's PLA line, so "Panchroma PLA" is its plain product.
MATERIAL = "PLA"
#: CoPE is a co-polyester, which the Open Filament Database files as PET.
MATERIALS = {"cope": "PET"}
#: The products the sheet's "Others" column holds, as Polymaker's wiki lists them for its "Panchroma™
#: Others" printer profile: "all other unique Panchroma™ PLA options - including Starlight, Galaxy,
#: Translucent, Neon, Luminous, Celestial, Metallic, Glow, UV Shift, and others"
#: (https://wiki.polymaker.com/polymaker-products/printer-profiles/legacy-profiles-by-material/pla/panchroma-tm-others).
#: Marble and Dual Special are Panchroma PLA products of their own on the wiki with no column or
#: profile, so they are among its "others".
#: The wiki's Matte and Silk profiles hold their own Gradient products, so a plain "Gradient" is in
#: no column.
_others = ("starlight", "galaxy", "translucent", "neon", "luminous", "celestial", "metallic", "glow", "uv shift")
_unlisted = ("marble", "dual special")
OTHERS = dict.fromkeys((*_others, *_unlisted), "others")
#: Pieces of text this close in height are one line.
_line_slack = 3
#: How far right of a label a value starts, at least, in points.
_label_width = 150
#: The settings read, by their label.
_settings = {
    "Printing temperature (°C)": "nozzle",
    "Bed temperature (°C)": "bed",
    "Printing speed": "print_speed",
}
#: The rows whose one value every column shares. Any other row gives a value per column, and one
#: missing a value is not read: its values could not be told apart.
_shared = {"Printing temperature (°C)", "Bed temperature (°C)", "Recommended drying setting"}
#: Each column's name as a title: the sheet spells its letters out in capitals.
_titles = {"cope": "CoPE"}


def read_panchroma(text: str, items: list[Item]) -> Columns | None:
    """The sheet as read from the PDF, a reading per column, or ``None`` when it is not this sheet."""
    if not _is_panchroma(text, items):
        return None
    found = _header_of(sorted(items, key=lambda item: (-item["y"], item["x"])))
    if found is None:
        return None
    header, version = found
    # The table, its headings and how its pieces were made are all on the header's page.
    page = sorted((item for item in items if item["page"] == header["page"]), key=lambda item: (-item["y"], item["x"]))
    columns = _columns(page, header)
    rows = [(label, values, _cells(label, values, columns)) for label, values in _rows(page, header)]
    if PLAIN not in columns or not rows:
        return None
    specimen = _specimen_of(page)
    readings = {name: _read_column(name, rows, version, specimen) for name in columns}
    return Columns(PRODUCT, PLAIN, MATERIAL, readings, OTHERS, MATERIALS)


def _is_panchroma(text: str, items: list[Item]) -> bool:
    """Whether the sheet is Polymaker's, naming Panchroma's site."""
    return "Polymaker" in text and any(_letters(item["text"]) == "WWW.PANCHROMA3D.COM" for item in items)


def _header_of(page: list[Item]) -> tuple[Item, str] | None:
    """The data table's header, "C O L OR R AN G E", and the sheet's version, when it has both."""
    header = next((item for item in page if _letters(item["text"]) == "COLORRANGE"), None)
    version = next((item["text"] for item in page if re.fullmatch(r"V\d+(\.\d+)+", item["text"])), None)
    return None if header is None or version is None else (header, version)


def _letters(text: str) -> str:
    """A title's letters without the spaces the sheet sets between them."""
    return re.sub(r"\s+", "", text)


def _columns(page: list[Item], header: Item) -> dict[str, float]:
    """Each column's name, in lower case, and where its heading starts."""
    return {
        _letters(item["text"]).lower(): item["x"]
        for item in page
        if abs(item["y"] - header["y"]) < _line_slack and item["x"] > header["x"] + _label_width
    }


def _rows(page: list[Item], header: Item) -> list[tuple[list[str], list[Item]]]:
    """The table's rows below its header, down to its footnotes: each its label's lines and its values.
    A label's line with no value beside it continues the label above, as "(kJ/m²)"."""
    body = _body_of(page, header)
    rows: list[tuple[list[str], list[Item]]] = []
    for label in (item for item in body if abs(item["x"] - header["x"]) <= 10):
        values = _beside(body, label)
        if values:
            rows.append(([normalize(label["text"])], values))
        elif rows:
            rows[-1][0].append(normalize(label["text"]))
    return rows


def _body_of(page: list[Item], header: Item) -> list[Item]:
    """The text below the table's header, down to its first footnote, "1. Testing method …"."""
    end = next((item for item in page if item["y"] < header["y"] and re.match(r"^\d\. ", item["text"])), None)
    return [item for item in page if item["y"] < header["y"] - 1 and (end is None or item["y"] > end["y"] + 1)]


def _beside(body: list[Item], label: Item) -> list[Item]:
    """The values on a label's line, right of the label."""
    return [
        item for item in body if abs(item["y"] - label["y"]) < _line_slack and item["x"] > label["x"] + _label_width
    ]


def _cells(label: list[str], values: list[Item], columns: dict[str, float]) -> dict[str, Item] | None:
    """Each column's value in a row, or ``None`` when they cannot be told apart.

    A shared row's one value is every column's. Otherwise the row must give one value per column:
    they go to the columns from left to right, and each must be the value nearest its column's heading.
    """
    if len(values) == 1:
        # Even beside a lone column: a lone value off a shared row may be any column's.
        return dict.fromkeys(columns, values[0]) if label[0] in _shared else None
    if len(values) != len(columns):
        return None
    ordered = sorted(values, key=lambda item: item["x"])
    cells = dict(zip(sorted(columns, key=lambda name: columns[name]), ordered, strict=True))
    nearest = all(min(values, key=lambda item: abs(item["x"] - columns[name])) is cells[name] for name in cells)
    return cells if nearest else None


def _read_column(
    name: str,
    rows: list[tuple[list[str], list[Item], dict[str, Item] | None]],
    version: str,
    specimen: Specimen | None,
) -> Reading:
    read = reading(f"{PRODUCT} {_titles.get(name, name.capitalize())}", version, specimen)
    seen: set[str] = set()
    for label, values, cells in rows:
        if cells is None:
            pass_over(
                read,
                " | ".join([*label, *(item["text"] for item in values)]),
                "its cells are not the table's columns",
            )
            continue
        _take(read, label, normalize(cells[name]["text"]), seen)
    keep_printed(read)
    return read


def _take(read: Reading, label: list[str], value: str, seen: set[str]) -> None:
    """One row's value in a column: a setting, or a result."""
    key = _settings.get(label[0])
    if key is not None:
        read[key] = setting_range(value)  # type: ignore[literal-required]
        return
    if label[0] == "Recommended drying setting":
        _drying(read, value)
        return
    quote = " | ".join([*label, value])
    taken = read_row(" ".join([*label, value]))
    if taken == "skip":
        return
    if taken is None:
        not_read(read, quote)
        return
    for result in taken:
        keep(read, {**result, "source_quote": quote}, seen)


def _drying(read: Reading, value: str) -> None:
    """The drying setting, "55°C for 6h"."""
    drying = re.fullmatch(r"(\d+(?:\.\d+)?)\s*°C\s*for\s*(\d+(?:\.\d+)?)\s*h", value, re.IGNORECASE)
    if drying:
        read["drying"] = {"temperature": num(float(drying[1])), "hours": num(float(drying[2]))}


def _specimen_of(page: list[Item]) -> Specimen | None:
    """The list under "HOW TO MAKE SPECIMENS", a label and its value two to a line, down to the
    drawings of the test pieces, when it gives the pieces' printing temperature."""
    heading = next((item for item in page if _letters(item["text"]) == "HOWTOMAKESPECIMENS"), None)
    if heading is None:
        return None
    listed = _listed(_lines([item for item in page if item["y"] < heading["y"] - 1]))
    if not any(line.startswith("Printing temperature |") for line in listed):
        return None
    return {"process": "printed", "source_quote": "; ".join([heading["text"], *listed])}


def _lines(items: list[Item]) -> list[list[str]]:
    """``items``, from the top, as lines of text, each its cells from left to right."""
    lines: list[list[Item]] = []
    for item in items:
        if lines and abs(lines[-1][0]["y"] - item["y"]) < _line_slack:
            lines[-1].append(item)
        else:
            lines.append([item])
    return [[normalize(item["text"]) for item in sorted(line, key=lambda item: item["x"])] for line in lines]


def _listed(lines: list[list[str]]) -> list[str]:
    """The list's lines, each its cells apart by " | ", down to the drawings' titles in capitals,
    "TENSILE TESTING SPECIMEN"."""
    listed: list[str] = []
    for cells in lines:
        if any(re.fullmatch(r"[A-Z]+(?: [A-Z]+)+", cell) for cell in cells):
            break
        listed.append(" | ".join(cells))
    return listed
