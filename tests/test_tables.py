from collections.abc import Iterator
from pathlib import Path

import pytest

from catalog.storage.dolt import Connection, open_catalog, rows
from catalog.storage.tables import _kept_color, _put, _removed, _sort_out, _updates, type_kept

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


def test_a_kept_filament_no_source_lists_is_placed_in_its_type_from_its_last_values(db: Connection) -> None:
    filaments = (
        "insert into filaments (id, brand_id, name, material, missing_since, type_id) values (?, 'b', ?, ?, ?, ?)"
    )
    db.executemany(
        filaments,
        [
            ("gone", "Gone", "rPLA", "2026-12-14", None),
            ("listed", "Listed", "PLA", None, None),
            ("odd", "Odd", "TPU / TPE", "2026-12-14", "tpu"),
        ],
    )
    db.executemany(
        "insert into colors (id, filament_id, name, traits) values (?, ?, ?, ?)",
        [("c1", "gone", "Black", '["silk"]'), ("c2", "gone", "White", '["silk"]'), ("c3", "listed", "Red", '["silk"]')],
    )
    type_kept(db)
    assert rows(db, "select id, type_id from filaments order by id") == [
        {"id": "gone", "type_id": "silk-pla"},
        # A listed filament's type is the merge's to set.
        {"id": "listed", "type_id": None},
        {"id": "odd", "type_id": None},
    ]


def test_wanted_rows_are_sorted_into_added_changed_and_seen_with_a_marked_missing_row_changed_back() -> None:
    columns = ["id", "name"]
    have: dict[tuple[object, ...], tuple[object, ...]] = {
        ("a",): ("a", "old", None),
        ("b",): ("b", "same", None),
        ("c",): ("c", "same", "2026-12-01"),
    }
    added, changed, seen = _sort_out(
        "t", columns, [0], True, have, [("a", "new"), ("b", "same"), ("c", "same"), ("d", "x")]
    )
    assert (added, changed, seen) == ([("d", "x")], [("a", "new"), ("c", "same")], {("a",), ("b",), ("c",), ("d",)})
    # A table that keeps no rows has no marker to clear, so an unchanged row stays unchanged.
    plain = {("c",): ("c", "same")}
    assert _sort_out("t", columns, [0], False, plain, [("c", "same")]) == ([], [], {("c",)})


def test_a_key_wanted_twice_is_named_in_the_refusal() -> None:
    with pytest.raises(ValueError, match=r"t would hold \('a',\) twice"):
        _sort_out("t", ["id"], [0], False, {}, [("a",), ("a",)])


def test_a_changed_row_is_updated_by_its_columns_but_its_key_then_its_key() -> None:
    assert _updates(["a", "b", "c"], ["b"], [1], [(1, 2, 3), (4, 5, 6)]) == ("a = ?, c = ?", [(1, 3, 2), (4, 6, 5)])


def test_rows_held_and_not_wanted_are_removed_only_within_the_parents_given() -> None:
    have: dict[tuple[object, ...], tuple[object, ...]] = {("a", 0): (), ("a", 1): (), ("b", 0): ()}
    seen: set[tuple[object, ...]] = {("a", 0)}
    assert _removed(["p", "n"], have, seen, None) == [("a", 1), ("b", 0)]
    assert _removed(["p", "n"], have, seen, ("p", {"a"})) == [("a", 1)]


def test_a_kept_color_reads_a_missing_filament_and_brand_as_blank() -> None:
    row = {
        "id": "c", "filament_id": "f", "name": None, "hex": "#fff", "origin": "ofdb", "missing_since": "2026-12-01",
        "filament": None, "material": None, "filament_origin": None, "brand": None,
    }  # fmt: skip
    kept = _kept_color(row)
    assert (kept.id, kept.filament_id, kept.hex, kept.origin) == ("c", "f", "#fff", "ofdb")
    assert kept.missing
    assert (kept.name, kept.material, kept.filament_origin) == ("", "", "")
