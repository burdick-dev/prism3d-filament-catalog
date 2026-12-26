"""The Open Filament Database snapshot (``all.json``, MIT), as typed records: only the fields the
catalog reads, each with the type the database publishes it in. Other fields are let through and
not read.
"""

from typing import NotRequired, TypedDict

from catalog.feeds.shape import check
from catalog.sources import OFDB


class Brand(TypedDict):
    id: str
    name: NotRequired[str | None]


class Store(TypedDict):
    id: str
    name: str


class PurchaseLink(TypedDict):
    store_id: NotRequired[str | None]
    size_id: str
    url: str


class ColorStandards(TypedDict):
    ral: NotRequired[str | None]
    pantone: NotRequired[str | None]


class Variant(TypedDict):
    """A color of a filament."""

    id: str
    filament_id: NotRequired[str | None]
    name: NotRequired[str | None]
    discontinued: NotRequired[bool | None]
    color_hex: NotRequired[str | None]
    color_hexes: NotRequired[list[str] | None]
    transmission_distance: NotRequired[float | None]
    color_standards: NotRequired[ColorStandards | None]
    #: Each trait, such as ``silk``, and whether the color has it.
    traits: NotRequired[dict[str, bool] | None]


class Size(TypedDict):
    """A way a color is sold."""

    id: str
    variant_id: NotRequired[str | None]
    filament_weight: NotRequired[float | None]
    diameter: NotRequired[float | None]
    spool_refill: NotRequired[bool | None]
    container_material: NotRequired[str | None]
    container_outer_diameter: NotRequired[float | None]
    container_width: NotRequired[float | None]
    container_hole_diameter: NotRequired[float | None]
    empty_spool_weight: NotRequired[float | None]
    gtin: NotRequired[str | None]
    ean: NotRequired[str | None]
    article_number: NotRequired[str | None]


class Specimen(TypedDict):
    process: NotRequired[str | None]
    #: Such as "annealed and dried at 80 °C for 12 h", or "not annealed".
    conditioning: NotRequired[str | None]


class Result(TypedDict):
    """One of a filament's ``mechanical`` test results."""

    property: str
    direction: NotRequired[str | None]
    value: float
    plus_minus: NotRequired[float | None]
    unit: str
    standard: NotRequired[str | None]
    specimen: NotRequired[Specimen | None]
    #: The row of the sheet it was copied from.
    source_quote: NotRequired[str | None]


class Filament(TypedDict):
    id: str
    brand_id: NotRequired[str | None]
    name: NotRequired[str | None]
    material: NotRequired[str | None]
    discontinued: NotRequired[bool | None]
    min_print_temperature: NotRequired[float | None]
    max_print_temperature: NotRequired[float | None]
    min_bed_temperature: NotRequired[float | None]
    max_bed_temperature: NotRequired[float | None]
    chamber_temperature: NotRequired[float | None]
    min_chamber_temperature: NotRequired[float | None]
    max_chamber_temperature: NotRequired[float | None]
    dry_temperature: NotRequired[float | None]
    dry_time: NotRequired[float | None]
    min_fan_speed: NotRequired[float | None]
    max_fan_speed: NotRequired[float | None]
    max_volumetric_speed: NotRequired[float | None]
    min_print_speed: NotRequired[float | None]
    max_print_speed: NotRequired[float | None]
    enclosure: NotRequired[str | None]
    min_nozzle_diameter: NotRequired[float | None]
    density: NotRequired[float | None]
    diameter_tolerance: NotRequired[float | None]
    shore_hardness_a: NotRequired[float | None]
    shore_hardness_d: NotRequired[float | None]
    data_sheet_url: NotRequired[str | None]
    safety_sheet_url: NotRequired[str | None]
    mechanical: NotRequired[list[Result] | None]


class Snapshot(TypedDict):
    """``all.json``. A list it lacks is empty: a snapshot given as a file is used whatever it holds."""

    brands: NotRequired[list[Brand] | None]
    stores: NotRequired[list[Store] | None]
    purchase_links: NotRequired[list[PurchaseLink] | None]
    variants: NotRequired[list[Variant] | None]
    sizes: NotRequired[list[Size] | None]
    filaments: NotRequired[list[Filament] | None]


def decode(raw: object) -> Snapshot:
    """``raw``, as fetched or read from a file, checked to be an Open Filament Database snapshot."""
    return check(OFDB, raw, Snapshot)
