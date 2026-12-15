"""Compares a change to the reference dataset with the one it is based on, as CI does on each pull
request.

    catalog-guard <base.db> [summary.md]

Fails when the change does not descend from the base's Dolt commit, unless it is a rebuild of it
holding exactly its rows (catalog-rebuild), when an id a saved spool can
hold stops resolving, when a color, filament or brand disappears, or when a filament loses its data
sheet record (catalog.storage.compare). Prints a summary of what changed, and adds it to
``summary.md`` when given.
"""

from catalog.storage.dolt import PATH  # isort: skip  (loads DoltLite first)

import argparse
import sys

from catalog.storage.compare import guard


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-guard", description=__doc__.split("\n\n")[0])
    parser.add_argument("base", help="the catalog.db the change is based on, such as main's")
    parser.add_argument("summary", nargs="?", help="a file to add the summary to, such as $GITHUB_STEP_SUMMARY")
    args = parser.parse_args()
    status, text = guard(args.base, PATH)
    if status and text.startswith("the change does not descend"):
        print(text, end="", file=sys.stderr)
        sys.exit(status)
    print(text)
    if args.summary is not None:
        with open(args.summary, "a", encoding="utf-8") as summary:
            summary.write(text)
    sys.exit(status)


if __name__ == "__main__":
    main()
