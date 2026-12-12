"""OpenPrintTag and FilamentColors.xyz each read as a list of offers: one color, with what that source
knows about it and its filament, ready to merge (ADR 0016). The snapshots come checked
(catalog.feeds.openprinttag, catalog.feeds.filamentcolors).
"""

from dataclasses import dataclass, field

from catalog.feeds import filamentcolors as swatch_feed
from catalog.feeds import openprinttag as tag_feed
from catalog.merge import matching
from catalog.merge.ids import id
from catalog.merge.matching import Words
from catalog.merge.model import Drying, Hardness, Measured, Range, Size
from catalog.sources import FILAMENTCOLORS, OPENPRINTTAG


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
    measured: Measured | None = None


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
    brands = {brand["slug"]: brand.get("name") or brand["slug"] for brand in database.get("brands") or []}
    packages: dict[str, list[tag_feed.Package]] = {}
    for package in database.get("packages") or []:
        material = (package.get("material") or {}).get("slug")
        if material is not None:
            packages.setdefault(material, []).append(package)
    return [
        _openprinttag_offer(material, brands.get(material["brand"]["slug"], material["brand"]["slug"]), packages)
        for material in database.get("materials") or []
        if material.get("class") == "FFF"
    ]


def _openprinttag_offer(material: tag_feed.Material, brand: str, packages: dict[str, list[tag_feed.Package]]) -> Offer:
    kind = material.get("type") or material.get("abbreviation") or ""
    primary = material.get("primary_color") or {}
    sold = packages.get(material["slug"], [])
    sizes: list[Size] = []
    for package in sold:
        weight, diameter = _number(package.get("nominal_netto_full_weight")), _number(package.get("filament_diameter"))
        if weight is None or diameter is None:
            continue
        size = Size(weight, diameter, False)
        size.offer(OPENPRINTTAG, None, _code(package.get("gtin")), _code(package.get("brand_specific_id")), None)
        sizes.append(size)
    facts = _openprinttag_facts(material.get("properties") or {})
    facts.diameter_tolerance = next(
        (
            tolerance
            for package in sold
            if (tolerance := _number(package.get("filament_diameter_tolerance"))) is not None
        ),
        None,
    )
    hex = _rgba(primary)
    # A multicolor filament lists every color, the primary first; a single color lists none.
    hexes = [found for color in material.get("secondary_colors") or [] if (found := _rgba(color)) is not None]
    if hexes and hex is not None:
        hexes.insert(0, hex)
    lab = primary.get("color_lab")
    fallback = id(f"openprinttag:{material['slug']}")
    return Offer(
        source=OPENPRINTTAG,
        id=material.get("uuid") or fallback,
        fallback_id=fallback,
        brand=brand,
        material=kind,
        product=kind,
        name=material.get("name") or "",
        words=matching.words([kind, material.get("name") or ""], brand),
        hex=hex,
        filament=facts,
        color=Shade(
            hexes=hexes,
            lab=(lab[0], lab[1], lab[2]) if isinstance(lab, list) and len(lab) == 3 else None,
            ral=primary.get("color_ral"),
            traits=list(material.get("tags") or []),
        ),
        sizes=sizes,
    )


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


def filamentcolors_offers(swatches: swatch_feed.Snapshot) -> list[Offer]:
    """Every published FilamentColors.xyz swatch, each a printed sample of one color."""
    offers: list[Offer] = []
    for swatch in swatches.get("swatches") or []:
        if swatch.get("published", True) is not True:
            continue
        brand = swatch["manufacturer"]["name"]
        product = swatch["filament_type"]["name"]
        raw = swatch.get("hex_color")
        hex = matching.hex(raw) if isinstance(raw, str) else None
        lab_l, lab_a, lab_b = swatch.get("lab_l"), swatch.get("lab_a"), swatch.get("lab_b")
        lab = None if lab_l is None or lab_a is None or lab_b is None else (lab_l, lab_a, lab_b)
        key = id(f"filamentcolors:{swatch['id']}")
        offers.append(
            Offer(
                source=FILAMENTCOLORS,
                id=key,
                fallback_id=key,
                brand=brand,
                material=product,
                product=product,
                name=swatch["color_name"],
                words=matching.words([product, swatch["color_name"]], brand),
                hex=hex,
                filament=Facts(),
                color=Shade(
                    lab=lab,
                    ral=(swatch.get("closest_ral_1") or {}).get("code"),
                    pantone=(swatch.get("closest_pms_1") or {}).get("code"),
                    measured=Measured(
                        hex=hex,
                        transmission_distance=swatch.get("td"),
                        front_photo=swatch.get("image_front"),
                        back_photo=swatch.get("image_back"),
                        url=f"https://filamentcolors.xyz/swatch/{swatch['id']}/",
                    ),
                ),
                sizes=[],
            )
        )
    return offers


def _first(*values: float | None) -> float | None:
    return next((value for value in values if value is not None), None)
