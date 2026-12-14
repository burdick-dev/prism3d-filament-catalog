import json

import pytest

from catalog.jsontext import loads


def test_reading_the_same_json_twice_returns_independent_values() -> None:
    text = ' {"settings": [1, {"enabled": true}], "label": "°C"}\n'
    first = loads(text)
    first["settings"][1]["enabled"] = False
    assert loads(text) == {"settings": [1, {"enabled": True}], "label": "°C"}


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_json_literals_are_refused(token: str) -> None:
    with pytest.raises(ValueError, match=f"{token} is not a JSON number"):
        loads(f'{{"value": {token}}}')


def test_a_leading_bom_keeps_the_json_error_at_the_start() -> None:
    with pytest.raises(json.JSONDecodeError, match="Unexpected UTF-8 BOM") as error:
        loads("\ufeff{}")
    assert error.value.pos == 0
