"""Reads one brand's technical data sheets into catalog.db, as one Dolt commit.

    catalog-scrape <ofdb all.json> [brand]

The sheets come from the links in the Open Filament Database snapshot given, and, for filaments it
links none for, from targets/<brand>.json. Every one is fetched and read again now, one at a time with
a pause between them: run it for a new reader's first run, or to apply a reader's change at once. The
scheduled collect run (catalog-collect) does the same for the stale sheets of every brand. A reading that
is the filament's record apart from its date leaves the record as it is. Every value passes the checks
in catalog.datasheets.checks before it is written; one that fails is held back under ``unparsed``,
with why.
"""

from catalog.storage.dolt import (  # isort: skip  (loads DoltLite first)
    PATH,
    Connection,
    commit,
    held_reasons,
    held_sheets,
    hold_run,
    squash,
    only_dates_changed,
    open_catalog,
    put_held_sha256,
    put_sheet_checks,
    records,
    replace_records,
    require_clean,
    sheet_checks,
)

import argparse
import datetime
import json
from collections.abc import Mapping
from contextlib import closing

from catalog import errata
from catalog.datasheets.checks import OfdbFilament
from catalog.datasheets.readers import READERS
from catalog.datasheets.refresh import UNCHANGED, Checked, Key, LastCheck, check_sheets
from catalog.datasheets.targets import Snapshot, brand_targets
from catalog.storage import tables
from catalog.storage.schema import migrate


def _today() -> str:
    return datetime.datetime.now(datetime.UTC).date().isoformat()


def last_checks(db: Connection) -> dict[Key, LastCheck]:
    """When each filament's sheet was last checked, as catalog.db records it."""
    held, why = held_sheets(db), held_reasons(db)
    return {
        where: LastCheck(at, sha, failed, where in held, held.get(where), why.get(where))
        for where, (at, sha, failed) in sheet_checks(db).items()
    }


def by_id(snapshot: Snapshot) -> Mapping[str, OfdbFilament]:
    """The snapshot's filaments by id, for the checks."""
    return {filament["id"]: filament for filament in snapshot.get("filaments") or []}


def write_checked(db: Connection, checked: list[Checked]) -> tuple[list[str], bool]:
    """Writes each sheet's new record and when it was checked. The caller holds the transaction.
    Returns the records refused, one for a filament another brand's record holds, and whether why a
    sheet was held back whole changed, which is more than a date (catalog.storage.dolt.put_sheet_checks)."""
    fresh = [(each.target, each.record) for each in checked if each.record is not None]
    refused: list[str] = []
    for index, error in replace_records(db, [record for _, record in fresh]):
        target, _ = fresh[index]
        refused.append(f"{target.brand} {target.name}: refused: {error}")
    held = put_sheet_checks(
        db, [(c.target.filament, c.target.url, c.checked_at, c.sha256, c.failure, c.held_back) for c in checked]
    )
    # A check that failed keeps the bytes it held back before, as it keeps why.
    kept = [(c.target.filament, c.target.url, c.held_sha256) for c in checked if c.failure is None]
    return refused, put_held_sha256(db, kept) or held


def summary(checked: list[Checked], refused: list[str]) -> list[str]:
    """What a run's sheet checks came to, and every sheet that could not be fetched or read."""
    failed = [each for each in checked if each.failure is not None]
    unchanged = sum(each.note == UNCHANGED for each in checked)
    read = sum(each.record is not None for each in checked) - len(refused)
    held = sum(each.record is None and each.failure is None and each.note != UNCHANGED for each in checked)
    lines = [
        f"sheets: {len(checked)} checked, {unchanged} unchanged, {read} read again, "
        f"{held} held back, {len(refused)} refused, {len(failed)} failed"
    ]
    lines += refused
    lines += [f"failed: {each.target.brand} {each.target.name} <{each.target.url}>: {each.failure}" for each in failed]
    return lines


def scrape_brand(snapshot: Snapshot, brand: str, path: str | None = None) -> str | None:
    """Reads every sheet of ``brand`` into the catalog at ``path``, and returns the commit. ERRATA.md
    beside the catalog is written from what it then holds."""
    if brand not in READERS:
        raise SystemExit(f"no reader for {brand}; known: {', '.join(READERS)}")
    with hold_run(*([path] if path else [])):
        made = _scrape(snapshot, brand, path)
        if made is not None:
            # The commit is the catalog's only one but its creation: git keeps its history.
            made = squash(path or PATH)
        errata.write(path or PATH)
        return made


def _write(db: Connection, checked: list[Checked]) -> tuple[list[str], bool]:
    """Writes what the sheet checks found in one transaction, and commits it. Answers the records
    refused, and whether anything was committed: a run that changed only when things were checked is
    rolled back, so a day on which nothing else changed makes no commit."""
    db.execute("begin")
    try:
        migrate(db)
        # A catalog a scrape migrates loses what a retired source made, as a collect's does.
        tables.drop_retired(db)
        refused, reasons = write_checked(db, checked)
        _put_errata(db, checked)
        if only_dates_changed(db) and not reasons:
            db.execute("rollback")
            return refused, False
    except BaseException:
        db.execute("rollback")
        raise
    db.execute("commit")
    return refused, True


def _put_errata(db: Connection, checked: list[Checked]) -> None:
    """The errata of the filaments checked, each brand's apart, so ERRATA.md shows them before the next
    collect (catalog.storage.tables.put_errata)."""
    for brand in sorted({each.target.brand for each in checked}):
        tables.put_errata(db, [each.target.filament for each in checked if each.target.brand == brand], brand)


def _scrape(snapshot: Snapshot, brand: str, path: str | None) -> str | None:
    with closing(open_catalog(*([path] if path else []))) as db:
        require_clean(db)
        today = _today()
        chosen = brand_targets(snapshot, brand)
        held = {record["filament"]: record for record in records(db)}
        checked = check_sheets(chosen, last_checks(db), by_id(snapshot), today, held=held)
        refused, changed = _write(db, checked)
        for line in summary(checked, refused):
            print(line)
        return commit(db, f"Read {brand}'s data sheets on {today}") if changed else None


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-scrape", description=__doc__.split("\n\n")[0])
    parser.add_argument("snapshot", help="the Open Filament Database's all.json")
    parser.add_argument("brand", nargs="?", default="Bambu Lab", help="the brand whose sheets to read")
    args = parser.parse_args()
    with open(args.snapshot, encoding="utf-8") as file:
        snapshot: Snapshot = json.load(file)
    hash = scrape_brand(snapshot, args.brand)
    print(f"committed {hash}" if hash else "nothing changed")


if __name__ == "__main__":
    main()
