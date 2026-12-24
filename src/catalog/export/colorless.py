"""Filaments no source lists a color of, which are held back from the published files.

A spool names a color, never a filament, so a filament without one can be matched to nothing.
catalog.db keeps it, for a source may list its colors yet: it is published with the first one. Until
then ERRATA.md lists it, as something to send to the source that lists it (#164).
"""

import re
from typing import Any

from catalog.storage.dolt import Connection, rows

#: The filaments that are published, as SQL that selects their ids.
PUBLISHED_FILAMENTS = "select filament_id from colors"

#: The rows published of each table that names a filament or a brand; every row of any other table is.
PUBLISHED_ROWS = {
    "brands": f"id in (select brand_id from filaments where id in ({PUBLISHED_FILAMENTS}))",
    "filaments": f"id in ({PUBLISHED_FILAMENTS})",
    "measurements": f"filament_id in ({PUBLISHED_FILAMENTS})",
    "errata": f"filament_id in ({PUBLISHED_FILAMENTS})",
    "sheet_reads": f"filament_id in ({PUBLISHED_FILAMENTS})",
}

_color_word = re.compile(
    r"\b(?:beige|black|blue|bronze|brown|copper|cyan|gold|gray|green|grey|magenta|orange|pink|purple|red"
    r"|silver|teal|violet|white|yellow)\b",
    re.IGNORECASE,
)


def colorless(db: Connection) -> list[dict[str, Any]]:
    """Every filament with no color, by brand and name, and how many of its brand's filaments of its
    material (``others``) have one. A catalog made before the merge does not say what listed a filament:
    all of its are the Open Filament Database's (catalog.storage.schema.migrate)."""
    found = rows(
        db,
        f"""select f.*, b.name brand, f.name filament, f.id filament_id,
              (select count(*) from filaments o where o.brand_id = f.brand_id and o.material = f.material
                 and o.id in ({PUBLISHED_FILAMENTS})) others
            from filaments f join brands b on b.id = f.brand_id
            where f.id not in ({PUBLISHED_FILAMENTS})
            order by lower(b.name), b.name, lower(f.name), f.name, f.id""",
    )
    return [{**row, "origin": row.get("origin", "ofdb")} for row in found]


def hint(row: dict[str, Any]) -> str:
    """What a person should look at first in a filament :func:`colorless` found: whether it is a product
    whose colors are missing, or an entry its source should rename or merge."""
    if _color_word.search(str(row["filament"])):
        return "its name has a color in it: it may be a color of another filament"
    if row["others"]:
        filaments = "filament" if row["others"] == 1 else "filaments"
        return f"its brand has {row['others']} other {row['material']} {filaments} with colors: it may repeat one"
    return "its colors are missing"
