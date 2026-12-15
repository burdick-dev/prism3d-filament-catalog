"""Compares a change to the reference dataset with the one it is based on, for catalog-guard.

Compares the rows the two hold, by key, not their Dolt commits: catalog.db keeps no history, git
does (catalog.storage.dolt.squash). Fails when an id a saved spool can hold stops resolving, when a
color, filament or brand disappears, or when a filament loses its data sheet record. A filament
whose colors are all still there, under other filaments, may go, as
catalog.storage.tables.drop_emptied removes it: the summary warns of it. Writes a summary of what
changed, and warns of what a run may change on purpose but a person should see: sizes, store links,
results, aliases or credits removed, entries a source stopped listing, and the rows a retired source
made, which go with every id it gave (catalog.storage.tables.drop_retired).

The ids are Prism3D's contract: every id that found a color in the base, a color's own or an alias,
must find one in the change, by the README's lookup (``color_aliases`` first, then ``colors``). An
alias may become a color's own id, or follow its color to the id it has now; it may not lead nowhere.
The row counts explain a change; this lookup is what enforces it.
"""

from dataclasses import dataclass

from catalog.jsontext import dumps
from catalog.sources import RETIRED
from catalog.storage.dolt import PATH, Connection, read_committed, rows, table_rows
from catalog.storage.schema import BY_NAME
from catalog.storage.tables import retired_ids

#: Tables the catalog never loses a row from.
_kept = ("brands", "filaments", "colors")

#: Tables a run may remove rows from (a store link or result a source dropped, an alias that became
#: a color's own id), which the summary warns of without failing; an alias whose id then resolves to
#: nothing fails on its own, by :func:`resolving`. Sizes are kept, marked missing,
#: but a size whose weight or diameter a source corrects is a removal and an addition.
_reported = ("sizes", "store_links", "measurements", "color_aliases", "sources")

#: Tables whose rows a source can stop listing, marked with ``missing_since``.
_marked = ("brands", "filaments", "colors", "sizes")


def _missing(db: Connection, table: str) -> set[tuple[object, ...]]:
    """The keys of ``table``'s rows marked missing, under the column's name before or after the merge."""
    columns = {str(row["name"]) for row in rows(db, f"select name from pragma_table_info('{table}')")}
    key = BY_NAME[table].key
    for column in ("missing_since", "missing_from_ofdb_since"):
        if column in columns:
            found = rows(db, f"select {', '.join(key)} from {table} where {column} is not null")
            return {tuple(row[name] for name in key) for row in found}
    return set()


def _tables(db: Connection) -> set[str]:
    return {str(row["name"]) for row in rows(db, "select name from sqlite_master where type = 'table'")}


def resolving(db: Connection, housed: bool = False) -> set[str]:
    """Every id the README's lookup finds a color for: an alias leads to its color, which must be
    there; any other id must be a color's own. With ``housed``, only a color whose filament is there
    counts, as the published index finds it."""
    tables = _tables(db)
    query = "select c.id from colors c join filaments f on f.id = c.filament_id" if housed else "select id from colors"
    colors = {str(row["id"]) for row in rows(db, query)} if "colors" in tables else set()
    aliases: dict[str, str] = {}
    if "color_aliases" in tables:
        aliases = {
            str(row["alias"]): str(row["color_id"]) for row in rows(db, "select alias, color_id from color_aliases")
        }
    return {id for id in colors | aliases.keys() if aliases.get(id, id) in colors}


@dataclass(frozen=True)
class _Retired:
    """What a retired source made in the base: the ids of its brands, filaments and colors, and every
    id that resolved only through it, a color's own or an alias it gave. Those may go."""

    rows: dict[str, set[str]]
    ids: set[str]


def _retired(db: Connection) -> _Retired:
    """What a retired source made in ``db``; nothing in a catalog made before rows named their origin."""
    retired = dumps(sorted(RETIRED))
    made = {table: _made(db, table, retired) for table in _kept}
    aliases: set[str] = set()
    if "source" in _columns(db, "color_aliases"):
        found = rows(
            db,
            "select alias from color_aliases where source in (select value from json_each(?))"
            " or color_id in (select value from json_each(?))",
            retired,
            dumps(sorted(made["colors"])),
        )
        aliases = {str(row["alias"]) for row in found}
    return _Retired(made, made["colors"] | aliases | retired_ids(db))


def _made(db: Connection, table: str, retired: str) -> set[str]:
    """The ids of ``table``'s rows a retired source made."""
    if "origin" not in _columns(db, table):
        return set()
    found = rows(db, f"select id from {table} where origin in (select value from json_each(?))", retired)
    return {str(row["id"]) for row in found}


def _columns(db: Connection, table: str) -> set[str]:
    return {str(row["name"]) for row in rows(db, "select name from pragma_table_info(?)", table)}


def colors_by_filament(db: Connection) -> dict[str, set[str]]:
    """Each filament's colors' ids, by the filament's id."""
    found: dict[str, set[str]] = {}
    for row in rows(db, "select id, filament_id from colors"):
        found.setdefault(str(row["filament_id"]), set()).add(str(row["id"]))
    return found


def emptied(gone: set[str], base_colors: dict[str, set[str]], colors: set[str]) -> set[str]:
    """The filaments of ``gone`` whose colors in the base are all among ``colors``, the ids that
    still find a color of a filament that is there, or that a retired source made and took with it:
    each went elsewhere, so the filament went with nothing in it (catalog.storage.tables.drop_emptied)."""
    return {filament for filament in gone if base_colors.get(filament, set()) <= colors}


def _removed(
    base: dict[str, set[str]],
    base_colors: dict[str, set[str]],
    db: Connection,
    retired: _Retired,
    failures: list[str],
) -> list[str]:
    """Fails for each brand, filament or color the base had that is gone, unless a retired source made
    it, or, for a color, its id is now an alias, or, for a filament, its colors all went to other
    filaments; answers the warnings."""
    warnings: list[str] = []
    aliased = {str(row["alias"]) for row in rows(db, "select alias from color_aliases")}
    # A color still found, by its id or an alias, under a filament that is there; or one a retired
    # source made, which went with it (catalog.storage.tables.drop_retired).
    colors = resolving(db, housed=True) | retired.rows["colors"]
    for table in _kept:
        gone = base[table] - {str(row["id"]) for row in rows(db, f"select id from {table}")}
        made = gone & retired.rows[table]
        moved = (gone - made) & aliased if table == "colors" else set()
        empty = emptied(gone - made, base_colors, colors) if table == "filaments" else set()
        lost = sorted(gone - made - moved - empty)
        if lost:
            failures.append(f"{len(lost)} {table} removed: {', '.join(lost[:20])}")
        if moved:
            warnings.append(f"{len(moved)} colors removed, each id now an alias of the color it is")
        if empty:
            warnings.append(f"{len(empty)} filaments removed whose colors all went to other filaments")
        if made:
            ids = ", with the ids it gave" if table == "colors" else ""
            warnings.append(f"{len(made)} {table} a retired source made removed{ids}")
    return warnings


def _ids(base: set[str], retired: set[str], now: set[str]) -> list[str]:
    """Fails each id that resolved in the base and resolves to nothing now, unless a retired source
    gave it; and each id a retired source gave that finds a color again."""
    failures = []
    unresolved = sorted(base - retired - now)
    if unresolved:
        shown = ", ".join(unresolved[:20]) + (f" and {len(unresolved) - 20} more" if len(unresolved) > 20 else "")
        failures.append(f"{len(unresolved)} color ids that resolved no longer do: {shown}")
    # An id a retired source gave leads nowhere from now on: never to another color.
    reassigned = sorted(retired & now)
    if reassigned:
        failures.append(f"{len(reassigned)} ids a retired source gave find a color again: {', '.join(reassigned[:20])}")
    return failures


def _report_diff_stats(
    before: dict[str, dict[str, str]], after: dict[str, dict[str, str]], lines: list[str]
) -> list[str]:
    """Append a row for each table whose rows differ, by key (catalog.storage.dolt.table_rows), and
    return the warnings of rows removed from tables a run may remove rows from."""
    warnings: list[str] = []
    for table in sorted(before.keys() | after.keys()):
        old, new = before.get(table, {}), after.get(table, {})
        added, removed = len(new.keys() - old.keys()), len(old.keys() - new.keys())
        modified = sum(1 for key in new.keys() & old.keys() if new[key] != old[key])
        if added or removed or modified:
            lines.append(f"| {table} | {added} | {modified} | {removed} |")
        if table in _reported and removed:
            warnings.append(f"{removed} rows removed from {table}")
    return warnings


def guard(base_path: str, path: str = PATH) -> tuple[int, str]:
    """The exit status and the summary, for the catalog at ``path`` against the one at ``base_path``."""
    with read_committed(base_path) as committed:
        base_db, base = committed.db, committed.commit
        base_sheets = [str(row["filament_id"]) for row in rows(base_db, "select filament_id from sheet_reads")]
        base_missing = {table: _missing(base_db, table) for table in _marked}
        base_ids = resolving(base_db)
        base_rows = {table: {str(row["id"]) for row in rows(base_db, f"select id from {table}")} for table in _kept}
        base_colors = colors_by_filament(base_db)
        retired = _retired(base_db)
        before = table_rows(base_db)
    with read_committed(path) as committed:
        db = committed.db
        lines = [f"Changes since {base[:12]}:", "", "| Table | Added | Modified | Removed |", "|---|---|---|---|"]
        failures: list[str] = []
        warnings = _report_diff_stats(before, table_rows(db), lines)
        warnings += _removed(base_rows, base_colors, db, retired, failures)
        for table in _marked:
            # Rows a source listed again do not offset rows newly missing.
            newly = len(_missing(db, table) - base_missing.get(table, set()))
            if newly > 0:
                warnings.append(f"{newly} more {table} no source lists any more (kept, marked missing)")
        # A sheet read again replaces its row, so a removed row is a loss only when its filament has none left.
        held = {str(row["filament_id"]) for row in rows(db, "select filament_id from sheet_reads")}
        lost = [id for id in base_sheets if id not in held]
        if lost:
            failures.append(f"data sheet records removed for {', '.join(lost)}")
        failures += _ids(base_ids, retired.ids, resolving(db))
        if warnings:
            lines += ["", *(f"- ⚠️ {warning}" for warning in warnings)]
        lines += ["", "\n".join(f"- ❌ {failure}" for failure in failures) if failures else "All guards pass."]
        return (1 if failures else 0), "\n".join(lines) + "\n"
