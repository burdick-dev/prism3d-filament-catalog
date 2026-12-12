"""Collecting the merged catalog into catalog.db, migrating one made before the merge, and publishing it."""

import copy
import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from catalog.collect import Refused, Snapshots, collect, main
from catalog.datasheets.record import DatasheetRecord
from catalog.export import artifact
from catalog.export.jsonld import CONTEXT_FILE
from catalog.feeds.shape import FeedError
from catalog.merge.ids import id
from catalog.publish import publish
from catalog.storage import plain
from catalog.storage.compare import guard
from catalog.storage.dolt import commit, connect, open_catalog, put_record, rows
from catalog.storage.schema import migrate
from tests.merge.test_merge import ACME_SKY_SWATCH, JADE, PRUSA_ORANGE, RED, REUSED, SKY_TAG, fixture


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "catalog.db")


def snapshots() -> Snapshots:
    return Snapshots.of(fixture("ofdb"), fixture("openprinttag"), fixture("filamentcolors"))


def with_sheets(path: str) -> None:
    """The fixture's data sheet records, as catalog-scrape leaves them."""
    db = open_catalog(path)
    record: DatasheetRecord
    for record in fixture("datasheets")["records"]:
        put_record(db, record)
    commit(db, "Read the sheets")
    db.close()


def test_a_collect_writes_every_merged_value_with_its_source(path: str) -> None:
    with_sheets(path)
    assert collect(snapshots(), "2026-12-12", path) is not None
    db = open_catalog(path)
    petg = rows(db, "select density, nozzle_min, nozzle_max, bed_min, sources from filaments where id = 'prusa-petg'")
    assert petg[0]["density"] == 1.28
    assert (petg[0]["nozzle_min"], petg[0]["nozzle_max"], petg[0]["bed_min"]) == (230, 250, 70)
    sources = json.loads(petg[0]["sources"])
    assert (sources["density"], sources["bed"], sources["datasheet"]) == ("maker", "ofdb", "maker")
    red = rows(db, "select hex, lab_l, pantone, measured_url, families, sources from colors where id = ?", RED)[0]
    assert (red["hex"], red["lab_l"], red["pantone"]) == ("#C12E1F", 45.1, "7626 C")
    assert red["measured_url"] == "https://filamentcolors.xyz/swatch/101/"
    assert json.loads(red["families"]) == ["red"]
    assert json.loads(red["sources"])["pantone"] == "filamentcolors"
    assert rows(db, "select barcode, sku, sources from sizes where color_id = ? and refill = 0", RED) == [
        {
            "barcode": "6975337030128",
            "sku": "10200",
            "sources": '{"barcode":"ofdb","empty_spool_weight":"ofdb","sku":"openprinttag"}',
        }
    ]
    assert rows(db, "select store, url from store_links where color_id = ?", RED) == [
        {"store": "Bambu Lab Store", "url": "https://example.test/bambu/red"}
    ]
    assert [
        (r["property"], r["source"])
        for r in rows(db, "select * from measurements where filament_id = 'prusa-petg' order by position")
    ] == [
        ("tensile_strength", "maker"),
        ("heat_deflection_045", "maker"),
        ("vicat_softening", "ofdb"),
        ("melt_flow_rate", "ofdb"),
    ]
    assert [r["id"] for r in rows(db, "select id from sources")] == ["filamentcolors", "maker", "ofdb", "openprinttag"]
    assert rows(db, "select count(*) n from brands") == [{"n": 5}]
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()


def test_a_second_collect_of_the_same_sources_commits_nothing_not_even_when_they_were_checked(path: str) -> None:
    collect(snapshots(), "2026-12-12", path)
    before = Path(path).read_bytes()
    assert collect(snapshots(), "2026-12-12", path) is None
    assert collect(snapshots(), "2026-12-13", path) is None
    # The file is as it was, so the workflow's git diff finds nothing and opens no pull request.
    assert Path(path).read_bytes() == before
    db = open_catalog(path)
    assert {r["checked_at"] for r in rows(db, "select checked_at from checks")} == {"2026-12-12"}
    db.close()
    # A run that changes something else records its own day.
    renamed = fixture("ofdb")
    renamed["variants"][0]["name"] = "Renamed"
    assert collect(Snapshots.of(renamed, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-14", path)
    db = open_catalog(path)
    assert rows(db, "select checked_at from checks where source = 'ofdb'") == [{"checked_at": "2026-12-14"}]
    db.close()


def test_what_a_source_stops_listing_stays_marked_and_returns_when_it_lists_it_again(path: str) -> None:
    collect(snapshots(), "2026-12-12", path)
    dropped = fixture("openprinttag")
    dropped["materials"] = [m for m in dropped["materials"] if not m["slug"].startswith("polymaker")]
    collect(Snapshots.of(fixture("ofdb"), dropped, fixture("filamentcolors")), "2026-12-13", path)
    db = open_catalog(path)
    polymaker = "select b.missing_since b, f.missing_since f, c.missing_since c from brands b " + (
        "join filaments f on f.brand_id = b.id join colors c on c.filament_id = f.id where b.name = 'Polymaker'"
    )
    assert rows(db, polymaker) == [{"b": "2026-12-13", "f": "2026-12-13", "c": "2026-12-13"}]
    db.close()
    collect(snapshots(), "2026-12-14", path)
    db = open_catalog(path)
    assert rows(db, polymaker) == [{"b": None, "f": None, "c": None}]
    db.close()


def test_a_spools_id_from_a_source_that_no_longer_wins_its_color_still_finds_it(path: str) -> None:
    ofdb = fixture("ofdb")
    collect(Snapshots.of(ofdb, None, ACME_SKY_SWATCH), "2026-12-12", path)
    db = open_catalog(path)
    (saved,) = [r["id"] for r in rows(db, "select id from colors where name = 'Sky Blue'")]
    db.close()
    collect(Snapshots.of(ofdb, SKY_TAG, ACME_SKY_SWATCH), "2026-12-13", path)
    db = open_catalog(path)
    # The id resolves through the aliases first, then the colors: see the README.
    found = rows(
        db,
        "select c.id, c.origin, c.missing_since from colors c where c.id = "
        "coalesce((select color_id from color_aliases where alias = ?), ?)",
        saved,
        saved,
    )
    assert found == [{"id": "7a1d0c2e-0003-4000-8000-000000000001", "origin": "openprinttag", "missing_since": None}]
    # The color it was is kept, marked missing.
    assert rows(db, "select missing_since from colors where id = ?", saved) == [{"missing_since": "2026-12-13"}]
    db.close()


def test_an_alias_gives_way_when_its_id_becomes_a_listed_colors_own(path: str) -> None:
    collect(snapshots(), "2026-12-12", path)
    tag = "7a1d0c2e-0002-4000-8000-000000000001"
    db = open_catalog(path)
    assert rows(db, "select color_id from color_aliases where alias = ?", tag) == [{"color_id": RED}]
    db.close()
    # The Open Filament Database stops listing Red; OpenPrintTag's record of it is added under its own id.
    ofdb = fixture("ofdb")
    ofdb["variants"] = [variant for variant in ofdb["variants"] if variant["id"] != RED]
    collect(Snapshots.of(ofdb, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(db, "select count(*) n from color_aliases where alias = ?", tag) == [{"n": 0}]
    assert rows(db, "select missing_since from colors where id = ?", tag) == [{"missing_since": None}]
    assert rows(db, "select missing_since from colors where id = ?", RED) == [{"missing_since": "2026-12-13"}]
    db.close()


def test_a_source_that_drops_many_of_its_colors_at_once_is_refused(path: str) -> None:
    swatches = {
        "swatches": [
            {**ACME_SKY_SWATCH["swatches"][0], "id": at, "color_name": f"Shade {at}", "hex_color": f"{at:06X}"}
            for at in range(200)
        ]
    }
    collect(Snapshots.of(fixture("ofdb"), None, swatches), "2026-12-12", path)
    with pytest.raises(Refused, match=r"FilamentColors.xyz snapshot that lists 0 colors and drops 200 of 200"):
        collect(Snapshots.of(fixture("ofdb"), None, {"swatches": []}), "2026-12-13", path)
    fewer = copy.deepcopy(swatches)
    fewer["swatches"] = fewer["swatches"][60:]
    with pytest.raises(Refused, match="drops 60 of 200"):
        collect(Snapshots.of(fixture("ofdb"), None, fewer), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(db, "select count(*) n from colors where missing_since is not null") == [{"n": 0}]
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()


#: catalog.db as it was before the merge: the Open Filament Database's brands, filaments and colors.
OLD_SCHEMA = """
create table brands (id text primary key, name text not null);
create table filaments (id text primary key, brand_id text not null, name text not null, material text);
create table colors (
  id text primary key, filament_id text not null, name text, hex text, missing_from_ofdb_since text);
create table sheet_reads (
  filament_id text not null, sha256 text not null, url text not null, record text not null,
  primary key (filament_id, sha256));
create table checks (source text primary key, checked_at text not null);
insert into brands values ('brand-bambu', 'Bambu Lab'), ('brand-prusa', 'Prusament'), ('brand-idle', 'Idle Brand');
insert into filaments values ('bambu-pla-basic', 'brand-bambu', 'PLA Basic', 'PLA'),
  ('prusa-petg', 'brand-prusa', 'PETG', 'PETG'), ('bambu-pla-silk', 'brand-bambu', 'PLA Silk+', 'PLA');
insert into colors values ('0f6c2f6e-0001-4000-8000-000000000001', 'bambu-pla-basic', 'Red', '#C12E1F', null),
  ('gone', 'bambu-pla-basic', 'Gone', '#000000', '2026-12-10');
insert into checks values ('ofdb', '2026-12-11');
"""


def test_a_catalog_made_before_the_merge_is_migrated_and_keeps_every_row(path: str, tmp_path: Path) -> None:
    db = connect(path)
    db.execute("select dolt_config('user.name', 'test')")
    db.execute("select dolt_config('user.email', 'test@example.com')")
    db.executescript(OLD_SCHEMA)
    commit(db, "Collect the Open Filament Database")
    db.close()
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    collect(snapshots(), "2026-12-12", path)
    db = open_catalog(path)
    assert rows(db, "select id, origin, missing_since from colors where id in ('gone', ?) order by id", RED) == [
        {"id": RED, "origin": "ofdb", "missing_since": None},
        {"id": "gone", "origin": "ofdb", "missing_since": "2026-12-10"},
    ]
    columns = {r["name"] for r in rows(db, "select name from pragma_table_info('colors')")}
    assert "missing_since" in columns
    assert "missing_from_ofdb_since" not in columns
    # Migrating again changes nothing.
    db.execute("begin")
    migrate(db)
    db.execute("commit")
    assert rows(db, "select count(*) n from dolt_status") == [{"n": 0}]
    db.close()
    status, summary = guard(base, path)
    assert status == 0, summary
    assert "| colors |" in summary


def test_the_guard_warns_of_store_links_removed_without_failing(path: str, tmp_path: Path) -> None:
    collect(snapshots(), "2026-12-12", path)
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    ofdb = fixture("ofdb")
    ofdb["purchase_links"] = [link for link in ofdb["purchase_links"] if link["id"] != "l3"]
    collect(Snapshots.of(ofdb, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-13", path)
    status, summary = guard(base, path)
    assert status == 0
    assert "⚠️ 1 rows removed from store_links" in summary


def test_the_published_catalog_carries_the_merged_tables_and_values(path: str, tmp_path: Path) -> None:
    with_sheets(path)
    collect(snapshots(), "2026-12-12", path)
    out = tmp_path / "out"
    files = publish(str(out), "2026.12.12", path)
    assert {"catalog.sqlite.gz", "index.jsonl.gz", "context.jsonld", "brands/brand-bambu.jsonl.gz"} <= set(files)
    copy = str(tmp_path / "catalog.sqlite")
    Path(copy).write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
    assert plain.read(copy, "select count(*) from sizes where color_id = '" + RED + "'") == [[2]]
    assert plain.read(copy, "select name from sqlite_master where name = 'colors_filament'") == [["colors_filament"]]

    index = [json.loads(line) for line in gzip.decompress((out / "index.jsonl.gz").read_bytes()).splitlines()]
    red = next(line for line in index if line["@id"] == f"color:{RED}")
    # The context is the one at this release's tag, not whatever main says later.
    assert red["@context"] == (
        "https://cdn.jsdelivr.net/gh/burdick-dev/prism3d-filament-catalog@catalog-2026.12.12/src/catalog/context.jsonld"
    )
    assert red["manufacturer"]["name"] == "Bambu Lab"
    assert red["isVariantOf"] == "filament:bambu-pla-basic"
    assert "7a1d0c2e-0002-4000-8000-000000000001" in red["aliases"]
    dual = next(line for line in index if line["name"] == "Blue Purple")
    assert dual["availability"] == "Discontinued"
    assert dual["hexes"] == ["#2850E0", "#8E3FC8"]

    lines = gzip.decompress((out / "brands/brand-prusa.jsonl.gz").read_bytes()).splitlines()
    petg: dict[str, Any] = json.loads(lines[0])
    assert petg["density"] == {"@type": "QuantitativeValue", "value": 1.28, "unitCode": "unit:GM-PER-CentiM3"}
    assert petg["nozzleTemperature"]["minValue"] == 230
    assert petg["results"][0]["unitCode"] == "unit:MegaPA"
    assert petg["sources"]["density"] == "maker"
    assert petg["dataSheets"][0]["sheet"]["url"] == "https://example.test/maker/prusament-petg-tds.pdf"
    orange = petg["hasVariant"][0]
    assert orange["sizes"][0]["weight"] == {"@type": "QuantitativeValue", "value": 1000, "unitCode": "unit:GM"}

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert [source["id"] for source in manifest["sources"]] == ["maker", "ofdb", "openprinttag", "filamentcolors"]
    assert manifest["attribution"].startswith("Catalog data from the Open Filament Database")


def with_acme(name: str, slug: str, hex: str, weight: float) -> dict[str, Any]:
    """OpenPrintTag's fixture with one Acme color more, under ``REUSED``, sold in ``weight`` grams."""
    tag: dict[str, Any] = fixture("openprinttag")
    tag["brands"].append({"slug": "acme", "name": "Acme"})
    tag["materials"].append(
        {
            "uuid": REUSED,
            "slug": slug,
            "brand": {"slug": "acme"},
            "name": name,
            "class": "FFF",
            "type": "PLA",
            "primary_color": {"color_rgba": hex},
            "properties": {},
        }
    )
    tag["packages"].append({"material": {"slug": slug}, "nominal_netto_full_weight": weight, "filament_diameter": 1.75})
    return tag


def test_an_id_a_source_gives_a_different_color_later_keeps_naming_the_first(path: str) -> None:
    collect(
        Snapshots.of(fixture("ofdb"), with_acme("PLA Teal", "acme-pla-teal", "#008080ff", 1000), None),
        "2026-12-12",
        path,
    )
    collect(Snapshots.of(fixture("ofdb"), fixture("openprinttag"), None), "2026-12-13", path)
    # OpenPrintTag reuses Teal's UUID for another color.
    orange = with_acme("PLA Orange", "acme-pla-orange", "#ff8000ff", 750)
    collect(Snapshots.of(fixture("ofdb"), orange, None), "2026-12-14", path)
    db = open_catalog(path)
    assert rows(db, "select name, missing_since from colors where id = ?", REUSED) == [
        {"name": "Teal", "missing_since": "2026-12-13"}
    ]
    # Teal's sizes stay Teal's, and Orange's are its own.
    assert rows(db, "select weight, missing_since from sizes where color_id = ?", REUSED) == [
        {"weight": 1000, "missing_since": "2026-12-13"}
    ]
    new = id("openprinttag:acme-pla-orange")
    assert rows(db, "select name, missing_since from colors where id = ?", new) == [
        {"name": "Orange", "missing_since": None}
    ]
    assert rows(db, "select weight from sizes where color_id = ?", new) == [{"weight": 750}]
    assert rows(db, "select count(*) n from color_aliases where alias = ?", REUSED) == [{"n": 0}]
    db.close()


def test_an_alias_follows_its_color_when_that_color_becomes_an_alias(path: str) -> None:
    collect(Snapshots.of(fixture("ofdb"), SKY_TAG, fixture("filamentcolors")), "2026-12-12", path)
    swatch = id("filamentcolors:103")
    tag = "7a1d0c2e-0003-4000-8000-000000000001"
    db = open_catalog(path)
    assert rows(db, "select color_id from color_aliases where alias = ?", swatch) == [{"color_id": tag}]
    db.close()
    # The Open Filament Database adds Sky Blue, and FilamentColors.xyz stops listing its swatch.
    ofdb = fixture("ofdb")
    ofdb["brands"].append({"id": "brand-elegoo", "name": "Elegoo"})
    ofdb["filaments"].append({"id": "elegoo-pla", "name": "PLA", "brand_id": "brand-elegoo", "material": "PLA"})
    ofdb["variants"].append(
        {"id": "elegoo-sky", "filament_id": "elegoo-pla", "name": "Sky Blue", "color_hex": "#7EC8E3"}
    )
    swatches = fixture("filamentcolors")
    swatches["swatches"] = [swatch for swatch in swatches["swatches"] if swatch["id"] != 103]
    collect(Snapshots.of(ofdb, SKY_TAG, swatches), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(db, "select alias, color_id from color_aliases where alias in (?, ?) order by alias", swatch, tag) == [
        {"alias": swatch, "color_id": "elegoo-sky"},
        {"alias": tag, "color_id": "elegoo-sky"},
    ]
    db.close()


def test_the_credits_keep_every_source_a_kept_row_still_names(path: str) -> None:
    with_sheets(path)
    collect(snapshots(), "2026-12-12", path)
    # The Open Filament Database stops listing the only filament with a data sheet; its values stay.
    ofdb = fixture("ofdb")
    ofdb["filaments"] = [f for f in ofdb["filaments"] if f["id"] != "prusa-petg"]
    ofdb["variants"] = [v for v in ofdb["variants"] if v["filament_id"] != "prusa-petg"]
    collect(Snapshots.of(ofdb, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(db, "select missing_since from filaments where id = 'prusa-petg'") == [{"missing_since": "2026-12-13"}]
    assert "maker" in {r["id"] for r in rows(db, "select id from sources")}
    db.close()


def test_the_guard_warns_of_a_color_newly_missing_even_when_another_returns(path: str, tmp_path: Path) -> None:
    ofdb = fixture("ofdb")
    without_jade = copy.deepcopy(ofdb)
    without_jade["variants"] = [v for v in ofdb["variants"] if v["id"] != JADE]
    collect(Snapshots.of(without_jade, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-12", path)
    collect(Snapshots.of(ofdb, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-13", path)
    without_orange = copy.deepcopy(ofdb)
    without_orange["variants"] = [v for v in ofdb["variants"] if v["id"] != PRUSA_ORANGE]
    collect(Snapshots.of(without_jade, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-14", path)
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    # Jade returns and Orange goes: as many colors are missing as before, but one is newly missing.
    collect(Snapshots.of(without_orange, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-15", path)
    status, summary = guard(base, path)
    assert status == 0, summary
    assert "⚠️ 1 more colors no source lists any more" in summary


def test_a_snapshot_given_as_a_file_is_used_even_when_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_fetch() -> dict[str, Any]:
        raise AssertionError("a source given as a file was fetched")

    for name in ("ofdb", "openprinttag", "filamentcolors"):
        monkeypatch.setattr(f"catalog.feeds.download.{name}", no_fetch)
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    given: list[Snapshots] = []
    monkeypatch.setattr("catalog.collect.collect", lambda snapshots, today, sheets: given.append(snapshots))
    args = ["--ofdb", str(empty), "--openprinttag", str(empty), "--filamentcolors", str(empty)]
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, "2026-12-12"])
    main()
    assert given == [Snapshots({}, {}, {})]


def test_a_malformed_file_stops_a_collect_run_before_the_merge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = fixture("ofdb")
    snapshot["variants"][0]["traits"] = {"silk": "yes"}
    given = tmp_path / "all.json"
    given.write_text(json.dumps(snapshot), encoding="utf-8")
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("catalog.collect.collect", lambda *_, **__: pytest.fail("a malformed snapshot was merged"))
    args = ["--ofdb", str(given), "--openprinttag", str(empty), "--filamentcolors", str(empty)]
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, "--save", "saved", "2026-12-12"])
    with pytest.raises(FeedError, match=r"variants\[0\] \(id '[^']+'\)\.traits\.silk is 'yes', not true or false$"):
        main()
    # The snapshot is still saved, as fetched, to be looked at.
    assert json.loads((tmp_path / "saved" / "ofdb.json").read_text(encoding="utf-8")) == snapshot


def test_an_empty_snapshot_of_the_open_filament_database_is_refused(path: str) -> None:
    with pytest.raises(Refused, match="Open Filament Database snapshot that lists 0 colors"):
        collect(Snapshots.of({}, None, None), "2026-12-12", path)


def test_the_context_ships_inside_the_package_and_keeps_order_and_roles() -> None:
    assert CONTEXT_FILE.is_file()
    assert "catalog" in str(CONTEXT_FILE)
    context = json.loads(CONTEXT_FILE.read_text(encoding="utf-8"))["@context"]
    assert context["lab"] == {"@container": "@list"}
    assert "@id" not in context["frontPhoto"]
    assert "@id" not in context["backPhoto"]


def copy_of(path: str, tmp_path: Path) -> str:
    """The catalog as it is now, as the base a later change is guarded against."""
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    return base


class TestTheGuardKeepsEverySavedIdResolving:
    TAG = "7a1d0c2e-0002-4000-8000-000000000001"

    def test_fails_a_change_that_removes_an_alias_no_color_has_as_its_own(self, path: str, tmp_path: Path) -> None:
        collect(snapshots(), "2026-12-12", path)
        base = copy_of(path, tmp_path)
        db = open_catalog(path)
        assert rows(db, "select count(*) n from colors where id = ?", self.TAG) == [{"n": 0}]
        db.execute("delete from color_aliases where alias = ?", (self.TAG,))
        commit(db, "Lose an alias")
        db.close()
        status, summary = guard(base, path)
        assert status == 1
        assert f"❌ 1 color ids that resolved no longer do: {self.TAG}" in summary
        # The row count still explains it.
        assert "⚠️ 1 rows removed from color_aliases" in summary

    def test_fails_a_change_that_points_an_alias_at_no_color(self, path: str, tmp_path: Path) -> None:
        collect(snapshots(), "2026-12-12", path)
        base = copy_of(path, tmp_path)
        db = open_catalog(path)
        db.execute("update color_aliases set color_id = 'nothing' where alias = ?", (self.TAG,))
        commit(db, "Break an alias")
        db.close()
        assert guard(base, path)[0] == 1

    def test_passes_an_alias_that_becomes_a_colors_own_id(self, path: str, tmp_path: Path) -> None:
        collect(snapshots(), "2026-12-12", path)
        base = copy_of(path, tmp_path)
        ofdb = fixture("ofdb")
        ofdb["variants"] = [variant for variant in ofdb["variants"] if variant["id"] != RED]
        collect(Snapshots.of(ofdb, fixture("openprinttag"), fixture("filamentcolors")), "2026-12-13", path)
        db = open_catalog(path)
        assert rows(db, "select count(*) n from color_aliases where alias = ?", self.TAG) == [{"n": 0}]
        db.close()
        status, summary = guard(base, path)
        assert status == 0, summary
        assert "All guards pass." in summary

    def test_passes_an_alias_that_follows_its_color_to_the_id_it_has_now(self, path: str, tmp_path: Path) -> None:
        collect(Snapshots.of(fixture("ofdb"), SKY_TAG, fixture("filamentcolors")), "2026-12-12", path)
        base = copy_of(path, tmp_path)
        # As above: the Open Filament Database adds Sky Blue, and FilamentColors.xyz drops its swatch, so
        # OpenPrintTag's id and the swatch's both become aliases of the database's id.
        ofdb = fixture("ofdb")
        ofdb["brands"].append({"id": "brand-elegoo", "name": "Elegoo"})
        ofdb["filaments"].append({"id": "elegoo-pla", "name": "PLA", "brand_id": "brand-elegoo", "material": "PLA"})
        ofdb["variants"].append(
            {"id": "elegoo-sky", "filament_id": "elegoo-pla", "name": "Sky Blue", "color_hex": "#7EC8E3"}
        )
        swatches = fixture("filamentcolors")
        swatches["swatches"] = [swatch for swatch in swatches["swatches"] if swatch["id"] != 103]
        collect(Snapshots.of(ofdb, SKY_TAG, swatches), "2026-12-13", path)
        db = open_catalog(path)
        assert rows(db, "select color_id from color_aliases where alias = ?", id("filamentcolors:103")) == [
            {"color_id": "elegoo-sky"}
        ]
        db.close()
        status, summary = guard(base, path)
        assert status == 0, summary

    def test_passes_the_catalog_against_itself(self, path: str, tmp_path: Path) -> None:
        collect(snapshots(), "2026-12-12", path)
        assert guard(copy_of(path, tmp_path), path)[0] == 0


class TestPublishingReadsOneCommit:
    def test_every_file_is_written_from_the_commit_the_run_started_at(
        self, path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        collect(snapshots(), "2026-12-12", path)
        written = artifact.plain_copy

        def then_commit(db: Any, target: str) -> None:
            written(db, target)
            # Another run commits between the SQLite copy and the JSON lines.
            other = open_catalog(path)
            other.execute("update colors set name = 'New Red' where id = ?", (RED,))
            assert commit(other, "Rename Red") is not None
            other.close()

        monkeypatch.setattr(artifact, "plain_copy", then_commit)
        out = tmp_path / "out"
        publish(str(out), "2026.12.12", path)
        copy = str(tmp_path / "catalog.sqlite")
        Path(copy).write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
        assert plain.read(copy, f"select name from colors where id = '{RED}'") == [["Red"]]
        index = [json.loads(line) for line in gzip.decompress((out / "index.jsonl.gz").read_bytes()).splitlines()]
        assert next(line["name"] for line in index if line["@id"] == f"color:{RED}") == "Red"
        brand = gzip.decompress((out / "brands/brand-bambu.jsonl.gz").read_bytes()).decode()
        assert "New Red" not in brand
        # The commit did land: the next run publishes it.
        db = open_catalog(path)
        assert rows(db, "select name from colors where id = ?", RED) == [{"name": "New Red"}]
        db.close()

    def test_an_empty_file_is_refused_and_left_empty(self, tmp_path: Path) -> None:
        empty = tmp_path / "catalog.db"
        empty.write_bytes(b"")
        with pytest.raises(ValueError, match="empty file"):
            publish(str(tmp_path / "out"), "2026.12.12", str(empty))
        assert empty.read_bytes() == b""
        assert not (tmp_path / "out").exists()
