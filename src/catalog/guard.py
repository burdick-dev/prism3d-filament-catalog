"""Compares a change to the reference dataset with the one it is based on.

    catalog-guard <base.db> [summary.md]

Fails when the change does not descend from the base's Dolt commit, when a color, filament or
brand disappears, or when a filament loses its data sheet record. Writes a summary of what changed,
and warns of what a run may change on purpose but a person should see: sizes, store links,
results, aliases or credits removed, and entries a source stopped listing.
"""

from catalog.db import PATH, Connection, connect, rows  # isort: skip  (loads DoltLite first)

import sys

from catalog.schema import BY_NAME

#: Tables the catalog never loses a row from.
_kept = ("brands", "filaments", "colors")

#: Tables a run may remove rows from (a store link or result a source dropped, an alias that became
#: a color's own id), which the summary warns of without failing. Sizes are kept, marked missing,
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


def guard(base_path: str, path: str = PATH) -> tuple[int, str]:
    """The exit status and the summary, for the catalog at ``path`` against the one at ``base_path``."""
    base_db = connect(base_path)
    base = str(rows(base_db, "select commit_hash from dolt_log limit 1")[0]["commit_hash"])
    base_sheets = [str(row["filament_id"]) for row in rows(base_db, "select filament_id from sheet_reads")]
    base_missing = {table: _missing(base_db, table) for table in _marked}
    base_db.close()
    db = connect(path)
    try:
        if not rows(db, "select 1 from dolt_log where commit_hash = ?", base):
            return 1, f"the change does not descend from the base's Dolt commit {base}\n"
        lines = [f"Changes since {base[:12]}:", "", "| Table | Added | Modified | Removed |", "|---|---|---|---|"]
        failures: list[str] = []
        warnings: list[str] = []
        for stat in rows(db, "select * from dolt_diff_stat(?, 'HEAD')", base):
            table = stat["table_name"]
            lines.append(f"| {table} | {stat['rows_added']} | {stat['rows_modified']} | {stat['rows_deleted']} |")
            if table in _kept and int(stat["rows_deleted"]) > 0:
                failures.append(f"{stat['rows_deleted']} rows removed from {table}")
            if table in _reported and int(stat["rows_deleted"]) > 0:
                warnings.append(f"{stat['rows_deleted']} rows removed from {table}")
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
        if warnings:
            lines += ["", *(f"- ⚠️ {warning}" for warning in warnings)]
        lines += ["", "\n".join(f"- ❌ {failure}" for failure in failures) if failures else "All guards pass."]
        return (1 if failures else 0), "\n".join(lines) + "\n"
    finally:
        db.close()


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("usage: catalog-guard <base.db> [summary.md]")
    status, text = guard(args[0])
    if status and text.startswith("the change does not descend"):
        print(text, end="", file=sys.stderr)
        sys.exit(status)
    print(text)
    if len(args) > 1:
        with open(args[1], "a", encoding="utf-8") as summary:
            summary.write(text)
    sys.exit(status)


if __name__ == "__main__":
    main()
