"""Compares a change to the reference dataset with the one it is based on.

    catalog-guard <base.db> [summary.md]

Fails when the change does not descend from the base's Dolt commit, or when a color, filament or
brand disappears. Writes a summary of what changed.
"""

from catalog.db import PATH, connect, rows  # isort: skip  (loads DoltLite first)

import sys

#: Tables the catalog never loses a row from.
_kept = ("brands", "filaments", "colors")


def guard(base_path: str, path: str = PATH) -> tuple[int, str]:
    """The exit status and the summary, for the catalog at ``path`` against the one at ``base_path``."""
    base_db = connect(base_path)
    base = str(rows(base_db, "select commit_hash from dolt_log limit 1")[0]["commit_hash"])
    base_db.close()
    db = connect(path)
    try:
        if not rows(db, "select 1 from dolt_log where commit_hash = ?", base):
            return 1, f"the change does not descend from the base's Dolt commit {base}\n"
        lines = [f"Changes since {base[:12]}:", "", "| Table | Added | Modified | Removed |", "|---|---|---|---|"]
        failures: list[str] = []
        for stat in rows(db, "select * from dolt_diff_stat(?, 'HEAD')", base):
            table = stat["table_name"]
            lines.append(f"| {table} | {stat['rows_added']} | {stat['rows_modified']} | {stat['rows_deleted']} |")
            if table in _kept and int(stat["rows_deleted"]) > 0:
                failures.append(f"{stat['rows_deleted']} rows removed from {table}")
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
