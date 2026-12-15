"""OpenPrintTag read as a list of offers: one color, with what that source knows about it and its
filament, ready to merge (ADR 0016). The snapshot comes checked (catalog.feeds.openprinttag).
"""

from dataclasses import dataclass, field

from catalog.feeds import openprinttag as tag_feed
from catalog.merge import matching, supports
from catalog.merge.ids import id
from catalog.merge.matching import Words
from catalog.merge.model import Drying, Hardness, Range, Size
from catalog.sources import OPENPRINTTAG


@dataclass
class Facts:
    """What an offer knows about the filament."""

    density: float | None = None
    diameter_tolerance: float | None = None
    nozzle: Range | None = None
    bed: Range | None = None
    chamber: Range | None = None
    drying: Drying | None = None
    shore_hardness: Hardness | None = None


@dataclass
class Shade:
    """What an offer knows about the color, besides its hex."""

    hexes: list[str] = field(default_factory=list)
    transmission_distance: float | None = None
    lab: tuple[float, float, float] | None = None
    ral: str | None = None
    pantone: str | None = None
    traits: list[str] = field(default_factory=list)


@dataclass
class Offer:
    """One color as another source has it."""

    source: str
    #: The id a color added from this offer gets.
    id: str
    #: The id it gets instead when ``id`` already names another color: the one made from the
    #: source's own key, as ``id`` is when the source gives none.
    fallback_id: str
    brand: str
    material: str
    #: The name a filament added for this offer gets, such as ``PLA Matte``.
    product: str
    #: The color's name. It can repeat words of the product's name; those are left out when the
    #: color is added to a filament that has them.
    name: str
    #: The material, product and color names' words, without the brand's.
    words: Words
    hex: str | None
    filament: Facts
    color: Shade
    sizes: list[Size]


def _code(value: object) -> str | None:
    """A code YAML may have read as a number, such as a GTIN without quotes, kept as text."""
    if value is None or isinstance(value, bool):
        return None
    return str(value)


def _number(value: object) -> float | None:
    return value if isinstance(value, int | float) and not isinstance(value, bool) else None


def openprinttag_offers(database: tag_feed.Snapshot) -> list[Offer]:
    """Every filament material in the OpenPrintTag database, each one color of one product."""
    brands = _brand_names(database)
    packages = _packages_by_material(database)
    return [
        _openprinttag_offer(material, brands.get(material["brand"]["slug"], material["brand"]["slug"]), packages)
        for material in database.get("materials") or []
        if material.get("class") == "FFF"
    ]


def _brand_names(database: tag_feed.Snapshot) -> dict[str, str]:
    """Each brand's name by its slug; the slug itself where the brand has no name."""
    return {brand["slug"]: brand.get("name") or brand["slug"] for brand in database.get("brands") or []}


def _packages_by_material(database: tag_feed.Snapshot) -> dict[str, list[tag_feed.Package]]:
    """The packages each material is sold in, by the material's slug."""
    packages: dict[str, list[tag_feed.Package]] = {}
    for package in database.get("packages") or []:
        material = (package.get("material") or {}).get("slug")
        if material is not None:
            packages.setdefault(material, []).append(package)
    return packages


def _openprinttag_offer(material: tag_feed.Material, brand: str, packages: dict[str, list[tag_feed.Package]]) -> Offer:
    named = material.get("name") or ""
    kind = supports.material_of(named, material.get("type") or material.get("abbreviation") or "")
    primary = material.get("primary_color") or {}
    sold = packages.get(material["slug"], [])
    facts = _openprinttag_facts(material.get("properties") or {})
    facts.diameter_tolerance = _tolerance(sold)
    hex = _rgba(primary)
    fallback = id(f"openprinttag:{material['slug']}")
    return Offer(
        source=OPENPRINTTAG,
        id=material.get("uuid") or fallback,
        fallback_id=fallback,
        brand=brand,
        material=kind,
        product=supports.product_of(named, kind),
        name=named,
        words=matching.words([kind, named], brand),
        hex=hex,
        filament=facts,
        color=_shade(material, primary, hex),
        sizes=_sizes(sold),
    )


def _tolerance(sold: list[tag_feed.Package]) -> float | None:
    """The diameter tolerance of the first package that gives one."""
    return next(
        (
            tolerance
            for package in sold
            if (tolerance := _number(package.get("filament_diameter_tolerance"))) is not None
        ),
        None,
    )


def _shade(material: tag_feed.Material, primary: tag_feed.Color, hex: str | None) -> Shade:
    """What a material knows about its color besides its hex: its other colors, its Lab, RAL and tags."""
    lab = primary.get("color_lab")
    return Shade(
        hexes=_hexes(hex, material.get("secondary_colors") or []),
        lab=(lab[0], lab[1], lab[2]) if isinstance(lab, list) and len(lab) == 3 else None,
        ral=primary.get("color_ral"),
        traits=list(material.get("tags") or []),
    )


def _sizes(sold: list[tag_feed.Package]) -> list[Size]:
    """A size for each package with a weight and a diameter, with the codes it is sold under."""
    sizes: list[Size] = []
    for package in sold:
        weight, diameter = _number(package.get("nominal_netto_full_weight")), _number(package.get("filament_diameter"))
        if weight is None or diameter is None:
            continue
        size = Size(weight, diameter, False)
        size.offer(OPENPRINTTAG, None, _code(package.get("gtin")), _code(package.get("brand_specific_id")), None)
        sizes.append(size)
    return sizes


def _hexes(primary: str | None, secondary: list[tag_feed.Color]) -> list[str]:
    """A multicolor filament lists every color, the primary first; a single color lists none."""
    hexes = [found for color in secondary if (found := _rgba(color)) is not None]
    if hexes and primary is not None:
        hexes.insert(0, primary)
    return hexes


def _rgba(color: tag_feed.Color) -> str | None:
    rgba = color.get("color_rgba")
    return matching.hex(rgba) if isinstance(rgba, str) else None


def _openprinttag_facts(properties: tag_feed.Properties) -> Facts:
    minutes = properties.get("drying_time")
    return Facts(
        density=properties.get("density"),
        nozzle=Range.of(properties.get("min_print_temperature"), properties.get("max_print_temperature")),
        bed=Range.of(properties.get("min_bed_temperature"), properties.get("max_bed_temperature")),
        chamber=Range.of(
            _first(properties.get("min_chamber_temperature"), properties.get("chamber_temperature")),
            _first(properties.get("max_chamber_temperature"), properties.get("chamber_temperature")),
        ),
        drying=Drying.of(properties.get("drying_temperature"), None if minutes is None else minutes / 60.0),
        shore_hardness=Hardness.of(properties.get("hardness_shore_a"), properties.get("hardness_shore_d")),
    )


def _first(*values: float | None) -> float | None:
    return next((value for value in values if value is not None), None)
