"""The guard's comparison of two catalogs' rows, by key."""

from pathlib import Path

from catalog.storage.compare import _removed, _report_diff_stats, _Retired, guard, resolving
from catalog.storage.dolt import commit, open_catalog, read_committed


def test_the_diff_counts_rows_added_changed_and_removed_by_key_and_warns_of_removals_a_run_may_make() -> None:
    before = {"colors": {"a": "1", "b": "2", "c": "3"}, "sizes": {"x": "1"}, "brands": {"k": "1"}}
    after = {"colors": {"a": "1", "b": "9", "d": "4"}, "brands": {"k": "1"}, "types": {"t": "1"}}
    lines: list[str] = []
    warnings = _report_diff_stats(before, after, lines)
    # Unchanged tables get no row; a table only one side has counts all its rows.
    assert lines == ["| colors | 1 | 1 | 1 |", "| sizes | 0 | 0 | 1 |", "| types | 1 | 0 | 0 |"]
    # Colors are kept or fail elsewhere (_removed); sizes are a run's to remove, with a warning.
    assert warnings == ["1 rows removed from sizes"]


def _catalog(path: Path, filaments: list[str], colors: list[tuple[str, str]], aliases: list[tuple[str, str]]) -> str:
    """A committed catalog at ``path`` with Acme's ``filaments``, ``colors`` as (id, filament) and
    ``aliases`` as (alias, color)."""
    db = open_catalog(str(path))
    db.execute("insert into brands (id, name, origin) values ('acme', 'Acme', 'ofdb')")
    db.executemany(
        "insert into filaments (id, brand_id, name, material, origin) values (?, 'acme', ?, 'PLA', 'ofdb')",
        [(id, id) for id in filaments],
    )
    db.executemany(
        "insert into colors (id, filament_id, name, origin) values (?, ?, 'Red', 'ofdb')",
        colors,
    )
    db.executemany("insert into color_aliases (alias, color_id, source) values (?, ?, 'openprinttag')", aliases)
    commit(db, "A catalog")
    db.close()
    return str(path)


def test_resolving_finds_ids_by_alias_and_with_housed_only_colors_of_filaments_that_are_there(tmp_path: Path) -> None:
    path = _catalog(tmp_path / "c.db", ["f"], [("c1", "f"), ("orphan", "gone")], [("a1", "c1"), ("nowhere", "x")])
    with read_committed(path) as committed:
        assert resolving(committed.db) == {"c1", "a1", "orphan"}
        assert resolving(committed.db, housed=True) == {"c1", "a1"}


def test_removed_fails_a_lost_filament_and_warns_of_an_emptied_one(tmp_path: Path) -> None:
    path = _catalog(tmp_path / "c.db", ["f"], [("c1", "f"), ("c2", "f")], [])
    base = {"brands": {"acme"}, "filaments": {"f", "emptied", "lost"}, "colors": {"c1", "c2"}}
    base_colors = {"f": {"c1"}, "emptied": {"c2"}, "lost": {"c9"}}
    failures: list[str] = []
    with read_committed(path) as committed:
        warnings = _removed(base, base_colors, committed.db, _Retired({t: set() for t in base}, set()), failures)
    assert failures == ["1 filaments removed: lost"]
    assert warnings == ["1 filaments removed whose colors all went to other filaments"]


def test_guard_passes_a_filament_whose_color_moved_and_fails_one_whose_color_went(tmp_path: Path) -> None:
    base = _catalog(tmp_path / "base.db", ["f", "g"], [("c1", "f"), ("c2", "g")], [])
    moved = _catalog(tmp_path / "moved.db", ["f"], [("c1", "f"), ("c2", "f")], [])
    status, summary = guard(base, moved)
    assert status == 0, summary
    assert "1 filaments removed whose colors all went to other filaments" in summary
    lost = _catalog(tmp_path / "lost.db", ["f"], [("c1", "f")], [])
    status, summary = guard(base, lost)
    assert status == 1
    assert "1 filaments removed: g" in summary
