"""The guard's comparison of two catalogs' rows, by key."""

from catalog.storage.compare import _report_diff_stats


def test_the_diff_counts_rows_added_changed_and_removed_by_key_and_warns_of_removals_a_run_may_make() -> None:
    before = {"colors": {"a": "1", "b": "2", "c": "3"}, "sizes": {"x": "1"}, "brands": {"k": "1"}}
    after = {"colors": {"a": "1", "b": "9", "d": "4"}, "brands": {"k": "1"}, "types": {"t": "1"}}
    lines: list[str] = []
    warnings = _report_diff_stats(before, after, lines)
    # Unchanged tables get no row; a table only one side has counts all its rows.
    assert lines == ["| colors | 1 | 1 | 1 |", "| sizes | 0 | 0 | 1 |", "| types | 1 | 0 | 0 |"]
    # Colors are kept or fail elsewhere (_removed); sizes are a run's to remove, with a warning.
    assert warnings == ["1 rows removed from sizes"]
