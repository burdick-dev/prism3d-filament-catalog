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


_decoder = json.JSONDecoder(parse_constant=_not_json)


def loads(text: str) -> Any:
    """Strict JSON: NaN and Infinity, which Python would otherwise accept, are refused."""
    # Reuse the strict decoder for catalog text; keep json.loads' handling of other inputs and BOMs.
    if type(text) is str and not text.startswith("\ufeff"):
        return _decoder.decode(text)
    return json.loads(text, parse_constant=_not_json)
