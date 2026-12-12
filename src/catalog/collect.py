"""Collects one source into the reference dataset: the Open Filament Database snapshot.

    catalog-collect <ofdb.json> [today]

An entry OFDB no longer lists is kept and marked with the day it went missing.
"""

from catalog.db import PATH, commit, dumps, hold_run, open_catalog, require_clean, rows  # isort: skip  (loads DoltLite first)

import datetime
import json
import sys
from typing import Any, NotRequired, TypedDict


class _Brand(TypedDict):
    id: str
    name: NotRequired[str]


class _Filament(TypedDict):
    id: str
    brand_id: NotRequired[str]
    name: NotRequired[str]
    material: NotRequired[str]


class _Variant(TypedDict):
    id: str
    filament_id: NotRequired[str]
    name: NotRequired[str]
    color_hex: NotRequired[Any]


class Ofdb(TypedDict):
    brands: list[_Brand]
    filaments: list[_Filament]
    variants: list[_Variant]


#: More colors than this going missing at once is a broken snapshot, not OFDB's own changes.
MOST_MISSING = 0.02


class Refused(Exception):
    """A snapshot that would lose too much of the catalog."""


def _given(value: str | None, default: str) -> str:
    """``value`` as OFDB gives it, or ``default`` where it gives none or null."""
    return default if value is None else value


def collect_ofdb(ofdb: Ofdb, today: str, path: str = PATH) -> str | None:
    """Collects ``ofdb`` into the catalog at ``path`` as one commit, and returns it."""
    with hold_run(path):
        return _collect(ofdb, today, path)


def _collect(ofdb: Ofdb, today: str, path: str) -> str | None:
    db = open_catalog(path)
    try:
        require_clean(db)
        listed = {variant["id"] for variant in ofdb["variants"]}
        known = [str(row["id"]) for row in rows(db, "select id from colors where missing_from_ofdb_since is null")]
        gone = [id for id in known if id not in listed]
        if not listed or len(gone) > max(50, len(known) * MOST_MISSING):
            raise Refused(f"refusing a snapshot that lists {len(listed)} colors and drops {len(gone)} of {len(known)}")
        db.execute("begin")
        db.executemany(
            "insert into brands values (?, ?) on conflict (id) do update set name = excluded.name "
            "where name <> excluded.name",
            [(brand["id"], _given(brand.get("name"), brand["id"])) for brand in ofdb["brands"]],
        )
        db.executemany(
            """insert into filaments values (?, ?, ?, ?) on conflict (id) do update set
                 brand_id = excluded.brand_id, name = excluded.name, material = excluded.material
               where (brand_id, name, material) is not (excluded.brand_id, excluded.name, excluded.material)""",
            [
                (
                    filament["id"],
                    _given(filament.get("brand_id"), ""),
                    _given(filament.get("name"), ""),
                    filament.get("material"),
                )
                for filament in ofdb["filaments"]
            ],
        )
        db.executemany(
            """insert into colors values (?, ?, ?, ?, null) on conflict (id) do update set
                 filament_id = excluded.filament_id, name = excluded.name, hex = excluded.hex,
                 missing_from_ofdb_since = null
               where (filament_id, name, hex, missing_from_ofdb_since)
                 is not (excluded.filament_id, excluded.name, excluded.hex, null)""",
            [
                (
                    variant["id"],
                    _given(variant.get("filament_id"), ""),
                    variant.get("name"),
                    _hex(variant.get("color_hex")),
                )
                for variant in ofdb["variants"]
            ],
        )
        db.executemany("update colors set missing_from_ofdb_since = ? where id = ?", [(today, id) for id in gone])
        db.execute(
            "insert into checks values ('ofdb', ?) on conflict (source) do update set checked_at = excluded.checked_at",
            (today,),
        )
        db.execute("commit")
        return commit(db, f"Collect the Open Filament Database on {today}")
    finally:
        db.close()


def _hex(value: object) -> str:
    """A color's hex as OFDB gives it: a string as it is, anything else as its JSON."""
    return value if isinstance(value, str) else dumps(value)


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("usage: catalog-collect <ofdb.json> [today]")
    today = args[1] if len(args) > 1 else datetime.datetime.now(datetime.UTC).date().isoformat()
    with open(args[0], encoding="utf-8") as file:
        hash = collect_ofdb(json.load(file), today)
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
