"""Writes the published catalog from the reference dataset.

    catalog-publish <out-dir> <version>

- ``catalog.sqlite.gz``: a plain SQLite copy of the catalog, without Dolt history; Prism3D reads this
- ``index.jsonl.gz``: one JSON-LD line per color, enough to match a spool
- ``brands/<id>.jsonl.gz``: each brand's filaments as JSON-LD lines, with their data sheets
- ``manifest.json``: the version and each file's sha256, as published
"""

from catalog.db import Connection, dumps, loads, open_existing, require_clean, rows  # isort: skip  (loads DoltLite first)

import hashlib
import json
import sys
import zlib
from pathlib import Path
from typing import Any

from catalog import plain

CONTEXT = "https://github.com/burdick-dev/prism3d-filament-catalog/context.jsonld"


def plain_copy(db: Connection, path: str) -> None:
    """Copies every table of the catalog into a plain SQLite file at ``path``."""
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
    plain.write(path, tables)


def _gzip(data: bytes) -> bytes:
    """Gzip at its best compression, with zlib's own header, as Node's gzipSync writes it."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 31)
    return compressor.compress(data) + compressor.flush()


def publish(out: str, version: str, path: str | None = None) -> dict[str, str]:
    """Writes the published files to ``out`` and returns each one's sha256."""
    db = open_existing(*([path] if path else []))
    require_clean(db)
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
        put(name, "".join(f"{dumps(line)}\n" for line in lines).encode())

    sqlite = root / "catalog.sqlite"
    plain_copy(db, str(sqlite))
    put("catalog.sqlite", sqlite.read_bytes())
    sqlite.unlink()

    index = [
        {
            "@context": CONTEXT,
            "@id": f"color:{row['id']}",
            "@type": "FilamentColor",
            "brand": row["brand_name"],
            "material": row["material"],
            "filament": f"filament:{row['filament']}",
            "filamentName": row["filament_name"],
            "name": row["name"],
            "hex": row["hex"],
        }
        for row in rows(
            db,
            """select c.id, c.name, c.hex, c.missing_from_ofdb_since, f.id filament, f.name filament_name, f.material,
                 b.id brand, b.name brand_name
               from colors c join filaments f on f.id = c.filament_id join brands b on b.id = f.brand_id
               order by c.id""",
        )
    ]
    write("index.jsonl", index)

    sheets: dict[str, list[Any]] = {}
    for row in rows(db, "select filament_id, record from sheet_reads"):
        sheets.setdefault(str(row["filament_id"]), []).append(loads(row["record"]))
    for brand in rows(db, "select id from brands order by id"):
        lines = [
            {
                "@context": CONTEXT,
                "@id": f"filament:{filament['id']}",
                "@type": "Filament",
                "name": filament["name"],
                "material": filament["material"],
                "dataSheets": sheets.get(str(filament["id"]), []),
            }
            for filament in rows(
                db, "select id, name, material from filaments where brand_id = ? order by id", brand["id"]
            )
        ]
        write(f"brands/{brand['id']}.jsonl", lines)
    db.close()
    manifest = {"version": version, "license": "MIT", "files": files}
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files


def main() -> None:
    args = sys.argv[1:]
    if len(args) < 2:
        sys.exit("usage: catalog-publish <out-dir> <version>")
    print(f"{len(publish(args[0], args[1]))} files")


if __name__ == "__main__":
    main()
