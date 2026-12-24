"""Writes a plain SQLite file, in a process of its own.

Once DoltLite is loaded it is the engine behind every ``sqlite3`` connection in the process, and it
writes its own format, so the plain copy is written by a fresh interpreter that never loads it:

    python -m catalog.storage.plain <out.sqlite> < tables.json

Stdin holds JSON: ``{"schema": ["create table …;", "create index …;"], "tables": [{"name": …,
"columns": […], "rows": [[…]]}]}``. The schema is created first, exactly as given, then each table's
rows are inserted.
"""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from catalog.storage.sql import identifier, identifiers

#: What makes a process load DoltLite in place of SQLite.
_LOADERS = ("DYLD_INSERT_LIBRARIES", "LD_PRELOAD", "_DOLTLITE_BOOTSTRAPPED")


def write(path: str, tables: list[dict[str, Any]], schema: list[str]) -> None:
    """Writes a new plain SQLite file at ``path`` with ``schema`` and ``tables``' rows, in another process."""
    env = {key: value for key, value in os.environ.items() if key not in _LOADERS}
    data = json.dumps({"schema": schema, "tables": tables})
    subprocess.run([sys.executable, "-m", "catalog.storage.plain", path], input=data, text=True, env=env, check=True)


def _write(path: str, data: dict[str, Any]) -> None:
    Path(path).unlink(missing_ok=True)
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("begin")
    for statement in data["schema"]:
        db.execute(statement)
    for table in data["tables"]:
        if table["rows"]:
            columns = identifiers(table["columns"])
            marks = ", ".join("?" for _ in table["columns"])
            db.executemany(f"insert into {identifier(table['name'])} ({columns}) values ({marks})", table["rows"])
    db.execute("commit")
    db.execute("vacuum")
    db.close()


def read(path: str, sql: str) -> list[list[Any]]:
    """The rows of a query on a plain SQLite file, read in another process."""
    env = {key: value for key, value in os.environ.items() if key not in _LOADERS}
    out = subprocess.run(
        [sys.executable, "-m", "catalog.storage.plain", "--read", path, sql],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    rows: list[list[Any]] = json.loads(out.stdout)
    return rows


if __name__ == "__main__":
    if sys.argv[1] == "--read":
        uri = f"file:{sys.argv[2]}?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            print(json.dumps([list(row) for row in db.execute(sys.argv[3])]))
    else:
        _write(sys.argv[1], json.load(sys.stdin))
