"""Rebuilds catalog.db as one commit, holding the same rows without the commits before.

    catalog-rebuild [catalog.db]

A Dolt catalog keeps every version of every row its commits made, so removing rows never shrinks
it, and a change that rewrites a table, such as a column added or dropped, stores the table again.
A rebuild writes the rows its HEAD commit holds to a new file, checks that every table holds the
same rows (catalog.storage.compare.holdings), and puts it in the catalog's place. The guard passes
it on its own terms: a change that does not descend from main's Dolt commit passes only when every
table holds exactly main's rows.
"""

from catalog.storage.dolt import PATH, hold_run, read_committed, rebuild  # isort: skip  (loads DoltLite first)

import argparse
import os
from pathlib import Path

from catalog.storage.compare import holdings


def rebuild_in_place(path: str = PATH) -> tuple[int, int]:
    """Rebuilds the catalog at ``path`` in its place. Answers its size before and after, in bytes."""
    out = f"{path}.rebuilt"
    Path(out).unlink(missing_ok=True)
    with hold_run(path):
        rebuild(path, out)
        with read_committed(path) as before, read_committed(out) as after:
            if holdings(before.db) != holdings(after.db):
                raise RuntimeError(f"{out} holds other rows than {path}; nothing was replaced")
        size = os.path.getsize(path)
        os.replace(out, path)
        # DoltLite's lock beside the new file, which is no longer there.
        Path(out).with_name(f".{Path(out).name}-lock").unlink(missing_ok=True)
    return size, os.path.getsize(path)


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-rebuild", description=__doc__.split("\n\n")[0])
    parser.add_argument("catalog", nargs="?", default=PATH, help="the catalog to rebuild, catalog.db by default")
    args = parser.parse_args()
    before, after = rebuild_in_place(args.catalog)
    print(f"rebuilt {args.catalog}: {before / 1e6:.1f} MB before, {after / 1e6:.1f} MB after")


if __name__ == "__main__":
    main()
