"""The record each data sheet becomes.

Prism3D reads these from the published ``datasheets.json``; schema/record.schema.json describes the
same shape. Records are plain dicts, so they go to JSON with their keys in this order.
"""

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal, NamedTuple, NotRequired, TypedDict

Direction = Literal["XY", "Z"]

#: How a result's test pieces were made, as its sheet says: ``printed``, injection ``moulded``, or
#: printed and then ``annealed``.
Made = Literal["printed", "moulded", "annealed"]

#: A conditioning that says a piece was annealed, and one that says it was not: "not annealed",
#: "non-annealed", "unannealed", "no annealing", "without annealing".
_annealed = re.compile(r"anneal", re.IGNORECASE)
_not_annealed = re.compile(r"\b(?:not|non|un|no|without)[\s-]*anneal", re.IGNORECASE)


def were_annealed(conditioning: str | None) -> bool:
    """Whether what the Open Filament Database says was done to test pieces before the test is annealing."""
    said = conditioning or ""
    return bool(_annealed.search(said)) and not _not_annealed.search(said)


#: Properties of the plastic itself, measured on pellets or a melt, not on a test piece. Every other
#: result depends on how its test piece was made.
MATERIAL_PROPERTIES = frozenset(
    {
        "density",
        "melt_flow_rate",
        "glass_transition",
        "crystallization_temperature",
        "melting_temperature",
        "water_absorption",
    }
)

#: Why a value was held back: it ``failed_check`` (catalog.datasheets.checks), its reader ``doubted``
#: the sheet's statement it depends on, or it was ``excluded_by_rule``, such as a repeat, or one that
#: is not one exact result.
Kind = Literal["failed_check", "doubted", "excluded_by_rule"]


class Range(TypedDict):
    """The lowest and highest of a setting. Either end can be missing, as in "< 300 mm/s"."""

    min: float | None
    max: float | None


class Measurement(TypedDict):
    """One test result, in the Open Filament Database's own vocabulary so it can go upstream."""

    #: Such as ``tensile_strength`` or ``heat_deflection_18``.
    property: str
    #: ``XY`` or ``Z`` for a printed part; ``None`` when the sheet does not say.
    direction: Direction | None
    #: ``None`` for a range or a bound, which ``low`` and ``high`` give.
    value: float | None
    plus_minus: float | None
    #: Such as ``MPa``, ``°C``, ``kJ/m2``, ``%`` or ``g/10 min``.
    unit: str
    #: The test method as the sheet names it, such as ``ISO 527, GB/T 1040``.
    standard: str | None
    #: How the specimens were kept before testing, such as ``dry``, when the sheet says.
    conditioning: str | None
    #: The sheet's row this came from, as extracted, for review.
    source_quote: str
    #: The lowest and highest the sheet gives instead of one value: both for a range, as "55-60 °C",
    #: one for a bound, as "< 0.3 %" or "> 124.8 kJ/m²". Missing from a result read before ranges were.
    low: NotRequired[float | None]
    high: NotRequired[float | None]
    #: Whether the sheet gives the value as approximate, as "~160 °C".
    approximate: NotRequired[bool]
    #: How its test pieces were made (:data:`Made`), for a result that depends on them; ``None`` when
    #: the sheet does not say, or the result does not depend on them. Missing from a result read
    #: before results from pieces not printed were kept, all of which were printed.
    made: NotRequired[Made | None]


class HeldBack(TypedDict):
    """One value the sheet states that the catalog held back, and why: published as errata.

    The property, direction, value and unit are the row's, when the shared row reader can take them
    apart; ``None`` when it cannot, as in "> 650%".
    """

    #: Such as ``tensile_strength``, or a setting's name, such as ``nozzle``.
    property: str | None
    direction: Direction | None
    value: float | None
    plus_minus: float | None
    unit: str | None
    #: The sheet's row, word for word, as a result's ``source_quote``; ``None`` for a setting, which
    #: keeps no quote.
    source_quote: str | None
    reason: str
    kind: Kind


class Sheet(TypedDict):
    """The sheet a record was read from."""

    url: str
    #: The product the sheet names, such as ``PLA Basic``.
    title: str
    #: The sheet's own version, such as ``V3.0``, when it has one.
    version: str | None
    #: Of the file as downloaded, so a later run can tell whether it changed.
    sha256: str
    #: ``YYYY-MM-DD``.
    retrieved: str


class Specimen(TypedDict):
    """The sheet's word that its test pieces were printed, in its own words."""

    process: Literal["printed"]
    source_quote: str


class Drying(TypedDict):
    temperature: float | None
    hours: float | None


class Reading(TypedDict):
    """What a reader takes from a sheet's text; the scraper adds where it came from."""

    title: str
    version: str | None
    #: g/cm³.
    density: float | None
    #: °C.
    nozzle: Range | None
    bed: Range | None
    chamber: Range | None
    drying: Drying | None
    #: Part-cooling fan, percent.
    fan: Range | None
    #: mm/s.
    print_speed: Range | None
    #: The smallest nozzle the sheet lists, millimeters.
    min_nozzle: float | None
    #: What the sheet says the filament is made of, as a material where it names one: ``HIPS`` for
    #: Bambu Lab's Support for ABS. ``None`` when it does not say (catalog.datasheets.composition).
    made_of: str | None
    #: ``None`` when the sheet does not say its test pieces were printed.
    specimen: Specimen | None
    measurements: list[Measurement]
    #: Rows that look like results but were not taken, such as "> 650%", or values held back by the
    #: checks, with why.
    unparsed: list[str]
    #: Rows left out on purpose by a rule, such as Prusament's Vertical xz column, or results whose
    #: sheet's word that its pieces were printed its reader doubts.
    excluded: list[str]
    #: Every value held back, under ``unparsed`` or ``excluded`` or as a setting the checks dropped,
    #: one per value, with why.
    held_back: list[HeldBack]


class DatasheetRecord(TypedDict):
    """Everything one maker's data sheet says about one filament: a reading, and whose it is."""

    #: The Open Filament Database filament this sheet is for.
    filament: str
    brand: str
    name: str
    sheet: Sheet
    density: float | None
    nozzle: Range | None
    bed: Range | None
    chamber: Range | None
    drying: Drying | None
    fan: Range | None
    print_speed: Range | None
    min_nozzle: float | None
    #: Missing from a record read before what a filament is made of was read.
    made_of: NotRequired[str | None]
    specimen: Specimen | None
    measurements: list[Measurement]
    unparsed: list[str]
    excluded: list[str]
    #: Missing from a record read before held-back values were kept.
    held_back: NotRequired[list[HeldBack]]


class Columns(NamedTuple):
    """A sheet for a product line, read into a reading per column: Panchroma's one sheet gives a
    column of values per finish. Which column is a filament's, its name says
    (catalog.datasheets.sheet.column_for)."""

    #: The product line, as the filaments' names give it: "Panchroma".
    product: str
    #: The column for the plain product, which no word of a name picks: "basic"; ``None`` when no
    #: column is, as for a product sold only as "Version A" and "Version B".
    plain: str | None
    #: The line's material, which a plain product's name may give: "PLA", as in "Panchroma PLA".
    material: str
    #: Each column's reading, by the column's name in lower case: "matte".
    readings: dict[str, Reading]
    #: Products the maker puts in a column whose name theirs does not hold, by the words naming them:
    #: Polymaker's "Others" holds "Glow" and "Neon".
    members: Mapping[str, str] = MappingProxyType({})
    #: The material of each column whose own is not the line's: Panchroma's CoPE is no PLA.
    materials: Mapping[str, str] = MappingProxyType({})


def reading(title: str, version: str | None, specimen: Specimen | None = None) -> Reading:
    """An empty reading of a sheet, to fill in."""
    return {
        "title": title,
        "version": version,
        "density": None,
        "nozzle": None,
        "bed": None,
        "chamber": None,
        "drying": None,
        "fan": None,
        "print_speed": None,
        "min_nozzle": None,
        "made_of": None,
        "specimen": specimen,
        "measurements": [],
        "unparsed": [],
        "excluded": [],
        "held_back": [],
    }


def as_record(
    read: Reading, filament: str, brand: str, name: str, url: str, sha256: str, retrieved: str
) -> DatasheetRecord:
    """A reading as the record of the filament it is for, with the sheet it came from."""
    return {
        "filament": filament,
        "brand": brand,
        "name": name,
        "sheet": {
            "url": url,
            "title": read["title"],
            "version": read["version"],
            "sha256": sha256,
            "retrieved": retrieved,
        },
        "density": read["density"],
        "nozzle": read["nozzle"],
        "bed": read["bed"],
        "chamber": read["chamber"],
        "drying": read["drying"],
        "fan": read["fan"],
        "print_speed": read["print_speed"],
        "min_nozzle": read["min_nozzle"],
        "made_of": read["made_of"],
        "specimen": read["specimen"],
        "measurements": read["measurements"],
        "unparsed": read["unparsed"],
        "excluded": read["excluded"],
        "held_back": read["held_back"],
    }


def held(result: Measurement, reason: str, kind: Kind) -> HeldBack:
    """A result read whole, held back for ``reason``."""
    return {
        "property": result["property"],
        "direction": result["direction"],
        "value": result["value"],
        "plus_minus": result["plus_minus"],
        "unit": result["unit"],
        "source_quote": result["source_quote"],
        "reason": reason,
        "kind": kind,
    }


def num(value: float) -> float:
    """A number as JavaScript writes it to JSON: 1.0 as 1, so records read the same either way."""
    return int(value) if value == int(value) else value
