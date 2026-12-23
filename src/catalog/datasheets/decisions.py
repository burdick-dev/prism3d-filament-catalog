"""Whether a sheet is a filament's, as a person decided it, for the sheets whose title does not say.

A sheet is held back when its title is not its filament's (catalog.datasheets.targets.for_filament),
and some of those only a person can settle: a "Translucent PETG" linking the maker's "PETG" sheet may
be the same material or another. Each decision is kept in decisions/<brand>.json with the evidence
for it, word for word, and reviewed as a pull request. It is for one filament and one sheet, by the
sheet's sha256, so a sheet the maker changes is asked about again. A sheet it says is the filament's
still passes every check of its values.
"""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import NotRequired, TypedDict


class Evidence(TypedDict):
    """What a decision rests on: the page or sheet that says it, and its words."""

    url: str
    quote: str


class Decision(TypedDict):
    """Whether one sheet is one filament's, and why."""

    filament: str
    #: The filament's name, for whoever reads the file.
    name: str
    #: Where the sheet was, for whoever reads the file: the sha256 is what is matched.
    url: str
    sha256: str
    covers: bool
    #: The filament's column, for a sheet for a product line whose columns its name does not pick
    #: from (catalog.datasheets.record.Columns).
    column: NotRequired[str]
    why: str
    evidence: list[Evidence]


#: Where the decisions are kept, one file per brand, named as targets/ names them.
DECISIONS = Path("decisions")


def decisions_in(path: Path) -> list[Decision]:
    """The decisions in a brand's file; none when it has no file."""
    found: list[Decision] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return found


def decided(decisions: Iterable[Decision], sha256: str) -> Decision | None:
    """The decision on the sheet with this fingerprint, of one filament's ``decisions``, if there is one."""
    return next((decision for decision in decisions if decision["sha256"] == sha256), None)
