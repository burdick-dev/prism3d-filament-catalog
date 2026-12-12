"""Writes the published catalog from the reference dataset.

    catalog-publish <out-dir> <version>

- ``catalog.sqlite.gz``: a plain SQLite copy of the catalog's tables and indexes, without Dolt
  history; Prism3D reads this
- ``index.jsonl.gz``: one JSON-LD line per color, enough to match a spool: its brand, filament,
  hexes, the ids other sources give it, and whether it is discontinued or missing
- ``brands/<id>.jsonl.gz``: each brand's filaments as JSON-LD lines, with every merged value, each
  color with its sizes and store links, the results, the data sheets, and where each value came from
- ``context.jsonld``: the ``@context`` every line names: schema.org for products and
  ``Discontinued``, QUDT for units, and the catalog's own vocabulary (README) for the rest
- ``manifest.json``: the version, the license, each source's credit, and each file's sha256

Every file is written from one Dolt commit, the catalog's HEAD when the run starts, so a commit made
during a run cannot reach one file and not another.
"""

from catalog.db import Connection, dumps, loads, read_committed, rows  # isort: skip  (loads DoltLite first)

import hashlib
import json
import sys
import zlib
from importlib import resources
from pathlib import Path
from typing import Any

from catalog import plain
from catalog.sources import attribution
from catalog.tables import credits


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


def plain_copy(db: Connection, path: str) -> None:
    """Copies every table of the catalog, and every index on them, into a plain SQLite file at ``path``."""
    tables: list[dict[str, Any]] = []
    for table in rows(db, "select name, sql from sqlite_master where type = 'table' order by name"):
        cursor = db.execute(f'select * from "{table["name"]}"')
        columns = [column[0] for column in cursor.description]
        tables.append(
            {
                "name": table["name"],
                "sql": table["sql"],
                "columns": columns,
                "rows": [[row[column] for column in columns] for row in cursor.fetchall()],
            }
        )
    for index in rows(db, "select name, sql from sqlite_master where type = 'index' and sql is not null order by name"):
        tables.append({"name": index["name"], "sql": index["sql"], "columns": [], "rows": []})
    plain.write(path, tables)


def _gzip(data: bytes) -> bytes:
    """Gzip at its best compression, with zlib's own header, as Node's gzipSync writes it."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 31)
    return compressor.compress(data) + compressor.flush()


def _whole(value: Any) -> Any:
    """``value`` with each whole number as JavaScript writes it to JSON: 1000.0 as 1000."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _whole(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_whole(item) for item in value]
    return value


def _quantity(value: float | None, unit: str) -> dict[str, Any] | None:
    return None if value is None else {"@type": "QuantitativeValue", "value": value, "unitCode": UNITS[unit]}


def _range(low: float | None, high: float | None, unit: str) -> dict[str, Any] | None:
    if low is None and high is None:
        return None
    return {"@type": "QuantitativeValue", "minValue": low, "maxValue": high, "unitCode": UNITS[unit]}


def _drop_empty(line: dict[str, Any]) -> dict[str, Any]:
    """The line without values no source has, so a reader sees only what is known."""
    return {key: value for key, value in line.items() if value is not None and value not in ([], {})}


def _state(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "availability": "Discontinued" if row["discontinued"] else None,
        "missingSince": row["missing_since"],
    }


def _brand(row: dict[str, Any]) -> dict[str, Any]:
    return {"@id": f"brand:{row['brand_id']}", "@type": "Brand", "name": row["brand_name"]}


def _size(size: dict[str, Any], links: list[dict[str, Any]]) -> dict[str, Any]:
    spool = None
    if size["spool_width"] is not None:
        spool = {
            "outerDiameter": _quantity(size["spool_outer_diameter"], "mm"),
            "width": _quantity(size["spool_width"], "mm"),
            "holeDiameter": _quantity(size["spool_hole_diameter"], "mm"),
        }
    return _drop_empty(
        {
            "weight": _quantity(size["weight"], "g"),
            "diameter": _quantity(size["diameter"], "mm"),
            "refill": bool(size["refill"]),
            "emptySpoolWeight": _quantity(size["empty_spool_weight"], "g"),
            "gtin": size["barcode"],
            "sku": size["sku"],
            "spool": spool,
            "stores": [
                _drop_empty({"name": link["store"], "url": link["url"], "productId": link["product_id"]})
                for link in links
            ],
            "missingSince": size["missing_since"],
            "sources": loads(size["sources"]),
        }
    )


def _color(color: dict[str, Any], aliases: list[str], sizes: list[dict[str, Any]]) -> dict[str, Any]:
    lab = [color["lab_l"], color["lab_a"], color["lab_b"]]
    measured = None
    if color["measured_url"] is not None:
        measured = _drop_empty(
            {
                "hex": color["measured_hex"],
                "transmissionDistance": color["measured_transmission_distance"],
                "frontPhoto": color["measured_front_photo"],
                "backPhoto": color["measured_back_photo"],
                "url": color["measured_url"],
            }
        )
    return _drop_empty(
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


def _filament(
    filament: dict[str, Any], colors: list[dict[str, Any]], results: list[dict[str, Any]], sheets: list[Any]
) -> dict[str, Any]:
    hardness = None
    if filament["shore_scale"] is not None:
        hardness = {"scale": filament["shore_scale"], "value": filament["shore_value"]}
    return _drop_empty(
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
                _drop_empty(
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


def publish(out: str, version: str, path: str | None = None) -> dict[str, str]:
    """Writes the published files to ``out`` and returns each one's sha256."""
    with read_committed(*([path] if path else [])) as committed:
        return _publish(committed.db, out, version)


def _publish(db: Connection, out: str, version: str) -> dict[str, str]:
    """Writes every file from ``db``, which reads one commit throughout."""
    root = Path(out)
    root.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}

    def put(name: str, data: bytes) -> None:
        packed = _gzip(data)
        target = root / f"{name}.gz"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(packed)
        files[f"{name}.gz"] = hashlib.sha256(packed).hexdigest()

    def write(name: str, lines: list[Any]) -> None:
        context = context_url(version)
        put(name, "".join(f"{dumps(_whole({'@context': context, **line}))}\n" for line in lines).encode())

    sqlite = root / "catalog.sqlite"
    plain_copy(db, str(sqlite))
    put("catalog.sqlite", sqlite.read_bytes())
    sqlite.unlink()
    context = CONTEXT_FILE.read_bytes()
    (root / "context.jsonld").write_bytes(context)
    files["context.jsonld"] = hashlib.sha256(context).hexdigest()

    aliases: dict[str, list[str]] = {}
    for row in rows(db, "select alias, color_id from color_aliases order by alias"):
        aliases.setdefault(str(row["color_id"]), []).append(str(row["alias"]))

    write(
        "index.jsonl",
        [
            _drop_empty(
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
                    "aliases": aliases.get(str(row["id"]), []),
                }
            )
            for row in rows(
                db,
                """select c.id, c.name, c.hex, c.hexes, c.discontinued, c.missing_since, f.id filament,
                     f.name filament_name, f.material, b.id brand_id, b.name brand_name
                   from colors c join filaments f on f.id = c.filament_id join brands b on b.id = f.brand_id
                   order by c.id""",
            )
        ],
    )

    sheets: dict[str, list[Any]] = {}
    for row in rows(db, "select filament_id, record from sheet_reads"):
        sheets.setdefault(str(row["filament_id"]), []).append(loads(row["record"]))
    links: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in rows(db, "select * from store_links order by store"):
        links.setdefault((row["color_id"], row["diameter"], row["refill"], row["weight"]), []).append(row)
    sizes: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from sizes order by diameter, refill, weight"):
        size_key = (row["color_id"], row["diameter"], row["refill"], row["weight"])
        sizes.setdefault(str(row["color_id"]), []).append(_size(row, links.get(size_key, [])))
    colors: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from colors order by name, id"):
        colors.setdefault(str(row["filament_id"]), []).append(
            _color(row, aliases.get(str(row["id"]), []), sizes.get(str(row["id"]), []))
        )
    results: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from measurements order by filament_id, position"):
        results.setdefault(str(row["filament_id"]), []).append(row)
    filaments: dict[str, list[dict[str, Any]]] = {}
    for row in rows(
        db,
        """select f.*, b.name brand_name from filaments f join brands b on b.id = f.brand_id order by f.id""",
    ):
        key = str(row["id"])
        filaments.setdefault(str(row["brand_id"]), []).append(
            _filament(row, colors.get(key, []), results.get(key, []), sheets.get(key, []))
        )
    for brand in rows(db, "select id from brands order by id"):
        write(f"brands/{brand['id']}.jsonl", filaments.get(str(brand["id"]), []))
    sources = credits(db)
    manifest = {
        "version": version,
        "license": "MIT",
        "attribution": attribution({str(s["id"]) for s in sources}),
        "sources": [
            {"id": s["id"], "name": s["name"], "license": s["license"], "url": s["url"], "credit": s["credit"]}
            for s in sources
        ],
        "files": files,
    }
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files


def main() -> None:
    args = sys.argv[1:]
    if len(args) < 2:
        sys.exit("usage: catalog-publish <out-dir> <version>")
    print(f"{len(publish(args[0], args[1]))} files")


if __name__ == "__main__":
    main()
