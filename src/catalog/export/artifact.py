"""Writes the published catalog's files from one committed snapshot of the reference dataset.

- ``catalog.sqlite.gz``: a plain SQLite copy of the catalog's tables and indexes, without Dolt
  history, written in a process of its own (catalog.storage.plain); Prism3D reads this
- ``index.jsonl.gz``: one JSON-LD line per color, enough to match a spool: its brand, filament,
  hexes, the ids other sources give it, and whether it is discontinued or missing
- ``brands/<id>.jsonl.gz``: each brand's filaments as JSON-LD lines, with every merged value, each
  color with its sizes and store links, the results, the data sheets, and where each value came from
- ``context.jsonld``: the ``@context`` every line names (catalog.export.jsonld)
- ``manifest.json``: the version, the license, each source's credit, and each file's sha256

Every gzip is written the same way each time, so the same commit and version give the same bytes.
"""

import hashlib
import json
import zlib
from pathlib import Path
from typing import Any

from catalog.export import jsonld
from catalog.jsontext import dumps, loads
from catalog.sources import attribution
from catalog.storage import plain
from catalog.storage.dolt import Connection, rows
from catalog.storage.tables import credits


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


def write(db: Connection, out: str, version: str) -> dict[str, str]:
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

    def lines(name: str, found: list[Any]) -> None:
        context = jsonld.context_url(version)
        put(name, "".join(f"{dumps(jsonld.whole({'@context': context, **line}))}\n" for line in found).encode())

    sqlite = root / "catalog.sqlite"
    plain_copy(db, str(sqlite))
    put("catalog.sqlite", sqlite.read_bytes())
    sqlite.unlink()
    context = jsonld.CONTEXT_FILE.read_bytes()
    (root / "context.jsonld").write_bytes(context)
    files["context.jsonld"] = hashlib.sha256(context).hexdigest()

    aliases: dict[str, list[str]] = {}
    for row in rows(db, "select alias, color_id from color_aliases order by alias"):
        aliases.setdefault(str(row["color_id"]), []).append(str(row["alias"]))

    lines(
        "index.jsonl",
        [
            jsonld.index_line(row, aliases.get(str(row["id"]), []))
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
        sizes.setdefault(str(row["color_id"]), []).append(jsonld.size(row, links.get(size_key, [])))
    colors: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from colors order by name, id"):
        colors.setdefault(str(row["filament_id"]), []).append(
            jsonld.color(row, aliases.get(str(row["id"]), []), sizes.get(str(row["id"]), []))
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
            jsonld.filament(row, colors.get(key, []), results.get(key, []), sheets.get(key, []))
        )
    for brand in rows(db, "select id from brands order by id"):
        lines(f"brands/{brand['id']}.jsonl", filaments.get(str(brand["id"]), []))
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
