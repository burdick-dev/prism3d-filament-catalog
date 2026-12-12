"""JSON as the catalog writes and reads it: the same text JavaScript's JSON.stringify writes, and
nothing JSON itself does not allow."""

import json
from typing import Any


def dumps(value: object) -> str:
    """JSON as JavaScript's JSON.stringify writes it: no spaces, and other scripts as themselves.

    A number that is not finite is refused: JSON has none.
    """
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _not_json(token: str) -> object:
    raise ValueError(f"{token} is not a JSON number")


def loads(text: str) -> Any:
    """Strict JSON: NaN and Infinity, which Python would otherwise accept, are refused."""
    return json.loads(text, parse_constant=_not_json)
