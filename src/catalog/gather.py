"""Gathers the data sheets' records from catalog.db into the one file Prism3D reads.

    catalog-gather <out.json> [version]

The version defaults to today, YYYY.MM.DD.
"""

from catalog.storage.dolt import read_committed, records  # isort: skip  (loads DoltLite first)

import argparse
import datetime
from pathlib import Path
from typing import TypedDict

from catalog.datasheets.record import DatasheetRecord
from catalog.jsontext import dumps


class Published(TypedDict):
    version: str
    license: str
    records: list[DatasheetRecord]


def gather(version: str, path: str | None = None) -> Published:
    """Every record in the catalog at ``path``, ordered by name, so a build is repeatable."""
    with read_committed(*([path] if path else [])) as committed:
        every = records(committed.db)
    return {"version": version, "license": "MIT", "records": every}


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-gather", description=__doc__.split("\n\n")[0])
    parser.add_argument("out", help="the file to write, such as dist/datasheets.json")
    parser.add_argument("version", nargs="?", help="the version to name; today, YYYY.MM.DD, when left out")
    args = parser.parse_args()
    version = args.version if args.version is not None else datetime.datetime.now(datetime.UTC).strftime("%Y.%m.%d")
    Path(args.out).write_text(f"{dumps(gather(version))}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
