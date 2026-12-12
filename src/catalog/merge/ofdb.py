"""The Open Filament Database snapshot (``all.json``) gathered into one entry per filament: the base
the other sources are merged into (ADR 0016).

Only the fields the catalog keeps are read; a new field in the snapshot changes nothing.
"""

from typing import Any

from catalog.merge import matching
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

Snapshot = dict[str, Any]

#: Properties of the plastic itself, which no test piece changes, so they are kept from any test.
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


def brands(snapshot: Snapshot) -> list[Brand]:
    """Every brand the snapshot lists, whether or not it has filaments."""
    return [Brand(brand["id"], brand.get("name") or brand["id"], OFDB) for brand in snapshot.get("brands") or []]


def filaments(snapshot: Snapshot) -> list[Filament]:
    """Every filament in the snapshot whose brand it also has. One whose brand is missing could not be shown."""
    by_brand = {brand.id: brand for brand in brands(snapshot)}
    stores = {store["id"]: store["name"] for store in snapshot.get("stores") or []}
    links: dict[str, list[StoreLink]] = {}
    for link in snapshot.get("purchase_links") or []:
        store = stores.get(link.get("store_id"))
        if store is not None:
            links.setdefault(link["size_id"], []).append(StoreLink(store, link["url"]))
    variants: dict[str, list[dict[str, Any]]] = {}
    for variant in snapshot.get("variants") or []:
        variants.setdefault(variant.get("filament_id") or "", []).append(variant)
    sizes: dict[str, list[dict[str, Any]]] = {}
    for size in snapshot.get("sizes") or []:
        sizes.setdefault(size.get("variant_id") or "", []).append(size)

    found: list[Filament] = []
    for source in snapshot.get("filaments") or []:
        brand = by_brand.get(source.get("brand_id"))
        if brand is None:
            continue
        filament = Filament(source["id"], OFDB, brand, source.get("name") or "", source.get("material") or "")
        filament.colors = [_color(variant, sizes, links) for variant in variants.get(source["id"], [])]
        filament.discontinued = bool(source.get("discontinued"))
        _print_settings(filament, source)
        _material(filament, source)
        found.append(filament)
    return found


def _print_settings(filament: Filament, source: dict[str, Any]) -> None:
    """How to print and dry it."""
    sources = filament.sources
    get = source.get
    filament.nozzle = sources.fill(
        "nozzle", filament.nozzle, Range.of(get("min_print_temperature"), get("max_print_temperature")), OFDB
    )
    filament.bed = sources.fill(
        "bed", filament.bed, Range.of(get("min_bed_temperature"), get("max_bed_temperature")), OFDB
    )
    chamber = Range.of(
        _first(get("min_chamber_temperature"), get("chamber_temperature")),
        _first(get("max_chamber_temperature"), get("chamber_temperature")),
    )
    filament.chamber = sources.fill("chamber", filament.chamber, chamber, OFDB)
    filament.drying = sources.fill("drying", filament.drying, Drying.of(get("dry_temperature"), get("dry_time")), OFDB)
    filament.fan = sources.fill("fan", filament.fan, Range.of(get("min_fan_speed"), get("max_fan_speed")), OFDB)
    filament.max_flow = sources.fill("max_flow", filament.max_flow, get("max_volumetric_speed"), OFDB)
    speed = Range.of(get("min_print_speed"), get("max_print_speed"))
    filament.print_speed = sources.fill("print_speed", filament.print_speed, speed, OFDB)
    filament.enclosure = sources.fill("enclosure", filament.enclosure, get("enclosure"), OFDB)
    filament.min_nozzle = sources.fill("min_nozzle", filament.min_nozzle, get("min_nozzle_diameter"), OFDB)


def _material(filament: Filament, source: dict[str, Any]) -> None:
    """What it is made of, its data and safety sheets, and its results from printed test pieces."""
    sources = filament.sources
    get = source.get
    filament.density = sources.fill("density", filament.density, get("density"), OFDB)
    filament.diameter_tolerance = sources.fill(
        "diameter_tolerance", filament.diameter_tolerance, get("diameter_tolerance"), OFDB
    )
    hardness = Hardness.of(get("shore_hardness_a"), get("shore_hardness_d"))
    filament.shore_hardness = sources.fill("shore_hardness", filament.shore_hardness, hardness, OFDB)
    filament.data_sheet_url = sources.fill("data_sheet_url", filament.data_sheet_url, get("data_sheet_url"), OFDB)
    filament.safety_sheet_url = sources.fill(
        "safety_sheet_url", filament.safety_sheet_url, get("safety_sheet_url"), OFDB
    )
    datasheet = [
        Measurement(
            result["property"],
            None if result.get("direction") == "unknown" else result.get("direction"),
            result["value"],
            result.get("plus_minus"),
            result["unit"],
            result.get("standard"),
            OFDB,
        )
        for result in get("mechanical") or []
        if printed(result)
    ]
    filament.datasheet = sources.fill_list("datasheet", filament.datasheet, datasheet, OFDB)


def printed(result: dict[str, Any]) -> bool:
    """Whether a result is kept: one measured on printed test pieces, or a property of the plastic
    itself. A result from molded pieces overstates a printed part (ADR 0016, Amendment 2)."""
    specimen = result.get("specimen") or {}
    return result["property"] in MATERIAL_PROPERTIES or specimen.get("process") == "printed"


def _color(variant: dict[str, Any], sizes: dict[str, list[dict[str, Any]]], links: dict[str, list[StoreLink]]) -> Color:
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


def _sizes(listed: list[dict[str, Any]], links: dict[str, list[StoreLink]]) -> list[Size]:
    """The ways one color is sold, each with the stores that link to it."""
    sizes: list[Size] = []
    for source in listed:
        weight, diameter = source.get("filament_weight"), source.get("diameter")
        if weight is None or diameter is None:
            continue
        refill = bool(source.get("spool_refill")) or source.get("container_material") == "refill"
        offered = Size(weight, diameter, refill, stores=list(links.get(source["id"], [])))
        outer, width, hole = (
            source.get("container_outer_diameter"),
            source.get("container_width"),
            source.get("container_hole_diameter"),
        )
        spool = Spool(outer, width, hole) if outer is not None and width is not None and hole is not None else None
        offered.offer(
            OFDB,
            source.get("empty_spool_weight"),
            source.get("gtin") or source.get("ean"),
            source.get("article_number"),
            spool,
        )
        add_size(sizes, offered)
    return sizes


def _first(*values: Any) -> Any:
    return next((value for value in values if value is not None), None)
