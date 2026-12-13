"""Writes the published catalog from the reference dataset: the files a ``catalog-<version>`` tag
publishes (catalog.export.artifact).

    catalog-publish <out-dir> <version>

Every file is written from one Dolt commit, the catalog's HEAD when the run starts, so a commit made
during a run cannot reach one file and not another.
"""

from catalog.storage.dolt import read_committed  # isort: skip  (loads DoltLite first)

import argparse

from catalog.export import artifact


def publish(out: str, version: str, path: str | None = None) -> dict[str, str]:
    """Writes the published files to ``out`` and returns each one's sha256."""
    with read_committed(*([path] if path else [])) as committed:
        return artifact.write(committed.db, out, version)


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-publish", description=__doc__.split("\n\n")[0])
    parser.add_argument("out", help="the folder to write the files to")
    parser.add_argument("version", help="the release's version: the last release's number plus one, such as 2")
    args = parser.parse_args()
    print(f"{len(publish(args.out, args.version))} files")


if __name__ == "__main__":
    main()
