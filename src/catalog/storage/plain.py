"""Writes a plain SQLite file, in a process of its own.

Once DoltLite is loaded it is the engine behind every ``sqlite3`` connection in the process, and it
writes its own format, so the plain copy is written by a fresh interpreter that never loads it:

    python -m catalog.storage.plain <out.sqlite> < tables.json

The tables come on stdin as JSON: ``[{"sql": "create table …", "name": …, "columns": […], "rows": [[…]]}]``.
"""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

#: What makes a process load DoltLite in place of SQLite.
_LOADERS = ("DYLD_INSERT_LIBRARIES", "LD_PRELOAD", "_DOLTLITE_BOOTSTRAPPED")


def write(path: str, tables: list[dict[str, Any]]) -> None:
    """Writes ``tables`` to a new plain SQLite file at ``path``, in another process."""
    env = {key: value for key, value in os.environ.items() if key not in _LOADERS}
    subprocess.run(
        [sys.executable, "-m", "catalog.storage.plain", path], input=json.dumps(tables), text=True, env=env, check=True
    )


def _write(path: str, tables: list[dict[str, Any]]) -> None:
    Path(path).unlink(missing_ok=True)
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("begin")
    for table in tables:
        db.execute(table["sql"])
        if table["rows"]:
            columns = ", ".join(f'"{column}"' for column in table["columns"])
            marks = ", ".join("?" for _ in table["columns"])
            db.executemany(f'insert into "{table["name"]}" ({columns}) values ({marks})', table["rows"])
    db.execute("commit")
    db.execute("vacuum")
    db.close()


def read(path: str, sql: str) -> list[list[Any]]:
    """The rows of a query on a plain SQLite file, read in another process. For tests."""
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
