"""Collecting the merged catalog into catalog.db, migrating one made before the merge, and publishing it."""

import copy
import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from catalog.collect import (
    Refused,
    Sheets,
    Snapshots,
    _forget,
    _known,
    _parser,
    _save,
    _sheets_of,
    _SheetWork,
    collect,
    main,
)
from catalog.datasheets import recheck
from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.recheck import SheetText
from catalog.datasheets.record import DatasheetRecord
from catalog.export import artifact
from catalog.export.artifact import RetiredHeld, check_aliases, check_retired, plain_copy
from catalog.export.jsonld import CONTEXT_FILE
from catalog.feeds.shape import FeedError
from catalog.merge.ids import id
from catalog.publish import publish
from catalog.scrape import _write as scrape_write
from catalog.storage import plain, tables
from catalog.storage.compare import guard
from catalog.storage.dolt import commit, connect, open_catalog, put_record, put_sheet_checks, rows
from catalog.storage.schema import migrate
from catalog.storage.sheet_errata import sheet_errata
from tests import helpers
from tests.merge.test_merge import JADE, PRUSA_ORANGE, RED, REUSED, SKY_TAG, acme_tags, fixture, with_elegoo_sky


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "catalog.db")


def snapshots() -> Snapshots:
    return Snapshots.of(fixture("ofdb"), fixture("openprinttag"))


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
    red = rows(db, "select hex, lab_l, pantone, families, sources from colors where id = ?", RED)[0]
    assert (red["hex"], red["lab_l"], red["pantone"]) == ("#C12E1F", 45.1, None)
    assert json.loads(red["families"]) == ["red"]
    assert json.loads(red["sources"])["lab"] == "openprinttag"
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
        (r["property"], r["source"], r["made"], r["low"], r["high"], r["approximate"])
        for r in rows(db, "select * from measurements where filament_id = 'prusa-petg' order by position")
    ] == [
        ("tensile_strength", "maker", "printed", None, None, 0),
        ("heat_deflection_045", "maker", "printed", None, None, 0),
        ("vicat_softening", "ofdb", "printed", None, None, 0),
        ("flexural_strength", "ofdb", "moulded", None, None, 0),
        ("impact_strength", "ofdb", None, None, None, 0),
        ("melt_flow_rate", "ofdb", None, None, None, 0),
    ]
    assert [r["id"] for r in rows(db, "select id from sources")] == ["maker", "ofdb", "openprinttag"]
    assert rows(db, "select count(*) n from brands") == [{"n": 4}]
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
    assert collect(Snapshots.of(renamed, fixture("openprinttag")), "2026-12-14", path)
    db = open_catalog(path)
    assert rows(db, "select checked_at from checks where source = 'ofdb'") == [{"checked_at": "2026-12-14"}]
    db.close()


def test_what_a_source_stops_listing_stays_marked_and_returns_when_it_lists_it_again(path: str) -> None:
    collect(snapshots(), "2026-12-12", path)
    dropped = fixture("openprinttag")
    dropped["materials"] = [m for m in dropped["materials"] if not m["slug"].startswith("polymaker")]
    collect(Snapshots.of(fixture("ofdb"), dropped), "2026-12-13", path)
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
    collect(Snapshots.of(fixture("ofdb"), SKY_TAG), "2026-12-12", path)
    db = open_catalog(path)
    (saved,) = [r["id"] for r in rows(db, "select id from colors where name = 'Sky Blue'")]
    db.close()
    collect(Snapshots.of(with_elegoo_sky(), SKY_TAG), "2026-12-13", path)
    db = open_catalog(path)
    # The id resolves through the aliases first, then the colors: see the README.
    found = rows(
        db,
        "select c.id, c.origin, c.missing_since from colors c where c.id = "
        "coalesce((select color_id from color_aliases where alias = ?), ?)",
        saved,
        saved,
    )
    assert found == [{"id": "elegoo-sky", "origin": "ofdb", "missing_since": None}]
    # Its id is an alias of the color it is now, so the row it had goes: an id names one color.
    assert rows(db, "select count(*) n from colors where id = ?", saved) == [{"n": 0}]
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
    collect(Snapshots.of(ofdb, fixture("openprinttag")), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(db, "select count(*) n from color_aliases where alias = ?", tag) == [{"n": 0}]
    assert rows(db, "select missing_since from colors where id = ?", tag) == [{"missing_since": None}]
    assert rows(db, "select missing_since from colors where id = ?", RED) == [{"missing_since": "2026-12-13"}]
    db.close()


def test_a_source_that_drops_many_of_its_colors_at_once_is_refused(path: str) -> None:
    tags = acme_tags([(f"acme-pla-shade-{at}", f"PLA Shade {at}", f"#{at:06x}ff") for at in range(200)])
    collect(Snapshots.of(fixture("ofdb"), tags), "2026-12-12", path)
    with pytest.raises(Refused, match=r"OpenPrintTag snapshot that lists 0 colors and drops 200 of 200"):
        collect(Snapshots.of(fixture("ofdb"), {**tags, "materials": []}), "2026-12-13", path)
    fewer = copy.deepcopy(tags)
    fewer["materials"] = fewer["materials"][60:]
    with pytest.raises(Refused, match="drops 60 of 200"):
        collect(Snapshots.of(fixture("ofdb"), fewer), "2026-12-13", path)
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
    collect(Snapshots.of(ofdb, fixture("openprinttag")), "2026-12-13", path)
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
    assert [source["id"] for source in manifest["sources"]] == ["maker", "ofdb", "openprinttag"]
    assert manifest["attribution"].startswith("Catalog data from the Open Filament Database")


#: OpenPrintTag's id for Elegoo's Sky Blue, and for a second record of it.
SKY = "7a1d0c2e-0003-4000-8000-000000000001"
SKY_AGAIN = "7a1d0c2e-0003-4000-8000-000000000002"


def sky_twice() -> dict[str, Any]:
    """``SKY_TAG`` with a second record of the same color, under an id of its own."""
    tag: dict[str, Any] = copy.deepcopy(SKY_TAG)
    tag["materials"].append({**tag["materials"][0], "uuid": SKY_AGAIN, "slug": "elegoo-pla-sky-blue-again"})
    return tag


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
        Snapshots.of(fixture("ofdb"), with_acme("PLA Teal", "acme-pla-teal", "#008080ff", 1000)),
        "2026-12-12",
        path,
    )
    collect(Snapshots.of(fixture("ofdb"), fixture("openprinttag")), "2026-12-13", path)
    # OpenPrintTag reuses Teal's UUID for another color.
    orange = with_acme("PLA Orange", "acme-pla-orange", "#ff8000ff", 750)
    collect(Snapshots.of(fixture("ofdb"), orange), "2026-12-14", path)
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
    collect(Snapshots.of(fixture("ofdb"), sky_twice()), "2026-12-12", path)
    db = open_catalog(path)
    assert rows(db, "select color_id from color_aliases where alias = ?", SKY_AGAIN) == [{"color_id": SKY}]
    db.close()
    # The Open Filament Database adds Sky Blue, and OpenPrintTag stops listing its second record of it.
    collect(Snapshots.of(with_elegoo_sky(), SKY_TAG), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(
        db, "select alias, color_id from color_aliases where alias in (?, ?) order by alias", SKY, SKY_AGAIN
    ) == [
        {"alias": SKY, "color_id": "elegoo-sky"},
        {"alias": SKY_AGAIN, "color_id": "elegoo-sky"},
    ]
    db.close()


def test_the_credits_keep_every_source_a_kept_row_still_names(path: str) -> None:
    with_sheets(path)
    collect(snapshots(), "2026-12-12", path)
    # The Open Filament Database stops listing the only filament with a data sheet; its values stay.
    ofdb = fixture("ofdb")
    ofdb["filaments"] = [f for f in ofdb["filaments"] if f["id"] != "prusa-petg"]
    ofdb["variants"] = [v for v in ofdb["variants"] if v["filament_id"] != "prusa-petg"]
    collect(Snapshots.of(ofdb, fixture("openprinttag")), "2026-12-13", path)
    db = open_catalog(path)
    assert rows(db, "select missing_since from filaments where id = 'prusa-petg'") == [{"missing_since": "2026-12-13"}]
    assert "maker" in {r["id"] for r in rows(db, "select id from sources")}
    db.close()


def test_the_guard_warns_of_a_color_newly_missing_even_when_another_returns(path: str, tmp_path: Path) -> None:
    ofdb = fixture("ofdb")
    without_jade = copy.deepcopy(ofdb)
    without_jade["variants"] = [v for v in ofdb["variants"] if v["id"] != JADE]
    collect(Snapshots.of(without_jade, fixture("openprinttag")), "2026-12-12", path)
    collect(Snapshots.of(ofdb, fixture("openprinttag")), "2026-12-13", path)
    without_orange = copy.deepcopy(ofdb)
    without_orange["variants"] = [v for v in ofdb["variants"] if v["id"] != PRUSA_ORANGE]
    collect(Snapshots.of(without_jade, fixture("openprinttag")), "2026-12-14", path)
    base = str(tmp_path / "base.db")
    Path(base).write_bytes(Path(path).read_bytes())
    # Jade returns and Orange goes: as many colors are missing as before, but one is newly missing.
    collect(Snapshots.of(without_orange, fixture("openprinttag")), "2026-12-15", path)
    status, summary = guard(base, path)
    assert status == 0, summary
    assert "⚠️ 1 more colors no source lists any more" in summary


def test_a_snapshot_given_as_a_file_is_used_even_when_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_fetch() -> dict[str, Any]:
        raise AssertionError("a source given as a file was fetched")

    for name in ("ofdb", "openprinttag"):
        monkeypatch.setattr(f"catalog.feeds.download.{name}", no_fetch)
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    given: list[Snapshots] = []
    monkeypatch.setattr("catalog.collect.collect", lambda snapshots, today, sheets: given.append(snapshots))
    args = ["--ofdb", str(empty), "--openprinttag", str(empty)]
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, "2026-12-12"])
    main()
    assert given == [Snapshots({}, {})]


def test_a_malformed_file_stops_a_collect_run_before_the_merge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = fixture("ofdb")
    snapshot["variants"][0]["traits"] = {"silk": "yes"}
    given = tmp_path / "all.json"
    given.write_text(json.dumps(snapshot), encoding="utf-8")
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("catalog.collect.collect", lambda *_, **__: pytest.fail("a malformed snapshot was merged"))
    args = ["--ofdb", str(given), "--openprinttag", str(empty)]
    monkeypatch.setattr("sys.argv", ["catalog-collect", *args, "--save", "saved", "2026-12-12"])
    with pytest.raises(FeedError, match=r"variants\[0\] \(id '[^']+'\)\.traits\.silk is 'yes', not true or false$"):
        main()
    # The snapshot is still saved, as fetched, to be looked at.
    assert json.loads((tmp_path / "saved" / "ofdb.json").read_text(encoding="utf-8")) == snapshot


def test_an_empty_snapshot_of_the_open_filament_database_is_refused(path: str) -> None:
    with pytest.raises(Refused, match="Open Filament Database snapshot that lists 0 colors"):
        collect(Snapshots.of({}, None), "2026-12-12", path)


def test_the_context_ships_inside_the_package_and_keeps_order_and_roles() -> None:
    assert CONTEXT_FILE.is_file()
    assert "catalog" in str(CONTEXT_FILE)
    context = json.loads(CONTEXT_FILE.read_text(encoding="utf-8"))["@context"]
    assert context["lab"] == {"@container": "@list"}
    # FilamentColors.xyz's swatch photos are not published, so the context names none.
    assert "frontPhoto" not in context
    assert "backPhoto" not in context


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
        collect(Snapshots.of(ofdb, fixture("openprinttag")), "2026-12-13", path)
        db = open_catalog(path)
        assert rows(db, "select count(*) n from color_aliases where alias = ?", self.TAG) == [{"n": 0}]
        db.close()
        status, summary = guard(base, path)
        assert status == 0, summary
        assert "All guards pass." in summary

    def test_passes_an_alias_that_follows_its_color_to_the_id_it_has_now(self, path: str, tmp_path: Path) -> None:
        collect(Snapshots.of(fixture("ofdb"), sky_twice()), "2026-12-12", path)
        base = copy_of(path, tmp_path)
        # As above: the Open Filament Database adds Sky Blue, and OpenPrintTag drops its second record of
        # it, so both of OpenPrintTag's ids become aliases of the database's id.
        collect(Snapshots.of(with_elegoo_sky(), SKY_TAG), "2026-12-13", path)
        db = open_catalog(path)
        assert rows(db, "select color_id from color_aliases where alias = ?", SKY_AGAIN) == [{"color_id": "elegoo-sky"}]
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


#: Ids FilamentColors.xyz, since retired, gave: two colors of a filament it made up, Bambu Lab "PLA",
#: and its swatch of the Open Filament Database's Red.
JADE_SWATCH, LAVA_SWATCH, RED_SWATCH = id("filamentcolors:201"), id("filamentcolors:202"), id("filamentcolors:101")


def with_retired_rows(path: str) -> None:
    """The catalog as the runs after FilamentColors.xyz was retired left it: a brand only it listed,
    a filament it made up with two colors, a size and a store link of one, a value it gave the Open
    Filament Database's Red, its id for Red, and its credit and its check."""
    collect(snapshots(), "2026-12-12", path)
    db = open_catalog(path)
    db.execute(
        "insert into brands (id, name, origin, missing_since)"
        " values ('fc-brand', 'Swatchy', 'filamentcolors', '2026-12-12')"
    )
    db.executemany(
        "insert into filaments (id, brand_id, name, material, origin, sources, missing_since)"
        " values (?, ?, ?, ?, ?, ?, ?)",
        [
            ("fc-bambu-pla", "brand-bambu", "PLA", "PLA", "filamentcolors", "{}", "2026-12-12"),
            ("fc-swatchy-pla", "fc-brand", "PLA", "PLA", "filamentcolors", "{}", "2026-12-12"),
        ],
    )
    db.executemany(
        """insert into colors (id, filament_id, name, hex, origin, sources, missing_since)
           values (?, 'fc-bambu-pla', ?, ?, 'filamentcolors', '{"hex":"filamentcolors"}', '2026-12-12')""",
        [(JADE_SWATCH, "Jade White", "#ECEADE"), (LAVA_SWATCH, "Lava Gray", "#8B9398")],
    )
    db.execute("insert into sizes (color_id, diameter, refill, weight) values (?, 1.75, 0, 1000)", (LAVA_SWATCH,))
    db.execute(
        "insert into store_links (color_id, diameter, refill, weight, store, url, source)"
        " values (?, 1.75, 0, 1000, 'shop', 'https://example.com', 'filamentcolors')",
        (LAVA_SWATCH,),
    )
    db.execute(
        "update colors set pantone = '7626 C', sources = json_set(sources, '$.pantone', 'filamentcolors') where id = ?",
        (RED,),
    )
    db.executemany(
        "insert into color_aliases values (?, ?, 'filamentcolors', null)",
        [(RED_SWATCH, RED), (JADE_SWATCH + "-x", JADE)],
    )
    db.execute(
        "insert into sources values ('filamentcolors', 'FilamentColors.xyz', 'CC BY 4.0', "
        "'https://filamentcolors.xyz', 'FilamentColors.xyz (CC BY 4.0, https://filamentcolors.xyz)')"
    )
    db.execute("insert into checks values ('filamentcolors', '2026-12-12')")
    commit(db, "What FilamentColors.xyz left")
    db.close()


def finds(db: Any, id: str) -> list[dict[str, Any]]:
    """The color a spool saved with ``id`` finds, by the README's lookup."""
    return rows(
        db,
        "select id, name, missing_since from colors where id = coalesce((select color_id from color_aliases "
        "where alias = ?), ?)",
        id,
        id,
    )


class TestARetiredSource:
    def test_loses_every_row_it_made_and_every_id_it_gave(
        self, path: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with_retired_rows(path)
        base = copy_of(path, tmp_path)
        capsys.readouterr()
        collect(snapshots(), "2026-12-13", path)
        out = capsys.readouterr().out
        assert (
            "rows a retired source made, removed: 2 color_aliases, 1 sizes, 1 store_links, 2 colors,"
            " 2 filaments, 1 sources, 1 brands, 1 values" in out
        )
        db = open_catalog(path)
        for table in ("brands", "filaments", "colors"):
            assert rows(db, f"select count(*) n from {table} where origin = 'filamentcolors'") == [{"n": 0}]
        assert rows(db, "select count(*) n from color_aliases where source = 'filamentcolors'") == [{"n": 0}]
        assert rows(db, "select count(*) n from sizes where color_id = ?", LAVA_SWATCH) == [{"n": 0}]
        # No id it gave finds a color; Red keeps its own, and Bambu Lab, which a source lists, stays.
        for gone in (JADE_SWATCH, LAVA_SWATCH, RED_SWATCH):
            assert finds(db, gone) == []
        assert finds(db, RED) == [{"id": RED, "name": "Red", "missing_since": None}]
        assert rows(db, "select count(*) n from brands where id = 'brand-bambu'") == [{"n": 1}]
        db.close()
        status, summary = guard(base, path)
        assert status == 0, summary
        assert "2 colors a retired source made removed, with the ids it gave" in summary
        assert "1 brands a retired source made removed" in summary

    def test_the_guard_still_fails_any_other_row_removed(self, path: str, tmp_path: Path) -> None:
        with_retired_rows(path)
        base = copy_of(path, tmp_path)
        collect(snapshots(), "2026-12-13", path)
        db = open_catalog(path)
        db.execute("delete from colors where id = ?", (RED,))
        commit(db, "Lose a listed color")
        db.close()
        status, summary = guard(base, path)
        assert status == 1
        assert f"1 colors removed: {RED}" in summary
        assert "color ids that resolved no longer do" in summary

    def test_publishes_a_catalog_whose_aliases_prism3d_reads(self, path: str, tmp_path: Path) -> None:
        with_retired_rows(path)
        collect(snapshots(), "2026-12-13", path)
        db = open_catalog(path)
        check_aliases(db)
        plain_copy(db, str(tmp_path / "catalog.sqlite"))
        db.close()

    def test_leaves_no_value_on_a_listed_color(self, path: str) -> None:
        with_retired_rows(path)
        collect(snapshots(), "2026-12-13", path)
        db = open_catalog(path)
        red = rows(db, "select pantone, sources from colors where id = ?", RED)[0]
        assert red["pantone"] is None
        assert "filamentcolors" not in json.loads(red["sources"]).values()
        db.close()

    def test_loses_its_credit_and_its_check(self, path: str) -> None:
        with_retired_rows(path)
        collect(snapshots(), "2026-12-13", path)
        db = open_catalog(path)
        assert [r["id"] for r in rows(db, "select id from sources")] == ["ofdb", "openprinttag"]
        assert rows(db, "select count(*) n from checks where source = 'filamentcolors'") == [{"n": 0}]
        db.close()

    def test_keeps_every_id_it_gave_so_none_names_a_color_again(self, path: str, tmp_path: Path) -> None:
        with_retired_rows(path)
        collect(snapshots(), "2026-12-13", path)
        base = copy_of(path, tmp_path)
        db = open_catalog(path)
        given = {r["id"] for r in rows(db, "select id from retired_ids")}
        assert given == {JADE_SWATCH, LAVA_SWATCH, RED_SWATCH, JADE_SWATCH + "-x"}
        # A later change that gives one to a color fails the guard, and publishing refuses it.
        db.execute("insert into color_aliases values (?, ?, 'ofdb', null)", (LAVA_SWATCH, RED))
        commit(db, "Give a retired id to Red")
        with pytest.raises(RetiredHeld, match="1 retired ids that find a color"):
            check_retired(db)
        db.close()
        status, summary = guard(base, path)
        assert status == 1
        assert f"1 ids a retired source gave find a color again: {LAVA_SWATCH}" in summary

    def test_clears_its_values_from_a_row_another_source_made_that_no_source_lists(self, path: str) -> None:
        with_retired_rows(path)
        db = open_catalog(path)
        db.execute("begin")
        db.execute("update colors set missing_since = '2026-12-12' where id = ?", (RED,))
        # A brand it made that a listed filament names stays, as that filament's source's.
        db.execute("update brands set origin = 'filamentcolors' where id = 'brand-bambu'")
        counts = tables.drop_retired(db)
        assert counts["values"] == 1
        red = rows(db, "select pantone, sources from colors where id = ?", RED)[0]
        assert red["pantone"] is None
        assert "filamentcolors" not in json.loads(red["sources"]).values()
        assert rows(db, "select origin from brands where id = 'brand-bambu'") == [{"origin": "ofdb"}]
        assert rows(db, "select count(*) n from brands where id = 'fc-brand'") == [{"n": 0}]
        check_retired(db)
        db.execute("rollback")
        db.close()

    def test_a_scrape_removes_it_too(self, path: str) -> None:
        with_retired_rows(path)
        db = open_catalog(path)
        with pytest.raises(RetiredHeld):
            check_retired(db)
        assert scrape_write(db, []) == ([], True)
        check_retired(db)
        db.close()

    def test_a_catalog_with_its_swatch_columns_loses_them(self, path: str) -> None:
        collect(snapshots(), "2026-12-12", path)
        db = open_catalog(path)
        db.execute("alter table colors add column measured_front_photo text")
        db.execute("update colors set measured_front_photo = 'https://filamentcolors.xyz/media/a.jpg'")
        commit(db, "A catalog from before the swatches were dropped")
        db.close()
        collect(snapshots(), "2026-12-13", path)
        db = open_catalog(path)
        assert "measured_front_photo" not in {
            r["name"] for r in rows(db, "select name from pragma_table_info('colors')")
        }
        db.close()


def test_each_snapshot_is_saved_as_fetched_in_a_folder_made_for_it(tmp_path: Path) -> None:
    _save({"ofdb": {"brands": []}, "openprinttag": None}, tmp_path / "a" / "b")
    assert json.loads((tmp_path / "a" / "b" / "ofdb.json").read_text(encoding="utf-8")) == {"brands": []}
    assert (tmp_path / "a" / "b" / "openprinttag.json").read_text(encoding="utf-8") == "null"


def test_the_command_line_defaults_to_sheets_checked_today() -> None:
    args = _parser().parse_args([])
    assert (args.ofdb, args.openprinttag, args.save, args.no_sheets) == (None, None, None, False)
    assert _parser().parse_args(["--no-sheets", "2026-12-14"]).today == "2026-12-14"


def test_a_run_that_checks_no_sheets_checks_none_and_forgets_none(path: str) -> None:
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(db, [("f", "https://example.test/f.pdf", "2026-12-14", None, "HTTP 404", None)])
    assert _sheets_of(db, None, "2026-12-14") == _SheetWork()
    assert not _forget(db, None, 1, "2026-12-14")
    assert not _forget(db, set(), 1, "2026-12-14")
    assert _forget(db, {("g", "https://example.test/g.pdf")}, 1, "2026-12-14")
    assert rows(db, "select count(*) n from sheet_checks") == [{"n": 0}]
    db.execute("rollback")
    db.close()


def test_a_snapshot_that_unlinks_too_many_checked_sheets_forgets_none_and_publishes_none(
    path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(
        db, [(f"f{n}", f"https://example.test/{n}.pdf", "2026-12-14", None, "HTTP 404", None) for n in range(20)]
    )
    # Twelve of twenty unlinked: more than ten, and more than a quarter. Kept, but marked: no errata.
    linked = {(f"f{n}", f"https://example.test/{n}.pdf") for n in range(8)}
    assert _forget(db, linked, 20, "2026-12-14")
    assert rows(db, "select count(*) n from sheet_checks") == [{"n": 20}]
    assert "links none of 12 of 20 checked sheets; their checks are kept" in capsys.readouterr().out
    assert sorted(each.filament_id for each in sheet_errata(db)) == sorted(f"f{n}" for n in range(8))
    # The same snapshot again marks nothing new; the day stays the first one.
    assert not _forget(db, linked, 20, "2026-12-15")
    assert rows(db, "select distinct unlinked from sheet_checks where unlinked is not null") == [
        {"unlinked": "2026-12-14"}
    ]
    # Four of twenty is a few moved links: forgotten, and the rest linked again.
    assert _forget(db, {(f"f{n}", f"https://example.test/{n}.pdf") for n in range(16)}, 20, "2026-12-16")
    assert rows(db, "select count(*) n from sheet_checks") == [{"n": 16}]
    assert len(sheet_errata(db)) == 16
    db.execute("rollback")
    db.close()


def test_the_guard_counts_the_checks_kept_before_the_run_not_those_it_wrote(
    path: str, capsys: pytest.CaptureFixture[str]
) -> None:
    db = open_catalog(path)
    db.execute("begin")
    put_sheet_checks(
        db, [(f"f{n}", f"https://example.test/{n}.pdf", "2026-12-14", None, None, None) for n in range(12)]
    )
    known = _known(db)
    # The run then checks forty sheets of its own: twelve of the twelve known are still too many.
    linked = {(f"g{n}", f"https://example.test/g{n}.pdf") for n in range(40)}
    put_sheet_checks(db, [(*where, "2026-12-14", None, None, None) for where in sorted(linked)])
    assert _forget(db, linked, known, "2026-12-14")
    assert "links none of 12 of 12 checked sheets" in capsys.readouterr().out
    assert rows(db, "select count(*) n from sheet_checks") == [{"n": 52}]
    db.execute("rollback")
    db.close()


def test_a_run_holds_back_a_published_value_a_check_now_fails_without_reading_its_sheet(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sheet = helpers.fixture("bambu-v3.txt")
    record = helpers.record_of(read_bambu(sheet), "Bambu Lab", filament="bambu-abs", name="ABS")
    next(each for each in record["measurements"] if each["property"] == "tensile_modulus")["value"] = 25000
    db = open_catalog(path)
    put_record(db, record)
    monkeypatch.setattr(recheck, "_from_cache", lambda _: SheetText(sheet))
    snapshot = {"brands": [], "filaments": [{"id": "bambu-abs", "material": "ABS"}]}
    work = _sheets_of(db, Sheets(snapshot, fetch=False), "2026-12-19")  # type: ignore[arg-type]
    db.close()
    [held] = work.rechecked
    assert (work.checked, held["filament"]) == ([], "bambu-abs")
    assert 25000 not in [each["value"] for each in held["measurements"]]
