"""The Open Filament Database snapshot (``all.json``) gathered into one entry per filament: the base
the other sources are merged into (ADR 0016).

The snapshot comes checked (catalog.feeds.ofdb); only the fields the catalog keeps are read, so a
new field in the snapshot changes nothing.
"""

import re

from catalog.datasheets.record import MATERIAL_PROPERTIES
from catalog.feeds import ofdb as feed
from catalog.feeds.ofdb import Snapshot
from catalog.merge import matching, supports
from catalog.merge.model import (
    Brand,
    Color,
    Drying,
    Filament,
    Hardness,
    Measurement,
    Range,
    Size,
    Spool,
    StoreLink,
    add_size,
)
from catalog.sources import OFDB

#: The name a brand is shown by where the snapshot's differs from the maker's own, by its compared name.
NAMES = {"esun": "eSUN"}


#: A specimen's conditioning that says it was annealed, and one that says it was not: "not annealed",
#: "non-annealed", "unannealed", "no annealing", "without annealing".
_annealed = re.compile(r"anneal", re.IGNORECASE)
_not_annealed = re.compile(r"\b(?:not|non|un|no|without)[\s-]*anneal", re.IGNORECASE)

#: A row of a sheet that names its impact test Izod.
_izod = re.compile(r"\bizod\b", re.IGNORECASE)


def brands(snapshot: Snapshot) -> list[Brand]:
    """Every brand the snapshot lists, whether or not it has filaments."""
    found = []
    for brand in snapshot.get("brands") or []:
        name = brand.get("name") or brand["id"]
        found.append(Brand(brand["id"], NAMES.get(matching.brand_key(name), name), OFDB))
    return found


def filaments(snapshot: Snapshot) -> list[Filament]:
    """Every filament in the snapshot whose brand it also has. One whose brand is missing could not be shown."""
    by_brand = {brand.id: brand for brand in brands(snapshot)}
    links = _links_by_size(snapshot)
    variants: dict[str, list[feed.Variant]] = {}
    for variant in snapshot.get("variants") or []:
        variants.setdefault(variant.get("filament_id") or "", []).append(variant)
    sizes: dict[str, list[feed.Size]] = {}
    for size in snapshot.get("sizes") or []:
        sizes.setdefault(size.get("variant_id") or "", []).append(size)

    found: list[Filament] = []
    for source in snapshot.get("filaments") or []:
        brand_id = source.get("brand_id")
        brand = None if brand_id is None else by_brand.get(brand_id)
        if brand is None:
            continue
        name = source.get("name") or ""
        filament = Filament(source["id"], OFDB, brand, name, supports.material_of(name, source.get("material") or ""))
        filament.colors = [_color(variant, sizes, links) for variant in variants.get(source["id"], [])]
        filament.discontinued = bool(source.get("discontinued"))
        _print_settings(filament, source)
        _material(filament, source)
        found.append(filament)
    return found


def _links_by_size(snapshot: Snapshot) -> dict[str, list[StoreLink]]:
    """Each size's links to the stores that sell it, by the size's id. A link to a store the snapshot
    does not list is left out."""
    stores = {store["id"]: store["name"] for store in snapshot.get("stores") or []}
    links: dict[str, list[StoreLink]] = {}
    for link in snapshot.get("purchase_links") or []:
        store_id = link.get("store_id")
        store = None if store_id is None else stores.get(store_id)
        if store is not None:
            links.setdefault(link["size_id"], []).append(StoreLink(store, link["url"]))
    return links


def _print_settings(filament: Filament, source: feed.Filament) -> None:
    """How to print and dry it."""
    sources = filament.sources
    filament.nozzle = sources.fill(
        "nozzle",
        filament.nozzle,
        Range.of(source.get("min_print_temperature"), source.get("max_print_temperature")),
        OFDB,
    )
    filament.bed = sources.fill(
        "bed", filament.bed, Range.of(source.get("min_bed_temperature"), source.get("max_bed_temperature")), OFDB
    )
    chamber = Range.of(
        _first(source.get("min_chamber_temperature"), source.get("chamber_temperature")),
        _first(source.get("max_chamber_temperature"), source.get("chamber_temperature")),
    )
    filament.chamber = sources.fill("chamber", filament.chamber, chamber, OFDB)
    filament.drying = sources.fill(
        "drying", filament.drying, Drying.of(source.get("dry_temperature"), source.get("dry_time")), OFDB
    )
    filament.fan = sources.fill(
        "fan", filament.fan, Range.of(source.get("min_fan_speed"), source.get("max_fan_speed")), OFDB
    )
    filament.max_flow = sources.fill("max_flow", filament.max_flow, source.get("max_volumetric_speed"), OFDB)
    speed = Range.of(source.get("min_print_speed"), source.get("max_print_speed"))
    filament.print_speed = sources.fill("print_speed", filament.print_speed, speed, OFDB)
    filament.enclosure = sources.fill("enclosure", filament.enclosure, source.get("enclosure"), OFDB)
    filament.min_nozzle = sources.fill("min_nozzle", filament.min_nozzle, source.get("min_nozzle_diameter"), OFDB)


def _material(filament: Filament, source: feed.Filament) -> None:
    """What it is made of, its data and safety sheets, and its results from printed test pieces."""
    sources = filament.sources
    filament.density = sources.fill("density", filament.density, source.get("density"), OFDB)
    filament.diameter_tolerance = sources.fill(
        "diameter_tolerance", filament.diameter_tolerance, source.get("diameter_tolerance"), OFDB
    )
    hardness = Hardness.of(source.get("shore_hardness_a"), source.get("shore_hardness_d"))
    filament.shore_hardness = sources.fill("shore_hardness", filament.shore_hardness, hardness, OFDB)
    filament.data_sheet_url = sources.fill(
        "data_sheet_url", filament.data_sheet_url, source.get("data_sheet_url"), OFDB
    )
    filament.safety_sheet_url = sources.fill(
        "safety_sheet_url", filament.safety_sheet_url, source.get("safety_sheet_url"), OFDB
    )
    datasheet = [
        Measurement(
            property_of(result),
            None if result.get("direction") == "unknown" else result.get("direction"),
            result["value"],
            result.get("plus_minus"),
            result["unit"],
            result.get("standard"),
            OFDB,
            made=made(result),
        )
        for result in source.get("mechanical") or []
    ]
    filament.datasheet = sources.fill_list("datasheet", filament.datasheet, datasheet, OFDB)


def property_of(result: feed.Result) -> str:
    """The catalog's name for a result's property, so that the maker's own result for it takes its place.

    The database names a strength at yield otherwise, and has one property for an impact strength,
    Izod or Charpy. The row's label tells them apart, as it does for our readers: some sheets give a
    Charpy row an Izod standard, GB/T 1843."""
    name = result["property"]
    if name == "yield_strength":
        return "tensile_strength_yield"
    if name in ("impact_strength", "impact_strength_notched") and _izod.search(result.get("source_quote") or ""):
        return f"izod_{name}"
    return name


def made(result: feed.Result) -> str | None:
    """How a result's test pieces were made, as the database says: printed, moulded, or printed and
    annealed; ``None`` when it does not say, or for a property of the plastic itself, which no test
    piece changes."""
    if result["property"] in MATERIAL_PROPERTIES:
        return None
    specimen = result.get("specimen") or {}
    process = specimen.get("process")
    conditioning = specimen.get("conditioning") or ""
    if _annealed.search(conditioning) and not _not_annealed.search(conditioning):
        return "annealed"
    if process in ("injection_moulded", "injection_molded", "moulded", "molded"):
        return "moulded"
    return "printed" if process == "printed" else None


def _color(variant: feed.Variant, sizes: dict[str, list[feed.Size]], links: dict[str, list[StoreLink]]) -> Color:
    color = Color(variant["id"], OFDB, variant.get("name") or "")
    color.discontinued = bool(variant.get("discontinued"))
    color.sizes = _sizes(sizes.get(variant["id"], []), links)
    sources = color.sources
    hex = variant.get("color_hex")
    color.hex = sources.fill("hex", color.hex, matching.hex(hex) if isinstance(hex, str) else None, OFDB)
    hexes = [found for hex in variant.get("color_hexes") or [] if (found := matching.hex(hex)) is not None]
    color.hexes = sources.fill_list("hexes", color.hexes, hexes, OFDB)
    color.transmission_distance = sources.fill(
        "transmission_distance", color.transmission_distance, variant.get("transmission_distance"), OFDB
    )
    standards = variant.get("color_standards") or {}
    color.ral = sources.fill("ral", color.ral, standards.get("ral"), OFDB)
    color.pantone = sources.fill("pantone", color.pantone, standards.get("pantone"), OFDB)
    traits = sorted(name for name, set in (variant.get("traits") or {}).items() if set is True)
    color.traits = sources.fill_list("traits", color.traits, traits, OFDB)
    return color


def _sizes(listed: list[feed.Size], links: dict[str, list[StoreLink]]) -> list[Size]:
    """The ways one color is sold, each with the stores that link to it."""
    sizes: list[Size] = []
    for source in listed:
        weight, diameter = source.get("filament_weight"), source.get("diameter")
        if weight is None or diameter is None:
            continue
        refill = bool(source.get("spool_refill")) or source.get("container_material") == "refill"
        offered = Size(weight, diameter, refill, stores=list(links.get(source["id"], [])))
        offered.offer(
            OFDB,
            source.get("empty_spool_weight"),
            source.get("gtin") or source.get("ean"),
            source.get("article_number"),
            _spool_of(source),
        )
        add_size(sizes, offered)
    return sizes


def _spool_of(source: feed.Size) -> Spool | None:
    """The empty spool's size, when the source gives all three of its measurements."""
    outer, width, hole = (
        source.get("container_outer_diameter"),
        source.get("container_width"),
        source.get("container_hole_diameter"),
    )
    return Spool(outer, width, hole) if outer is not None and width is not None and hole is not None else None


def _first(*values: float | None) -> float | None:
    return next((value for value in values if value is not None), None)
