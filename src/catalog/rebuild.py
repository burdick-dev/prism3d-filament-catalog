"""Rebuilds catalog.db as one commit, holding the same rows without the commits before.

    catalog-rebuild [catalog.db]

Every collect and scrape already leaves catalog.db as one commit (catalog.storage.dolt.squash): a
Dolt commit never changes the ones before it, so a file that keeps them keeps every version of every
row, and git keeps those versions already. This rebuilds a catalog made before they did, or one a
person committed to by hand, the same way: its HEAD's rows in a new file, checked to hold the same
rows, put in its place.
"""

from catalog.storage.dolt import PATH, hold_run, squash  # isort: skip  (loads DoltLite first)

import argparse
import os


def rebuild_in_place(path: str = PATH) -> tuple[int, int]:
    """Rebuilds the catalog at ``path`` in its place, holding it so no run writes it meanwhile.
    Answers its size before and after, in bytes."""
    with hold_run(path):
        size = os.path.getsize(path)
        squash(path)
    return size, os.path.getsize(path)


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-rebuild", description=__doc__.split("\n\n")[0])
    parser.add_argument("catalog", nargs="?", default=PATH, help="the catalog to rebuild, catalog.db by default")
    args = parser.parse_args()
    before, after = rebuild_in_place(args.catalog)
    print(f"rebuilt {args.catalog}: {before / 1e6:.1f} MB before, {after / 1e6:.1f} MB after")


if __name__ == "__main__":
    main()
