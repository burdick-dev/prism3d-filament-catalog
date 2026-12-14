"""The published catalog's rows as JSON-LD lines: schema.org for products (``ProductGroup``,
``Product``, ``Brand``) and ``Discontinued``, QUDT units in each ``QuantitativeValue``'s ``unitCode``, and
the catalog's own vocabulary (README) for the rest, all named by ``context.jsonld``.

A reader that ignores ``@context`` reads plain JSON. Values no source has are left out.
"""

from importlib import resources
from typing import Any

from catalog.jsontext import loads


def context_url(version: str) -> str:
    """The context a release's lines name: the file at that release's tag, served as JSON-LD.

    The tag fixes it, so a later change to the context on main cannot change how a published line
    reads; it is the same file the release carries as context.jsonld.
    """
    return (
        f"https://cdn.jsdelivr.net/gh/burdick-dev/prism3d-filament-catalog@catalog-{version}/src/catalog/context.jsonld"
    )


#: The context file, shipped inside the package so an installed catalog-publish has it too.
CONTEXT_FILE = resources.files("catalog") / "context.jsonld"

#: QUDT's unit for each unit the catalog states a value in. A unit QUDT has none for, such as
#: "g/10 min", is given as text only.
UNITS = {
    "°C": "unit:DEG_C",
    "MPa": "unit:MegaPA",
    "GPa": "unit:GigaPA",
    "%": "unit:PERCENT",
    "kJ/m2": "unit:KiloJ-PER-M2",
    "kJ/m²": "unit:KiloJ-PER-M2",
    "J/m": "unit:J-PER-M",
    "g/cm3": "unit:GM-PER-CentiM3",
    "g/cm³": "unit:GM-PER-CentiM3",
    "mm": "unit:MilliM",
    "g": "unit:GM",
    "h": "unit:HR",
    "mm/s": "unit:MilliM-PER-SEC",
    "mm³/s": "unit:MilliM3-PER-SEC",
}


def whole(value: Any) -> Any:
    """``value`` with each whole number as JavaScript writes it to JSON: 1000.0 as 1000."""
    # Most leaves in the exported rows are already text.
    if type(value) is str:
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: whole(item) for key, item in value.items()}
    if isinstance(value, list):
        return [whole(item) for item in value]
    return value


def _quantity(value: float | None, unit: str) -> dict[str, Any] | None:
    return None if value is None else {"@type": "QuantitativeValue", "value": value, "unitCode": UNITS[unit]}


def _range(low: float | None, high: float | None, unit: str) -> dict[str, Any] | None:
    if low is None and high is None:
        return None
    return {"@type": "QuantitativeValue", "minValue": low, "maxValue": high, "unitCode": UNITS[unit]}


def drop_empty(line: dict[str, Any]) -> dict[str, Any]:
    """The line without values no source has, so a reader sees only what is known."""
    return {key: value for key, value in line.items() if value is not None and value not in ([], {})}


def _state(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "availability": "Discontinued" if row["discontinued"] else None,
        "missingSince": row["missing_since"],
    }


def _brand(row: dict[str, Any]) -> dict[str, Any]:
    return {"@id": f"brand:{row['brand_id']}", "@type": "Brand", "name": row["brand_name"]}


def size(size: dict[str, Any], links: list[dict[str, Any]]) -> dict[str, Any]:
    spool = None
    if size["spool_width"] is not None:
        spool = {
            "outerDiameter": _quantity(size["spool_outer_diameter"], "mm"),
            "width": _quantity(size["spool_width"], "mm"),
            "holeDiameter": _quantity(size["spool_hole_diameter"], "mm"),
        }
    return drop_empty(
        {
            "weight": _quantity(size["weight"], "g"),
            "diameter": _quantity(size["diameter"], "mm"),
            "refill": bool(size["refill"]),
            "emptySpoolWeight": _quantity(size["empty_spool_weight"], "g"),
            "gtin": size["barcode"],
            "sku": size["sku"],
            "spool": spool,
            "stores": [
                drop_empty({"name": link["store"], "url": link["url"], "productId": link["product_id"]})
                for link in links
            ],
            "missingSince": size["missing_since"],
            "sources": loads(size["sources"]),
        }
    )


def color(color: dict[str, Any], aliases: list[str], sizes: list[dict[str, Any]]) -> dict[str, Any]:
    lab = [color["lab_l"], color["lab_a"], color["lab_b"]]
    measured = None
    if color["measured_url"] is not None:
        measured = drop_empty(
            {
                "hex": color["measured_hex"],
                "transmissionDistance": color["measured_transmission_distance"],
                "frontPhoto": color["measured_front_photo"],
                "backPhoto": color["measured_back_photo"],
                "url": color["measured_url"],
            }
        )
    return drop_empty(
        {
            "@id": f"color:{color['id']}",
            "@type": "FilamentColor",
            "name": color["name"],
            "origin": color["origin"],
            "hex": color["hex"],
            "hexes": loads(color["hexes"] or "[]"),
            "families": loads(color["families"] or "[]"),
            "transmissionDistance": color["transmission_distance"],
            "lab": lab if None not in lab else None,
            "ral": color["ral"],
            "pantone": color["pantone"],
            "traits": loads(color["traits"] or "[]"),
            "measured": measured,
            **_state(color),
            "aliases": aliases,
            "sizes": sizes,
            "sources": loads(color["sources"] or "{}"),
        }
    )


def filament(
    filament: dict[str, Any], colors: list[dict[str, Any]], results: list[dict[str, Any]], sheets: list[Any]
) -> dict[str, Any]:
    hardness = None
    if filament["shore_scale"] is not None:
        hardness = {"scale": filament["shore_scale"], "value": filament["shore_value"]}
    return drop_empty(
        {
            "@id": f"filament:{filament['id']}",
            "@type": "Filament",
            "manufacturer": _brand(filament),
            "name": filament["name"],
            "material": filament["material"],
            "origin": filament["origin"],
            "diameters": loads(filament["diameters"] or "[]"),
            "diameterTolerance": _quantity(filament["diameter_tolerance"], "mm"),
            "density": _quantity(filament["density"], "g/cm³"),
            "nozzleTemperature": _range(filament["nozzle_min"], filament["nozzle_max"], "°C"),
            "bedTemperature": _range(filament["bed_min"], filament["bed_max"], "°C"),
            "chamberTemperature": _range(filament["chamber_min"], filament["chamber_max"], "°C"),
            "dryingTemperature": _quantity(filament["drying_temp"], "°C"),
            "dryingTime": _quantity(filament["drying_hours"], "h"),
            "fanSpeed": _range(filament["fan_min"], filament["fan_max"], "%"),
            "maxVolumetricFlow": _quantity(filament["max_flow"], "mm³/s"),
            "printSpeed": _range(filament["print_speed_min"], filament["print_speed_max"], "mm/s"),
            "enclosure": filament["enclosure"],
            "minNozzleDiameter": _quantity(filament["min_nozzle"], "mm"),
            "shoreHardness": hardness,
            "dataSheetUrl": filament["data_sheet_url"],
            "safetySheetUrl": filament["safety_sheet_url"],
            **_state(filament),
            "results": [
                drop_empty(
                    {
                        "property": result["property"],
                        "direction": result["direction"],
                        "value": result["value"],
                        "plusMinus": result["plus_minus"],
                        "unitCode": UNITS.get(result["unit"]),
                        "unitText": result["unit"],
                        "standard": result["standard"],
                        "source": result["source"],
                    }
                )
                for result in results
            ],
            "hasVariant": colors,
            "sources": loads(filament["sources"] or "{}"),
            "dataSheets": sheets,
        }
    )


def index_line(row: dict[str, Any], aliases: list[str]) -> dict[str, Any]:
    """A color's line in index.jsonl: enough to match a spool, from a row of colors joined with its
    filament and brand."""
    return drop_empty(
        {
            "@id": f"color:{row['id']}",
            "@type": "FilamentColor",
            "manufacturer": _brand(row),
            "material": row["material"],
            "isVariantOf": f"filament:{row['filament']}",
            "filamentName": row["filament_name"],
            "name": row["name"],
            "hex": row["hex"],
            "hexes": loads(row["hexes"] or "[]"),
            **_state(row),
            "aliases": aliases,
        }
    )
