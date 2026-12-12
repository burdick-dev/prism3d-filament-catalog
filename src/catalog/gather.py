"""Gathers the data sheets' records from catalog.db into the one file Prism3D reads.

    catalog-gather <out.json> [version]

The version defaults to today, YYYY.MM.DD.
"""

from catalog.db import dumps, open_existing, records, require_clean  # isort: skip  (loads DoltLite first)

import datetime
import sys
from pathlib import Path
from typing import TypedDict

from catalog.record import DatasheetRecord


class Published(TypedDict):
    version: str
    license: str
    records: list[DatasheetRecord]


def gather(version: str, path: str | None = None) -> Published:
    """Every record in the catalog at ``path``, ordered by name, so a build is repeatable."""
    db = open_existing(*([path] if path else []))
    require_clean(db)
    every = records(db)
    db.close()
    return {"version": version, "license": "MIT", "records": every}


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("usage: catalog-gather <out.json> [version]")
    version = args[1] if len(args) > 1 else datetime.datetime.now(datetime.UTC).strftime("%Y.%m.%d")
    Path(args[0]).write_text(f"{dumps(gather(version))}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
