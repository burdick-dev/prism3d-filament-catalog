import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from catalog import scrape as scraper
from catalog import verify as verifying
from catalog.collect import Refused, Snapshots, collect
from catalog.datasheets import refresh
from catalog.datasheets.pdf import fingerprint
from catalog.datasheets.record import DatasheetRecord, Measurement
from catalog.datasheets.targets import Target
from catalog.export.artifact import PUBLISHED, SCHEMA, AliasesBroken, SchemaChanged, plain_copy
from catalog.gather import gather
from catalog.jsontext import dumps
from catalog.storage import plain
from catalog.storage.compare import emptied, guard
from catalog.storage.dolt import commit, hold_run, open_catalog, put_record, read_committed, records, rows

BRANDS = [{"id": "acme", "name": "Acme"}]
FILAMENTS = [{"id": "acme-pla", "brand_id": "acme", "name": "PLA", "material": "PLA"}]
VARIANTS = [{"id": f"c{i}", "filament_id": "acme-pla", "name": f"Color {i}"} for i in range(100)]


def ofdb(variants: list[dict[str, str]]) -> dict[str, Any]:
    return {"brands": BRANDS, "filaments": FILAMENTS, "variants": variants}


def collect_ofdb(snapshot: dict[str, Any], today: str, path: str) -> str | None:
    """Collects the Open Filament Database alone."""
    return collect(Snapshots.of(snapshot), today, path)


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "catalog.db")


def test_a_color_ofdb_stops_listing_stays_marked_with_the_day_it_went_missing(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    collect_ofdb(ofdb(VARIANTS[1:]), "2026-12-12", path)
    db = open_catalog(path)
    assert rows(db, "select missing_since m from colors where id = 'c0'") == [{"m": "2026-12-12"}]
    assert rows(db, "select count(*) n from colors") == [{"n": 100}]


def test_a_snapshot_with_no_colors_is_refused_and_nothing_is_committed(path: str) -> None:
    first = collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    with pytest.raises(Refused, match="refusing"):
        collect_ofdb(ofdb([]), "2026-12-12", path)
    db = open_catalog(path)
    assert rows(db, "select commit_hash from dolt_log limit 1") == [{"commit_hash": first}]
    assert rows(db, "select count(*) n from colors where missing_since is not null") == [{"n": 0}]


def test_a_snapshot_that_drops_many_colors_at_once_is_refused(path: str) -> None:
    many = [{"id": f"c{i}", "filament_id": "acme-pla"} for i in range(3000)]
    collect_ofdb(ofdb(many), "2026-12-11", path)
    with pytest.raises(Refused, match="drops 100"):
        collect_ofdb(ofdb(many[100:]), "2026-12-12", path)


def record(filament: str, name: str, density: float, sha256: str = "0") -> DatasheetRecord:
    return {
        "filament": filament,
        "brand": "Bambu Lab",
        "name": name,
        "sheet": {
            "url": "https://example.com/a.pdf",
            "title": name,
            "version": "V3.0",
            "sha256": sha256,
            "retrieved": "2026-12-11",
        },
        "density": density,
        "nozzle": None,
        "bed": None,
        "chamber": None,
        "drying": None,
        "fan": None,
        "print_speed": None,
        "min_nozzle": None,
        "specimen": None,
        "measurements": [],
        "unparsed": [],
        "excluded": [],
    }


def test_a_sheet_read_again_replaces_its_filaments_record_and_the_others_stay(path: str) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    put_record(db, record("2", "ABS", 1.0))
    put_record(db, record("2", "ABS", 1.05, "1"))
    assert [(r["name"], r["density"]) for r in records(db)] == [("ABS", 1.05), ("PLA", 1.2)]
    db.close()


def test_a_replacement_that_fails_keeps_the_record_it_would_have_replaced(path: str) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    db.execute(
        "create trigger refuse before insert on sheet_reads when new.sha256 = 'bad'"
        " begin select raise(abort, 'refused'); end"
    )
    with pytest.raises(Exception, match="refused"):
        put_record(db, record("1", "PLA", 1.3, "bad"))
    assert [r["density"] for r in records(db)] == [1.2]
    db.close()


def test_two_records_for_one_filament_are_refused(path: str) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    db.execute(
        "insert into sheet_reads values ('1', '1', 'https://example.com/a.pdf', ?)",
        (dumps(record("1", "PLA", 1.3, "1")),),
    )
    with pytest.raises(ValueError, match="more than one record for filament 1"):
        records(db)
    db.close()


def test_a_catalog_with_uncommitted_changes_is_not_gathered_or_collected_into(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    db.close()
    with pytest.raises(RuntimeError, match="uncommitted changes"):
        gather("2026.12.12", path)
    with pytest.raises(RuntimeError, match="uncommitted changes"):
        collect_ofdb(ofdb(VARIANTS), "2026-12-12", path)


def test_a_setting_that_is_not_a_finite_number_is_refused(path: str) -> None:
    db = open_catalog(path)
    with pytest.raises(ValueError, match="not JSON compliant"):
        put_record(db, record("1", "PLA", float("nan")))
    db.execute(
        "insert into sheet_reads values ('1', '0', 'https://example.com/a.pdf', ?)",
        (dumps(record("1", "PLA", 1.2)).replace('"density":1.2', '"density":NaN'),),
    )
    with pytest.raises(ValueError, match="NaN"):
        records(db)
    db.close()


def test_a_null_name_from_ofdb_falls_back_and_a_filament_with_no_brand_is_left_out(path: str) -> None:
    snapshot = ofdb(VARIANTS)
    snapshot["brands"] = [{"id": "acme", "name": None}]
    snapshot["filaments"] = [*FILAMENTS, {"id": "nobodys", "brand_id": None, "name": None, "material": "PLA"}]
    collect_ofdb(snapshot, "2026-12-11", path)
    db = open_catalog(path)
    assert rows(db, "select name from brands") == [{"name": "acme"}]
    assert rows(db, "select id from filaments") == [{"id": "acme-pla"}]
    db.close()


def test_gathering_puts_every_record_in_one_file_with_its_version_and_license(path: str) -> None:
    db = open_catalog(path)
    put_record(db, record("2", "B", 1))
    put_record(db, record("1", "A", 1))
    commit(db, "read")
    db.close()
    published = gather("2026.12.11", path)
    assert published["version"] == "2026.12.11"
    assert published["license"] == "MIT"
    assert [r["filament"] for r in published["records"]] == ["1", "2"]


def test_the_published_sqlite_copy_has_every_table_and_row_and_opens_without_doltlite(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    db = open_catalog(path)
    put_record(db, record("acme-pla", "PLA", 1.24))
    copy = str(Path(path).parent / "catalog.sqlite")
    plain_copy(db, copy)
    db.close()
    assert Path(copy).read_bytes()[:16] == b"SQLite format 3\x00"
    assert plain.read(copy, "select count(*) from colors") == [[100]]
    assert plain.read(copy, "select filament_id from sheet_reads") == [["acme-pla"]]
    assert plain.read(copy, "select count(*) from sqlite_master where name like 'dolt%'") == [[0]]


def test_the_published_sqlite_copy_has_exactly_the_published_schema(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    db = open_catalog(path)
    copy = str(Path(path).parent / "catalog.sqlite")
    plain_copy(db, copy)
    db.close()
    names = {row[0] for row in plain.read(copy, "select name from sqlite_master where type = 'table'")}
    assert names == set(PUBLISHED)
    assert "sheet_checks" not in names
    written = sorted(f"{row[0]};" for row in plain.read(copy, "select sql from sqlite_master where sql is not null"))
    assert written == sorted(SCHEMA)


def test_the_sqlite_copy_exports_columns_in_published_order_not_storage_order(path: str, tmp_path: Path) -> None:
    copy = str(tmp_path / "copy.sqlite")
    collect_ofdb(ofdb(VARIANTS[:1]), "2026-12-11", path)
    with closing(open_catalog(path)) as db:
        db.execute("drop table brands")
        db.execute("create table brands(name text not null, origin text, missing_since text, id text primary key)")
        db.execute("insert into brands values ('Acme', 'ofdb', null, 'acme')")

        plain_copy(db, copy)

        assert rows(db, "select id from brands") == [{"id": "acme"}]
    assert plain.read(copy, "select * from brands") == [["acme", "Acme", "ofdb", None]]


def test_the_published_columns_are_each_tables_in_order_with_their_declared_types() -> None:
    with closing(sqlite3.connect(":memory:")) as schema:
        schema.executescript("\n".join(SCHEMA))
        brands = schema.execute("select name, lower(type) from pragma_table_info('brands')").fetchall()
        colors = schema.execute("select name, lower(type) from pragma_table_info('colors')").fetchall()
    assert PUBLISHED["brands"] == [tuple(column) for column in brands]
    assert PUBLISHED["colors"] == [tuple(column) for column in colors]
    assert list(PUBLISHED) == sorted(PUBLISHED)
    assert all(PUBLISHED.values())


def test_a_copy_whose_schema_changed_is_not_published(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    db = open_catalog(path)
    db.execute("alter table brands add column country text")
    with pytest.raises(SchemaChanged, match="country"):
        plain_copy(db, str(Path(path).parent / "catalog.sqlite"))
    db.close()


def test_a_published_column_whose_type_changed_is_not_published(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    db = open_catalog(path)
    db.execute("alter table checks rename to checks_old")
    db.execute("create table checks (source text primary key, checked_at integer not null)")
    with pytest.raises(SchemaChanged, match="checked_at"):
        plain_copy(db, str(Path(path).parent / "catalog.sqlite"))
    db.close()


def test_the_guard_passes_a_change_that_keeps_everything_and_fails_one_that_does_not(path: str, tmp_path: Path) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    collect_ofdb(ofdb(VARIANTS[1:]), "2026-12-12", path)
    status, summary = guard(base, path)
    assert status == 0
    assert "| colors | 0 | 1 | 0 |" in summary
    assert "1 more colors no source lists any more" in summary
    assert "All guards pass." in summary
    db = open_catalog(path)
    db.execute("delete from colors where id = 'c1'")
    commit(db, "Lose a color")
    db.close()
    status, summary = guard(base, path)
    assert status == 1
    assert "1 colors removed: c1" in summary


def test_the_guard_passes_a_color_removed_whose_id_is_now_an_alias(path: str, tmp_path: Path) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    db = open_catalog(path)
    db.execute("delete from colors where id = 'c1'")
    db.execute("insert into color_aliases values ('c1', 'c2', 'ofdb', null)")
    commit(db, "Make c1 an alias of c2")
    db.close()
    status, summary = guard(base, path)
    assert status == 0, summary
    assert "1 colors removed, each id now an alias of the color it is" in summary


def test_the_guard_passes_a_filament_removed_whose_colors_all_went_to_other_filaments(
    path: str, tmp_path: Path
) -> None:
    two = [*FILAMENTS, {"id": "acme-silk", "brand_id": "acme", "name": "Silk", "material": "PLA"}]
    variants = [*VARIANTS[:2], {"id": "s1", "filament_id": "acme-silk", "name": "Gold"}]
    collect(Snapshots.of({"brands": BRANDS, "filaments": two, "variants": variants}), "2026-12-11", path)
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    db = open_catalog(path)
    db.execute("update colors set filament_id = 'acme-pla' where id = 's1'")
    db.execute("delete from filaments where id = 'acme-silk'")
    commit(db, "Move Silk's color to PLA, and drop Silk")
    db.close()
    status, summary = guard(base, path)
    assert status == 0, summary
    assert "1 filaments removed whose colors all went to other filaments" in summary
    db = open_catalog(path)
    db.execute("delete from colors where id = 's1'")
    commit(db, "Lose Silk's color")
    db.close()
    status, summary = guard(base, path)
    assert status == 1
    assert "1 filaments removed: acme-silk" in summary


@pytest.mark.parametrize(
    ("before", "change", "status", "found"),
    [
        # Silk's color, now an alias of a color of PLA's: Silk went with nothing in it.
        (
            "",
            "delete from colors where id = 's1'; insert into color_aliases values ('s1', 'c0', 'ofdb', null);",
            0,
            "1 filaments removed whose colors all went to other filaments",
        ),
        # A retired source made Silk's color, and it went with that source.
        (
            "update colors set origin = 'filamentcolors' where id = 's1';",
            "delete from colors where id = 's1';",
            0,
            "1 filaments removed whose colors all went to other filaments",
        ),
        # Silk's color left behind, naming a filament that is gone: no index would find it.
        ("", "", 1, "1 filaments removed: acme-silk"),
    ],
)
def test_the_guard_passes_an_emptied_filament_only_when_its_colors_are_found_elsewhere(
    path: str, tmp_path: Path, before: str, change: str, status: int, found: str
) -> None:
    two = [*FILAMENTS, {"id": "acme-silk", "brand_id": "acme", "name": "Silk", "material": "PLA"}]
    variants = [*VARIANTS[:2], {"id": "s1", "filament_id": "acme-silk", "name": "Gold"}]
    collect(Snapshots.of({"brands": BRANDS, "filaments": two, "variants": variants}), "2026-12-11", path)
    db = open_catalog(path)
    db.executescript(before)
    commit(db, "Say a retired source made Silk's color")
    db.close()
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    db = open_catalog(path)
    db.executescript(change + "delete from filaments where id = 'acme-silk';")
    commit(db, "Drop Silk")
    db.close()
    result, summary = guard(base, path)
    assert result == status, summary
    assert found in summary


def test_a_filament_is_emptied_when_its_colors_are_all_still_listed() -> None:
    base = {"a": {"c1", "c2"}, "b": {"c3"}}
    assert emptied({"a", "b", "shell"}, base, {"c1", "c2", "c9"}) == {"a", "shell"}
    assert emptied(set(), base, set()) == set()


@pytest.mark.parametrize(
    ("alias", "color", "found"),
    [("c1", "c2", "1 aliases are colors' own ids"), ("gone", "nowhere", "1 lead to no color")],
)
def test_aliases_prism3d_refuses_are_not_published(path: str, alias: str, color: str, found: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    db = open_catalog(path)
    db.execute("insert into color_aliases values (?, ?, 'ofdb', null)", (alias, color))
    with pytest.raises(AliasesBroken, match=found):
        plain_copy(db, str(Path(path).parent / "catalog.sqlite"))
    db.close()


def test_the_guard_fails_a_change_that_leaves_a_filament_without_its_record(path: str, tmp_path: Path) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    put_record(db, record("2", "ABS", 1.0))
    commit(db, "read")
    db.close()
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.25, "1"))
    commit(db, "read again")
    db.close()
    assert guard(base, path)[0] == 0
    db = open_catalog(path)
    db.execute("delete from sheet_reads where filament_id = '2'")
    commit(db, "Lose a record")
    db.close()
    status, summary = guard(base, path)
    assert status == 1
    assert "data sheet records removed for 2" in summary


def test_a_sheet_for_a_filament_another_brand_holds_is_refused(path: str) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    with pytest.raises(ValueError, match="Bambu Lab's"):
        put_record(db, {**record("1", "PLA", 1.3, "1"), "brand": "Fiberlogy"})
    assert [(r["brand"], r["density"]) for r in records(db)] == [("Bambu Lab", 1.2)]
    db.close()


def test_a_second_run_on_the_same_catalog_is_refused_while_the_first_holds_it(path: str) -> None:
    with hold_run(path), pytest.raises(RuntimeError, match="another run holds"):
        collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    assert collect_ofdb(ofdb(VARIANTS), "2026-12-11", path) is not None


def test_gathering_from_a_path_with_no_catalog_fails_rather_than_gathering_nothing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no catalog at"):
        gather("2026.12.12", str(tmp_path / "missing.db"))


def test_a_variant_with_no_filament_is_left_out(path: str) -> None:
    variants = [*VARIANTS, {"id": "orphan", "filament_id": None, "name": "Orphan"}]
    collect_ofdb(ofdb(variants), "2026-12-11", path)  # type: ignore[arg-type]
    db = open_catalog(path)
    assert rows(db, "select count(*) n from colors where id = 'orphan'") == [{"n": 0}]
    db.close()


def test_a_brand_scrape_saves_and_commits_the_sheets_it_reads(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = Target("1", "Bambu Lab", "PLA", "PLA", "https://example.com/a.pdf")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(scraper, "brand_targets", lambda *_: [target])
    monkeypatch.setattr(refresh, "fetch_sheet", lambda *_, **__: b"sheet")
    monkeypatch.setattr(refresh, "read_fetched", lambda *_: record("1", "PLA", 1.24))
    assert scraper.scrape_brand({"filaments": []}, "Bambu Lab", path) is not None  # type: ignore[typeddict-item]
    db = open_catalog(path)
    assert [r["density"] for r in records(db)] == [1.24]
    assert rows(db, "select filament_id, url, failure from sheet_checks") == [
        {"filament_id": "1", "url": "https://example.com/a.pdf", "failure": None}
    ]
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()


def test_the_guard_compares_rows_not_commits(path: str, tmp_path: Path) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    other = str(tmp_path / "other.db")
    collect_ofdb(ofdb(VARIANTS[:60]), "2026-12-11", other)
    # Two catalogs collected apart share no commit; what counts is the rows each holds.
    status, summary = guard(other, path)
    assert status == 0
    assert "| colors | 40 | 0 | 0 |" in summary
    status, summary = guard(path, other)
    assert status == 1
    assert "40 colors removed" in summary


def test_a_collect_leaves_the_catalog_one_commit_under_its_message(path: str) -> None:
    collect_ofdb(ofdb(VARIANTS), "2026-12-11", path)
    head = collect_ofdb(ofdb(VARIANTS[1:]), "2026-12-12", path)
    db = open_catalog(path)
    log = rows(db, "select commit_hash, message from dolt_log")
    assert log[0] == {"commit_hash": head, "message": "Collect the sources on 2026-12-12"}
    assert [entry["message"].split(" (")[0] for entry in log[1:]] == [
        "Create the catalog",
        "Initialize data repository",
    ]


def test_reading_an_empty_file_is_refused_rather_than_making_it_a_catalog(tmp_path: Path) -> None:
    empty = tmp_path / "catalog.db"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="empty file"):
        gather("2026.12.12", str(empty))
    with pytest.raises(ValueError, match="empty file"), read_committed(str(empty)):
        pass
    assert empty.read_bytes() == b""
    with pytest.raises(FileNotFoundError, match="no catalog at"), read_committed(str(tmp_path / "missing.db")):
        pass
    assert not (tmp_path / "missing.db").exists()


def test_reading_a_catalog_reads_its_head_commit_and_refuses_uncommitted_changes(path: str) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    head = commit(db, "read")
    with read_committed(path) as committed:
        assert committed.commit == head
        assert [r["density"] for r in records(committed.db)] == [1.2]
    put_record(db, record("1", "PLA", 1.3, "1"))
    db.close()
    with pytest.raises(RuntimeError, match="uncommitted changes"), read_committed(path):
        pass


def test_verifying_without_a_sheet_reports_its_quotes_unchecked_and_does_not_pass(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    quote = "Melt Index 210 °C, 2.16 kg 34.2 g/10 min"
    melt: Measurement = {
        "property": "melt_flow_rate",
        "direction": None,
        "value": 34.2,
        "plus_minus": None,
        "unit": "g/10 min",
        "standard": None,
        "conditioning": None,
        "source_quote": quote,
    }
    db = open_catalog(path)
    put_record(db, {**record("1", "PLA", 1.2), "measurements": [melt]})
    commit(db, "read")
    db.close()
    monkeypatch.setattr(verifying, "cached", lambda _: True)
    monkeypatch.setattr(verifying, "fetch_sheet", lambda *_: "HTTP 503")
    outcome = verifying.verify({"filaments": []}, path)  # type: ignore[typeddict-item]
    assert (outcome.failed, outcome.unchecked, outcome.status) == (0, 1, 2)


def test_verifying_a_record_with_only_settings_without_its_sheet_does_not_pass(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2))
    commit(db, "read")
    db.close()
    monkeypatch.setattr(verifying, "cached", lambda _: True)
    monkeypatch.setattr(verifying, "fetch_sheet", lambda *_: "HTTP 503")
    outcome = verifying.verify({"filaments": []}, path)  # type: ignore[typeddict-item]
    assert (outcome.failed, outcome.unchecked, outcome.status) == (0, 1, 2)


def test_verifying_takes_no_web_page_as_the_sheet_of_a_brand_whose_store_pages_are_not_read(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A page with specifications, which would give the record a text to pass on without the brand's gate.
    page = (Path(__file__).parent / "fixtures" / "elegoo-abs.html").read_bytes()
    db = open_catalog(path)
    put_record(db, record("1", "PLA", 1.2, fingerprint(page)))
    commit(db, "read")
    db.close()
    monkeypatch.setattr(verifying, "cached", lambda _: True)
    monkeypatch.setattr(verifying, "fetch_sheet", lambda *_: page)
    outcome = verifying.verify({"filaments": []}, path)  # type: ignore[typeddict-item]
    assert outcome.status == 2


def test_a_value_that_fails_is_a_warning_when_the_data_is_unchanged(
    path: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    melt: Measurement = {
        "property": "melt_flow_rate",
        "direction": None,
        "value": 999,
        "plus_minus": None,
        "unit": "g/10 min",
        "standard": None,
        "conditioning": None,
        "source_quote": "Melt flow rate 999 g/10 min",
    }
    db = open_catalog(path)
    put_record(db, {**record("1", "PLA", 1.2), "measurements": [melt]})
    commit(db, "read")
    db.close()
    monkeypatch.setattr(verifying, "cached", lambda _: True)
    monkeypatch.setattr(verifying, "fetch_sheet", lambda *_: "HTTP 503")
    strict = verifying.verify({"filaments": []}, path)  # type: ignore[typeddict-item]
    assert (strict.failed, strict.status) == (1, 1)
    assert "::warning::" not in capsys.readouterr().out
    lenient = verifying.verify({"filaments": []}, path, data_unchanged=True)  # type: ignore[typeddict-item]
    # The failed value no longer fails the run; the quote no sheet was there to check still does not pass.
    assert (lenient.failed, lenient.status) == (1, 2)
    out = capsys.readouterr().out
    assert "::warning::PLA: melt_flow_rate: 999 g/10 min is outside 0.1 to 200" in out
    assert "the next collect run holds these back" in out
    assert verifying.Outcome(1, 0, strict=False).status == 0
