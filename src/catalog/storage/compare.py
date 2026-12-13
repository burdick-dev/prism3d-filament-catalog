"""Compares a change to the reference dataset with the one it is based on, for catalog-guard.

Fails when the change does not descend from the base's Dolt commit, when an id a saved spool can
hold stops resolving, when a color, filament or brand disappears, or when a filament loses its data
sheet record. Writes a summary of what changed, and warns of what a run may change on purpose but a
person should see: sizes, store links, results, aliases or credits removed, and entries a source
stopped listing.

The ids are Prism3D's contract: every id that found a color in the base, a color's own or an alias,
must find one in the change, by the README's lookup (``color_aliases`` first, then ``colors``). An
alias may become a color's own id, or follow its color to the id it has now; it may not lead nowhere.
The row counts explain a change; this lookup is what enforces it.
"""

from catalog.storage.dolt import PATH, Connection, read_committed, rows
from catalog.storage.schema import BY_NAME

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


def resolving(db: Connection) -> set[str]:
    """Every id the README's lookup finds a color for: an alias leads to its color, which must be
    there; any other id must be a color's own."""
    tables = _tables(db)
    colors = {str(row["id"]) for row in rows(db, "select id from colors")} if "colors" in tables else set()
    aliases: dict[str, str] = {}
    if "color_aliases" in tables:
        aliases = {
            str(row["alias"]): str(row["color_id"]) for row in rows(db, "select alias, color_id from color_aliases")
        }
    return {id for id in colors | aliases.keys() if aliases.get(id, id) in colors}


def _report_diff_stats(
    base: str, base_colors: set[str], db: Connection, failures: list[str], lines: list[str]
) -> list[str]:
    """Append the per-table diff rows and removal failures, and return removal warnings."""
    warnings: list[str] = []
    for stat in rows(db, "select * from dolt_diff_stat(?, 'HEAD')", base):
        table = stat["table_name"]
        lines.append(f"| {table} | {stat['rows_added']} | {stat['rows_modified']} | {stat['rows_deleted']} |")
        if table == "colors" and int(stat["rows_deleted"]) > 0:
            # A color whose id became an alias of the color it is still finds a color: that is
            # how a retired source's color moves to the listed one. Any other removal is a loss.
            colors = {str(row["id"]) for row in rows(db, "select id from colors")}
            aliased = {str(row["alias"]) for row in rows(db, "select alias from color_aliases")}
            gone = base_colors - colors
            lost = sorted(gone - aliased)
            if lost:
                failures.append(f"{len(lost)} colors removed: {', '.join(lost[:20])}")
            if gone & aliased:
                warnings.append(f"{len(gone & aliased)} colors removed, each id now an alias of the color it is")
        elif table in _kept and int(stat["rows_deleted"]) > 0:
            failures.append(f"{stat['rows_deleted']} rows removed from {table}")
        if table in _reported and int(stat["rows_deleted"]) > 0:
            warnings.append(f"{stat['rows_deleted']} rows removed from {table}")
    return warnings


def guard(base_path: str, path: str = PATH) -> tuple[int, str]:
    """The exit status and the summary, for the catalog at ``path`` against the one at ``base_path``."""
    with read_committed(base_path) as committed:
        base_db, base = committed.db, committed.commit
        base_sheets = [str(row["filament_id"]) for row in rows(base_db, "select filament_id from sheet_reads")]
        base_missing = {table: _missing(base_db, table) for table in _marked}
        base_ids = resolving(base_db)
        base_colors = {str(row["id"]) for row in rows(base_db, "select id from colors")}
    with read_committed(path) as committed:
        db = committed.db
        if not rows(db, "select 1 from dolt_log where commit_hash = ?", base):
            return 1, f"the change does not descend from the base's Dolt commit {base}\n"
        lines = [f"Changes since {base[:12]}:", "", "| Table | Added | Modified | Removed |", "|---|---|---|---|"]
        failures: list[str] = []
        warnings = _report_diff_stats(base, base_colors, db, failures, lines)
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
        unresolved = sorted(base_ids - resolving(db))
        if unresolved:
            shown = ", ".join(unresolved[:20]) + (f" and {len(unresolved) - 20} more" if len(unresolved) > 20 else "")
            failures.append(f"{len(unresolved)} color ids that resolved no longer do: {shown}")
        if warnings:
            lines += ["", *(f"- ⚠️ {warning}" for warning in warnings)]
        lines += ["", "\n".join(f"- ❌ {failure}" for failure in failures) if failures else "All guards pass."]
        return (1 if failures else 0), "\n".join(lines) + "\n"
