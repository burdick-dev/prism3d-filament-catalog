from collections.abc import Iterator
from pathlib import Path

import pytest

from catalog.storage.dolt import Connection, open_catalog, rows
from catalog.storage.tables import _put

COLUMNS = ["filament_id", "position", "property", "direction", "value", "plus_minus", "unit", "standard", "source"]


def measurement(filament: str, position: int, value: float) -> tuple[object, ...]:
    return (filament, position, "tensile_strength", None, value, None, "MPa", None, "ofdb")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Connection]:
    catalog = open_catalog(str(tmp_path / "catalog.db"))
    yield catalog
    catalog.close()


def test_a_table_that_keeps_no_rows_adds_changes_and_removes_only_within_the_parents_given(db: Connection) -> None:
    def put(wanted: list[tuple[object, ...]], parents: set[str]) -> tuple[int, int, int, int]:
        return _put(db, "measurements", COLUMNS, wanted, "2026-12-14", within=("filament_id", parents))

    assert put([measurement("a", 0, 1), measurement("a", 1, 2), measurement("b", 0, 3)], {"a", "b"}) == (3, 0, 0, 0)
    # "a" gets one changed and one dropped; "b" is not among the parents, so its row stays.
    assert put([measurement("a", 0, 9)], {"a"}) == (0, 1, 0, 1)
    assert [
        (r["filament_id"], r["position"], r["value"]) for r in rows(db, "select * from measurements order by 1, 2")
    ] == [
        ("a", 0, 9.0),
        ("b", 0, 3.0),
    ]


def test_a_table_that_keeps_its_rows_marks_a_missing_one_with_the_day_and_clears_it_when_it_returns(
    db: Connection,
) -> None:
    columns = ["id", "name", "origin"]
    assert _put(db, "brands", columns, [("a", "A", "ofdb"), ("b", "B", "ofdb")], "2026-12-13") == (2, 0, 0, 0)
    assert _put(db, "brands", columns, [("a", "A", "ofdb")], "2026-12-14") == (0, 0, 1, 0)
    assert rows(db, "select id, missing_since from brands order by id") == [
        {"id": "a", "missing_since": None},
        {"id": "b", "missing_since": "2026-12-14"},
    ]
    assert _put(db, "brands", columns, [("a", "A", "ofdb"), ("b", "B2", "ofdb")], "2026-12-15") == (0, 1, 0, 0)
    assert rows(db, "select name, missing_since from brands where id = 'b'") == [{"name": "B2", "missing_since": None}]


def test_a_row_given_twice_is_refused(db: Connection) -> None:
    with pytest.raises(ValueError, match="twice"):
        _put(db, "brands", ["id", "name", "origin"], [("a", "A", "ofdb"), ("a", "A", "ofdb")], "2026-12-14")
