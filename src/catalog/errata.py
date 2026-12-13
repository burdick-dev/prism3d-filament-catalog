"""Writes ERRATA.md from catalog.db's HEAD commit, or checks that it is the one catalog.db makes.

    catalog-errata [--check] [--catalog catalog.db] [--out ERRATA.md]

catalog-collect and catalog-scrape write it with each commit they make; CI runs ``--check``, which
fails when the file is missing or is not the one catalog.db makes, so it is never edited by hand and
never drifts from the catalog (catalog.export.errata).
"""

from catalog.storage.dolt import PATH, read_committed  # isort: skip  (loads DoltLite first)

import argparse
import sys
from pathlib import Path

from catalog.export.errata import render

#: The file, beside catalog.db at the repository's root.
NAME = "ERRATA.md"


def beside(catalog: str) -> Path:
    """The report of the catalog at ``catalog``, in its folder: ERRATA.md for catalog.db, and
    ``<name>.ERRATA.md`` for a catalog of another name, so two catalogs in one folder never write
    one report."""
    path = Path(catalog).resolve()
    return path.parent / (NAME if path.name == PATH else f"{path.stem}.{NAME}")


def made(catalog: str = PATH) -> str:
    """ERRATA.md as the catalog's HEAD commit makes it."""
    with read_committed(catalog) as committed:
        return render(committed.db)


def write(catalog: str = PATH, out: Path | None = None) -> Path:
    """Writes ERRATA.md for the catalog at ``catalog``, beside it unless ``out`` is given."""
    target = beside(catalog) if out is None else out
    target.write_text(made(catalog), encoding="utf-8")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-errata", description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="fail when the file is not the one catalog.db makes")
    parser.add_argument("--catalog", default=PATH, help="the catalog to read (default catalog.db)")
    parser.add_argument("--out", help="the file to write or check (default ERRATA.md beside the catalog)")
    args = parser.parse_args()
    out = beside(args.catalog) if args.out is None else Path(args.out)
    if not args.check:
        write(args.catalog, out)
        print(f"wrote {out}")
        return
    have = out.read_text(encoding="utf-8") if out.is_file() else None
    if have != made(args.catalog):
        print(
            f"{out} is not the one {args.catalog} makes; run `uv run catalog-errata` and commit it",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"{out} is up to date")


if __name__ == "__main__":
    main()
