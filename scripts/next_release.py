"""Decide whether the checked-out commit is due a release, and under which tag.

Prints ``tag=catalog-<number>`` when catalog.db differs from the last release's, and nothing on stdout
when it does not. Exits 1 when the published format changed since then: Prism3D reads exactly one
format, so such a release goes with a change to Prism3D and is tagged by hand.
"""

import re
import subprocess
import sys
from pathlib import Path

CATALOG = "catalog.db"
SCHEMA = "src/catalog/export/catalog.sqlite.sql"
PUBLISH = ".github/workflows/publish.yml"
# Catalogs before 1 were named for their date (catalog-2026.12.12.4) and are never the last release.
_numbered = re.compile(r"catalog-([1-9][0-9]*)")
_artifact_type = re.compile(r"application/vnd\.burdick-dev\.filament-catalog\.v[0-9]+")


class FormatChanged(Exception):
    """The published format is not the last release's."""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def last_release(tags: list[str]) -> int | None:
    """The highest number a release has, or ``None`` when there is none."""
    return max((int(found[1]) for tag in tags if (found := _numbered.fullmatch(tag))), default=None)


def _artifact_types(repo: Path, ref: str) -> set[str]:
    return set(_artifact_type.findall(_git(repo, "show", f"{ref}:{PUBLISH}")))


def next_tag(repo: Path) -> str | None:
    """The tag HEAD is due, or ``None`` when its catalog.db is the last release's."""
    last = last_release(_git(repo, "tag", "--list").splitlines())
    if last is None:
        raise ValueError("no catalog-<number> tag to count from; was the repository fetched with its tags?")
    released = f"refs/tags/catalog-{last}"

    def same(path: str) -> bool:
        return _git(repo, "rev-parse", f"{released}:{path}") == _git(repo, "rev-parse", f"HEAD:{path}")

    if same(CATALOG):
        return None
    if not same(SCHEMA) or _artifact_types(repo, released) != _artifact_types(repo, "HEAD"):
        raise FormatChanged(f"the published format changed since catalog-{last}")
    return f"catalog-{last + 1}"


def main() -> int:
    try:
        tag = next_tag(Path.cwd())
    except FormatChanged as changed:
        print(
            f"::error::{changed}. Prepare Prism3D for it, then push catalog-<number> by hand.",
            file=sys.stderr,
        )
        return 1
    if tag is None:
        print("catalog.db has not changed since the last release", file=sys.stderr)
    else:
        print(f"tag={tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
