"""Decide whether the checked-out commit is due a release, and under which tag.

Prints ``tag=catalog-<version>`` when catalog.db differs from the last release's, and nothing on stdout
when it does not. Exits 1 when the published format changed since then: Prism3D reads exactly one
format, so such a release goes with a change to Prism3D and is tagged by hand.

A version is ``YYYY.M.R``, as Prism3D's are (its ADR 0032): the year and month in UTC, and the release's
number within the month, from 0.
"""

import datetime
import re
import subprocess
import sys
from pathlib import Path

CATALOG = "catalog.db"
SCHEMA = "src/catalog/export/catalog.sqlite.sql"
PUBLISH = ".github/workflows/publish.yml"
_calendar = re.compile(r"catalog-([1-9][0-9]{3})\.([1-9]|1[0-2])\.(0|[1-9][0-9]*)")
# Catalogs were numbered 1, 2, 3… before they had calendar versions, and named for their date and the
# day's count (catalog-2026.12.12.4) before that. Those four-part ones are never the last release.
_numbered = re.compile(r"catalog-([1-9][0-9]*)")
_artifact_type = re.compile(r"application/vnd\.burdick-dev\.filament-catalog\.v[0-9]+")


class FormatChanged(Exception):
    """The published format is not the last release's."""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


Version = tuple[int, int, int]


def _version(tag: str) -> Version | None:
    found = _calendar.fullmatch(tag)
    return (int(found[1]), int(found[2]), int(found[3])) if found else None


def last_release(tags: list[str]) -> str | None:
    """The tag with the newest calendar version, or the highest number while there is none, or ``None``."""
    dated = [(version, tag) for tag in tags if (version := _version(tag))]
    numbered = [(int(found[1]), tag) for tag in tags if (found := _numbered.fullmatch(tag))]
    if dated:
        return max(dated)[1]
    return max(numbered)[1] if numbered else None


def following(last: str, today: datetime.date) -> str:
    """The tag after ``last``: the month's first, or the next in ``last``'s month. Never an earlier one,
    whatever the clock says."""
    first = (today.year, today.month, 0)
    before = _version(last)
    year, month, release = first if before is None or before < first else (before[0], before[1], before[2] + 1)
    return f"catalog-{year}.{month}.{release}"


def _artifact_types(repo: Path, ref: str) -> set[str]:
    return set(_artifact_type.findall(_git(repo, "show", f"{ref}:{PUBLISH}")))


def next_tag(repo: Path, today: datetime.date) -> str | None:
    """The tag HEAD is due, or ``None`` when its catalog.db is the last release's."""
    last = last_release(_git(repo, "tag", "--list").splitlines())
    if last is None:
        raise ValueError("no catalog-<version> tag to count from; was the repository fetched with its tags?")
    released = f"refs/tags/{last}"

    def same(path: str) -> bool:
        return _git(repo, "rev-parse", f"{released}:{path}") == _git(repo, "rev-parse", f"HEAD:{path}")

    if same(CATALOG):
        return None
    if not same(SCHEMA) or _artifact_types(repo, released) != _artifact_types(repo, "HEAD"):
        raise FormatChanged(f"the published format changed since {last}")
    return following(last, today)


def main() -> int:
    try:
        tag = next_tag(Path.cwd(), datetime.datetime.now(datetime.UTC).date())
    except FormatChanged as changed:
        print(
            f"::error::{changed}. Prepare Prism3D for it, then push catalog-<version> by hand.",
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
