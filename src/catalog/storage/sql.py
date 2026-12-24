"""Render catalog schema names as single SQLite identifiers. Bind row values separately."""

import re
from collections.abc import Iterable

_NAME = re.compile(r"[a-z_][a-z0-9_]*")


def identifier(name: str) -> str:
    """Only the catalog's identifier grammar is valid in generated SQL."""
    if _NAME.fullmatch(name) is None:
        raise ValueError("invalid catalog SQL identifier")
    return f'"{name}"'


def identifiers(names: Iterable[str]) -> str:
    return ", ".join(identifier(name) for name in names)


def select_columns(table: str, columns: Iterable[str]) -> str:
    # Qualify the columns so SQLite cannot interpret a missing quoted column as a string.
    source = identifier(table)
    projection = ", ".join(f"{source}.{identifier(column)}" for column in columns)
    return f"select {projection} from {source}"
