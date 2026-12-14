"""The errata of whole sheets: one a filament links that was held back whole when last checked, or that
could not be fetched or read, from ``sheet_checks``.

Each names the sheet and why, and no property or value. The record a filament had before is kept, its
values still in the catalog, so the erratum says so, and from what day. These ship in the ``errata``
table after the filament's held-back values, and ERRATA.md lists them apart; they are what a workflow
reads to open an issue for a broken link or a sheet no reader can read.
"""

from dataclasses import dataclass

from catalog.jsontext import loads
from catalog.merge.model import Erratum
from catalog.storage.dolt import Connection, rows

#: Each kind of a whole sheet's erratum, and how it reads.
KINDS = {
    "sheet_held_back": "held back whole",
    "not_fetched": "not fetched",
    "not_read": "not read",
}

#: Whole sheets' errata come from the filament's own sheet, as the catalog's other errata do.
SOURCE = "maker"


@dataclass(frozen=True)
class SheetErratum:
    """A whole sheet's erratum and the filament it is of, which the catalog may lack."""

    filament_id: str
    erratum: Erratum


def sheet_errata(db: Connection) -> list[SheetErratum]:
    """Every whole sheet's erratum, by filament and then sheet: a sheet held back whole, and one whose
    last check failed. A check that failed keeps why the sheet was held back before, so a sheet may have
    both."""
    if not _has(db, "sheet_checks", "held_back"):
        return []
    kept = _kept(db)
    found: list[SheetErratum] = []
    for row in rows(
        db,
        "select filament_id, url, failure, held_back from sheet_checks "
        "where failure is not null or held_back is not null order by filament_id, url",
    ):
        filament, url = str(row["filament_id"]), str(row["url"])
        tail = kept.get(filament, "")
        if row["held_back"] is not None:
            found.append(SheetErratum(filament, _erratum(url, f"{row['held_back']}{tail}", "sheet_held_back")))
        if row["failure"] is not None:
            failure = str(row["failure"])
            kind = "not_read" if failure.startswith("not read") else "not_fetched"
            reason = failure if kind == "not_read" else f"not fetched: {failure}"
            found.append(SheetErratum(filament, _erratum(url, f"{reason}{tail}", kind)))
    return found


def by_filament(found: list[SheetErratum]) -> dict[str, list[Erratum]]:
    """``found``'s errata of each filament, in order."""
    errata: dict[str, list[Erratum]] = {}
    for each in found:
        errata.setdefault(each.filament_id, []).append(each.erratum)
    return errata


def _erratum(url: str, reason: str, kind: str) -> Erratum:
    return Erratum(None, None, None, None, None, None, reason, kind, SOURCE, url)


def _kept(db: Connection) -> dict[str, str]:
    """What each filament with a record keeps, as a reason's tail: the values read on the day it says.
    sheet_reads is made with sheet_checks, so a catalog that has one has the other."""
    kept: dict[str, str] = {}
    for row in rows(db, "select filament_id, record from sheet_reads"):
        sheet = loads(row["record"])["sheet"]
        kept[str(row["filament_id"])] = f"; the values read from {sheet['url']} on {sheet['retrieved']} are kept"
    return kept


def _has(db: Connection, table: str, column: str | None = None) -> bool:
    """Whether a catalog made before ``table`` was has it, and ``column`` in it."""
    names = {str(row["name"]) for row in rows(db, "select name from pragma_table_info(?)", table)}
    return bool(names) and (column is None or column in names)
