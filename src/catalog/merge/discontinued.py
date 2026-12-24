"""The filaments we found discontinued ourselves, for those the Open Filament Database does not mark.

A maker that stops a filament seldom says so: it drops it from its site. Each such filament is an entry
in discontinued.json with the evidence for it, word for word, reviewed as a pull request, so it can be
proposed upstream. It only marks a filament: its values and colors stay as they are, and removing the
entry leaves what the database says.
"""

import json
from pathlib import Path
from typing import TypedDict

from catalog.merge.model import Filament


class Evidence(TypedDict):
    """A page of the maker's that shows it, and its words."""

    url: str
    quote: str


class Discontinued(TypedDict):
    """One filament its maker no longer makes, and how we know."""

    filament: str
    #: The brand's and filament's names, for whoever reads the file.
    brand: str
    name: str
    why: str
    evidence: list[Evidence]
    #: ``YYYY-MM-DD``, the day the maker's pages were looked at.
    seen: str


#: Where they are kept, beside catalog.db.
DISCONTINUED = Path("discontinued.json")


def discontinued_in(path: Path = DISCONTINUED) -> list[Discontinued]:
    """The entries in ``path``; none when there is no such file."""
    found: list[Discontinued] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return found


def mark(filaments: list[Filament], entries: list[Discontinued]) -> list[str]:
    """Marks each entry's filament discontinued. Answers a note for each entry to drop: one whose
    filament is marked already, or is not in the catalog."""
    by_id = {filament.id: filament for filament in filaments}
    notes: list[str] = []
    for entry in entries:
        filament = by_id.get(entry["filament"])
        named = f"discontinued.json: {entry['brand']} {entry['name']}"
        if filament is None:
            notes.append(f"{named} is no filament a source lists; drop our entry")
        elif filament.discontinued:
            notes.append(f"{named} is marked by the Open Filament Database too; drop our entry")
        else:
            filament.discontinued = True
    return notes
