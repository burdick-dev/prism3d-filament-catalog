"""Writes the published catalog's files from one committed snapshot of the reference dataset.

- ``catalog.sqlite.gz``: a plain SQLite copy of the catalog's tables and indexes, without Dolt
  history, written in a process of its own (catalog.storage.plain); Prism3D reads this
- ``index.jsonl.gz``: one JSON-LD line per color, enough to match a spool: its brand, filament,
  hexes, the ids other sources give it, and whether it is discontinued or missing
- ``brands/<id>.jsonl.gz``: each brand's filaments as JSON-LD lines, with every merged value, each
  color with its sizes and store links, the results, the data sheets, and where each value came from
- ``context.jsonld``: the ``@context`` every line names (catalog.export.jsonld)
- ``manifest.json``: the version, the license, each source's credit, and each file's sha256

A filament with no color is in none of them, nor is a brand left with no filament
(catalog.export.colorless).

Every gzip is written the same way each time, so the same commit and version give the same bytes.
"""

import hashlib
import json
import sqlite3
import zlib
from contextlib import closing
from importlib import resources
from pathlib import Path
from typing import Any

from catalog.export import jsonld
from catalog.export.colorless import PUBLISHED_FILAMENTS, PUBLISHED_ROWS
from catalog.jsontext import dumps, loads
from catalog.sources import RETIRED, attribution
from catalog.storage import color_display, plain
from catalog.storage.compare import resolving as _resolving
from catalog.storage.dolt import Connection, rows
from catalog.storage.sql import select_columns
from catalog.storage.tables import credits, retired_ids

#: The published schema, ``sqlite3 catalog.sqlite .schema``: every statement in it.
SCHEMA: list[str] = [
    statement.strip().rstrip(";") + ";"
    for statement in "\n".join(
        line
        for line in resources.files("catalog.export").joinpath("catalog.sqlite.sql").read_text("utf-8").splitlines()
        if not line.startswith("--")
    ).split(";\n")
    if statement.strip()
]


def _columns() -> dict[str, list[tuple[str, str]]]:
    """Each published table's columns, in order, with their declared types, as ``SCHEMA`` creates them."""
    with closing(sqlite3.connect(":memory:")) as schema:
        for statement in SCHEMA:
            schema.execute(statement)
        found = schema.execute(
            "select m.name, p.name, lower(p.type) from sqlite_master m, pragma_table_info(m.name) p"
            " where m.type = 'table' order by m.name, p.cid"
        )
        columns: dict[str, list[tuple[str, str]]] = {}
        for table, name, declared in found:
            columns.setdefault(table, []).append((name, declared))
        return columns


#: The tables catalog.sqlite carries, and their columns. catalog.db's other tables, such as
#: ``sheet_checks``, are the repository's own bookkeeping and stay out of what Prism3D reads.
PUBLISHED: dict[str, list[tuple[str, str]]] = _columns()


class SchemaChanged(Exception):
    """catalog.db's tables no longer fit the published schema, which Prism3D reads exactly."""


class AliasesBroken(Exception):
    """An alias Prism3D would refuse: one that is another color's own id, or that leads to no color."""


class RetiredHeld(Exception):
    """The catalog still holds something a retired source made or gave."""


def check_aliases(db: Connection) -> None:
    """Refuses aliases Prism3D refuses when it loads the catalog: an id names one color, so an alias
    is never a color's own id, and every alias leads to a color the catalog has."""
    taken = [
        str(row["alias"]) for row in rows(db, "select alias from color_aliases where alias in (select id from colors)")
    ]
    nowhere = [
        str(row["alias"])
        for row in rows(db, "select alias from color_aliases where color_id not in (select id from colors)")
    ]
    if taken or nowhere:
        raise AliasesBroken(
            f"{len(taken)} aliases are colors' own ids ({', '.join(taken[:5])}), and"
            f" {len(nowhere)} lead to no color ({', '.join(nowhere[:5])})"
        )


def check_retired(db: Connection) -> None:
    """Refuses a catalog that still holds anything a retired source made or gave: a row it made, an
    alias it gave, or a value it gave a row another source made (catalog.storage.tables.drop_retired).
    A release never carries what the catalog stopped trusting, whatever wrote the commit."""
    retired = dumps(sorted(RETIRED))
    named = "in (select value from json_each(?))"
    found = {
        table: int(rows(db, f"select count(*) n from {table} where {where}", *(retired,) * marks)[0]["n"])
        for table, where, marks in [
            ("brands", f"origin {named}", 1),
            ("filaments", f"origin {named} or exists (select 1 from json_each(sources) where value {named})", 2),
            ("colors", f"origin {named} or exists (select 1 from json_each(sources) where value {named})", 2),
            ("sizes", f"exists (select 1 from json_each(sources) where value {named})", 1),
            ("color_aliases", f"source {named}", 1),
            ("sources", f"id {named}", 1),
        ]
    }
    given = retired_ids(db)
    found["retired ids that find a color"] = len(given & _resolving(db))
    if any(found.values()):
        held = ", ".join(f"{count} {table}" for table, count in found.items() if count)
        raise RetiredHeld(f"the catalog still holds what a retired source made or gave: {held}")


def _published_select(name: str, columns: list[str]) -> str:
    # Only the predicates defined in colorless.py select which rows are published.
    return f"{select_columns(name, columns)} where {PUBLISHED_ROWS.get(name, 'true')}"


def plain_copy(db: Connection, path: str) -> None:
    """Writes a plain SQLite file at ``path`` with exactly the published schema (``SCHEMA``), holding
    the rows of catalog.db's published tables, but those of filaments with no color
    (catalog.export.colorless). catalog.db's own definitions are not copied: how a
    table was created or migrated there does not change what Prism3D reads. A published table whose
    columns in catalog.db differ from the published ones, by name or declared type, is refused, so a
    schema change is made here on purpose, with Prism3D's, rather than reaching it by accident."""
    check_aliases(db)
    check_retired(db)
    tables: list[dict[str, Any]] = []
    for name, published in PUBLISHED.items():
        query = "select name, lower(type) type from pragma_table_info(?)"
        have = [(row["name"], row["type"]) for row in rows(db, query, name)]
        if sorted(have) != sorted(published):
            raise SchemaChanged(
                f"catalog.db's {name} has columns {sorted(set(have) - set(published))} the published schema lacks"
                f" and lacks {sorted(set(published) - set(have))} (name, type); change"
                " src/catalog/export/catalog.sqlite.sql with Prism3D's schema.sql to publish them"
            )
        columns = [column for column, _ in published]
        cursor = db.execute(_published_select(name, columns))
        # The SELECT already puts values in published order; the writer only needs positional rows.
        cursor.row_factory = None
        tables.append(
            {
                "name": name,
                "columns": columns,
                "rows": cursor.fetchall(),
            }
        )
    color_display.check_names(db)
    color_display.check_swatches(db)
    plain.write(path, tables, SCHEMA)


def _gzip(data: bytes) -> bytes:
    """Gzip at its best compression, with zlib's own header, as Node's gzipSync writes it."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 31)
    return compressor.compress(data) + compressor.flush()


def _aliases_by_color(db: Connection) -> dict[str, list[str]]:
    aliases: dict[str, list[str]] = {}
    for row in rows(db, "select alias, color_id from color_aliases order by alias"):
        aliases.setdefault(str(row["color_id"]), []).append(str(row["alias"]))
    return aliases


def _index_lines(db: Connection, aliases: dict[str, list[str]]) -> list[dict[str, Any]]:
    """One line per color: enough to match a spool."""
    return [
        jsonld.index_line(row, aliases.get(str(row["id"]), []))
        for row in rows(
            db,
            """select c.id, c.name, c.hex, c.hexes, c.discontinued, c.missing_since, f.id filament,
                 f.name filament_name, f.material, b.id brand_id, b.name brand_name
               from colors c join filaments f on f.id = c.filament_id join brands b on b.id = f.brand_id
               order by c.id""",
        )
    ]


def _sheets_by_filament(db: Connection) -> dict[str, list[Any]]:
    sheets: dict[str, list[Any]] = {}
    for row in rows(db, "select filament_id, record from sheet_reads"):
        sheets.setdefault(str(row["filament_id"]), []).append(loads(row["record"]))
    return sheets


def _sizes_by_color(db: Connection) -> dict[str, list[dict[str, Any]]]:
    """Each color's sizes, each with the store links to that size."""
    links: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in rows(db, "select * from store_links order by store"):
        links.setdefault((row["color_id"], row["diameter"], row["refill"], row["weight"]), []).append(row)
    sizes: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from sizes order by diameter, refill, weight"):
        size_key = (row["color_id"], row["diameter"], row["refill"], row["weight"])
        sizes.setdefault(str(row["color_id"]), []).append(jsonld.size(row, links.get(size_key, [])))
    return sizes


def _colors_by_filament(db: Connection, aliases: dict[str, list[str]]) -> dict[str, list[dict[str, Any]]]:
    sizes = _sizes_by_color(db)
    colors: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from colors order by name, id"):
        colors.setdefault(str(row["filament_id"]), []).append(
            jsonld.color(row, aliases.get(str(row["id"]), []), sizes.get(str(row["id"]), []))
        )
    return colors


def _results_by_filament(db: Connection) -> dict[str, list[dict[str, Any]]]:
    results: dict[str, list[dict[str, Any]]] = {}
    for row in rows(db, "select * from measurements order by filament_id, position"):
        results.setdefault(str(row["filament_id"]), []).append(row)
    return results


def _filaments_by_brand(db: Connection, aliases: dict[str, list[str]]) -> dict[str, list[dict[str, Any]]]:
    """Each brand's published filaments as JSON-LD, each with its colors, results and data sheets."""
    sheets = _sheets_by_filament(db)
    colors = _colors_by_filament(db, aliases)
    results = _results_by_filament(db)
    filaments: dict[str, list[dict[str, Any]]] = {}
    for row in rows(
        db,
        f"""select f.*, b.name brand_name from filaments f join brands b on b.id = f.brand_id
            where f.id in ({PUBLISHED_FILAMENTS}) order by f.id""",
    ):
        key = str(row["id"])
        filaments.setdefault(str(row["brand_id"]), []).append(
            jsonld.filament(row, colors.get(key, []), results.get(key, []), sheets.get(key, []))
        )
    return filaments


def _manifest(db: Connection, version: str, files: dict[str, str]) -> dict[str, Any]:
    sources = credits(db)
    return {
        "version": version,
        "license": "MIT",
        "attribution": attribution({str(s["id"]) for s in sources}),
        "sources": [
            {"id": s["id"], "name": s["name"], "license": s["license"], "url": s["url"], "credit": s["credit"]}
            for s in sources
        ],
        "files": files,
    }


def write(db: Connection, out: str, version: str) -> dict[str, str]:
    """Writes every file from ``db``, which reads one commit throughout. In a folder written before, a
    brand's file goes when the brand is no longer published."""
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

    aliases = _aliases_by_color(db)
    lines("index.jsonl", _index_lines(db, aliases))
    filaments = _filaments_by_brand(db, aliases)
    for brand in rows(db, f"select id from brands where {PUBLISHED_ROWS['brands']} order by id"):
        lines(f"brands/{brand['id']}.jsonl", filaments.get(str(brand["id"]), []))
    for old in root.glob("brands/*.jsonl.gz"):
        if f"brands/{old.name}" not in files:
            old.unlink()
    manifest = _manifest(db, version, files)
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files
