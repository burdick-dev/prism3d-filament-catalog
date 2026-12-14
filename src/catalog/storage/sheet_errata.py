"""The errata of whole sheets: one a filament links that was held back whole when last checked, or that
could not be fetched or read, from ``sheet_checks``.

Each names the sheet and why, and no property or value. The record a filament had before is kept, its
values still in the catalog, so the erratum says so, and from what day. These ship in the ``errata``
table after the filament's held-back values, and ERRATA.md lists them apart; they are what a workflow
reads to open an issue for a broken link or a sheet no reader can read.
"""

import re
from dataclasses import dataclass

from catalog.jsontext import loads
from catalog.merge.model import Erratum
from catalog.storage.dolt import Connection, failure_kind, rows

#: Each kind of a whole sheet's erratum, and how it reads.
KINDS = {
    "sheet_held_back": "held back whole",
    "not_fetched": "not fetched",
    "not_read": "not read",
}

#: Whole sheets' errata come from the filament's own sheet, as the catalog's other errata do.
SOURCE = "maker"
#: The longest a failure's words are published.
MOST_SAID = 300
#: An address in a failure's words, as where a redirect led, and the query or fragment it may carry.
_address = re.compile(r"([a-z][a-z0-9+.-]*://[^\s<>?#]*)[?#][^\s<>]*", re.IGNORECASE)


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
    # A check kept for a sheet no filament links now is history, not a notice (catalog.collect._forget).
    linked = " and unlinked is null" if _has(db, "sheet_checks", "unlinked") else ""
    checks = rows(
        db,
        "select filament_id, url, failure, held_back from sheet_checks "
        f"where (failure is not null or held_back is not null){linked} order by filament_id, url",
    )
    return [each for check in checks for each in _of_check(check, kept.get(str(check["filament_id"]), ""))]


def _of_check(check: dict[str, object], tail: str) -> list[SheetErratum]:
    """A sheet's check's errata: held back whole, then failed; each reason ending with ``tail``."""
    filament, url = str(check["filament_id"]), str(check["url"])
    found = []
    if check["held_back"] is not None:
        found.append(SheetErratum(filament, _erratum(url, f"{check['held_back']}{tail}", "sheet_held_back")))
    if check["failure"] is not None:
        found.append(SheetErratum(filament, _failed(url, str(check["failure"]), tail)))
    return found


def public(failure: str) -> str:
    """A failure's words as they may be published: an endpoint chooses some of them, as where a refused
    redirect led or an error's message, so every address, whatever its scheme, loses its query and
    fragment, which may carry private parameters, and the words are cut at ``MOST_SAID``. sheet_checks
    keeps them whole."""
    said = _address.sub(r"\1", failure)
    return said if len(said) <= MOST_SAID else said[: MOST_SAID - 1] + "…"


def _failed(url: str, failure: str, tail: str) -> Erratum:
    """A sheet that could not be read, its reader having failed on it, or else could not be fetched."""
    failure = public(failure)
    if failure_kind(failure) == "not_read":
        return _erratum(url, f"{failure}{tail}", "not_read")
    return _erratum(url, f"not fetched: {failure}{tail}", "not_fetched")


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
