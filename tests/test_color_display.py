"""Reviewed display data goes into the published SQLite, not into identity or matching."""

import gzip
from contextlib import closing
from pathlib import Path

import pytest

from catalog.collect import Snapshots, collect
from catalog.publish import publish
from catalog.storage import plain
from catalog.storage.color_display import name_rows, swatch_rows
from catalog.storage.dolt import commit, connect, read_committed, rows
from tests.merge.test_merge import RED, fixture
from tests.test_collect import snapshots

REPO = Path(__file__).resolve().parents[1]
YELLOW = "5c73c7b4-bae8-53e3-9477-bae58cd8727c"
RED_ALIAS = "7a1d0c2e-0002-4000-8000-000000000001"
ORANGE = "63ecdf0c-7809-5d6e-996c-71119096c5e6"


def name_entry(color: str, locale: str = "en", name: str = "Red", provenance: str = "catalog_translation") -> str:
    return f'\n[[names]]\ncolor_id = "{color}"\nlocale = "{locale}"\nname = "{name}"\nprovenance = "{provenance}"\n'


def test_reviewed_names_publish_with_provenance_but_do_not_change_identity(tmp_path: Path) -> None:
    path = str(tmp_path / "catalog.db")
    out = tmp_path / "release"
    data = tmp_path / "color-names.toml"
    sqlite = tmp_path / "catalog.sqlite"
    collect(snapshots(), "2026-12-12", path)
    publish(str(out), "1", path)
    index = (out / "index.jsonl.gz").read_bytes()
    sqlite.write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
    assert plain.read(str(sqlite), "select * from color_names") == []
    original = plain.read(str(sqlite), "select * from colors order by id")
    aliases = plain.read(str(sqlite), "select * from color_aliases order by alias")

    data.write_text(
        name_entry(RED, name="Scarlet", provenance="manufacturer")
        + 'url = "https://example.test/maker"\n'
        + name_entry(RED)
        + name_entry(RED, locale="pt-BR", name="Vermelho")
    )
    assert collect(snapshots(), "2026-12-13", path) is not None
    assert collect(snapshots(), "2026-12-14", path) is None
    publish(str(out), "1", path)
    sqlite.write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
    assert plain.read(str(sqlite), "select * from color_names order by color_id, locale") == [
        [RED, "en", "Scarlet", "manufacturer", "https://example.test/maker"],
        [RED, "pt-BR", "Vermelho", "catalog_translation", None],
    ]
    assert plain.read(str(sqlite), "select * from colors order by id") == original
    assert plain.read(str(sqlite), "select * from color_aliases order by alias") == aliases
    assert (out / "index.jsonl.gz").read_bytes() == index

    # Withdraw the manufacturer entry, then the translation; neither change needs new source data.
    data.write_text(name_entry(RED))
    assert collect(snapshots(), "2026-12-15", path) is not None
    with read_committed(path) as saved:
        assert rows(saved.db, "select name, provenance from color_names") == [
            {"name": "Red", "provenance": "catalog_translation"}
        ]
    data.unlink()
    assert collect(snapshots(), "2026-12-16", path) is not None
    with read_committed(path) as saved:
        assert not rows(saved.db, "select * from color_names")


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (name_entry(RED, locale="en_US"), "invalid display locale"),
        (name_entry(RED, locale="en-us"), "invalid display locale"),
        (name_entry(RED, name=" "), "nonblank name"),
        (name_entry(RED, provenance="automatic"), "invalid name provenance"),
        (name_entry(RED, provenance="manufacturer"), "nonblank url"),
        (name_entry(RED) + 'url = "not a URL"\n', "expected an HTTP"),
        (name_entry(RED_ALIAS), "not a canonical color ID"),
        (name_entry("missing"), "not a canonical color ID"),
        (name_entry(RED) * 2, "duplicate catalog_translation"),
        (name_entry(RED) + "extra = true\n", "unknown fields"),
        ("names = true\n", "expected"),
        ("[invalid", "Expected"),
    ],
)
def test_invalid_reviewed_names_rollback_collection(tmp_path: Path, entry: str, message: str) -> None:
    path = str(tmp_path / "catalog.db")
    collect(snapshots(), "2026-12-12", path)
    before = Path(path).read_bytes()
    (tmp_path / "color-names.toml").write_text(entry)
    with pytest.raises(ValueError, match=message):
        collect(snapshots(), "2026-12-13", path)
    assert Path(path).read_bytes() == before


def test_publish_refuses_invalid_names_in_a_committed_catalog(tmp_path: Path) -> None:
    path = str(tmp_path / "catalog.db")
    collect(snapshots(), "2026-12-12", path)
    with closing(connect(path)) as db:
        db.execute("insert into color_names values (?, 'en', 'Red', 'catalog_translation', null)", ("missing",))
        commit(db, "Broken reference")
    with pytest.raises(ValueError, match="not a canonical color ID"):
        publish(str(tmp_path / "release"), "1", path)


def test_starter_names_are_for_existing_3d_fila_colors() -> None:
    with read_committed(str(REPO / "catalog.db")) as saved:
        names = name_rows(saved.db, REPO / "color-names.toml")
        for color_id, locale, _, provenance, _ in names:
            assert rows(
                saved.db,
                "select b.name brand, f.name filament from colors c join filaments f on f.id = c.filament_id "
                "join brands b on b.id = f.brand_id where c.id = ?",
                color_id,
            ) == [{"brand": "3D Fila", "filament": "PLA"}]
            assert (locale, provenance) == ("en", "catalog_translation")
        assert [name for color_id, _, name, _, _ in names if color_id == YELLOW] == ["Yellow"]
        assert rows(saved.db, "select name from colors where id = ?", YELLOW) == [{"name": "Amarelo"}]


def swatch_entry(color: str, hex_code: str = "#FF8C00") -> str:
    return f'\n[[swatches]]\ncolor_id = "{color}"\nhex = "{hex_code}"\nwhy = "Generic review example."\n'


def test_only_named_colors_without_either_sourced_swatch_get_the_reviewed_fallback(tmp_path: Path) -> None:
    path = str(tmp_path / "catalog.db")
    out = tmp_path / "release"
    sqlite = tmp_path / "catalog.sqlite"
    ofdb = fixture("ofdb")
    reviewed = {"id": "reviewed", "filament_id": "bambu-pla-basic", "name": "Orange"}
    ofdb["variants"].extend(
        [
            reviewed,
            {"id": "unknown", "filament_id": "bambu-pla-basic", "name": "Unknown"},
            {
                "id": "multicolor",
                "filament_id": "bambu-pla-basic",
                "name": "Yellow and Blue",
                "color_hexes": ["#FFFF00", "#0000FF"],
            },
        ]
    )
    tags = fixture("openprinttag")
    collect(Snapshots.of(ofdb, tags), "2026-12-12", path)
    publish(str(out), "1", path)
    jsonl = {file.relative_to(out): file.read_bytes() for file in out.rglob("*.jsonl.gz")}
    sqlite.write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
    original_colors = plain.read(str(sqlite), "select * from colors order by id")
    original_aliases = plain.read(str(sqlite), "select * from color_aliases order by alias")

    (tmp_path / "color-names.toml").write_text(name_entry("reviewed", name="Different display text"))
    (tmp_path / "color-swatches.toml").write_text(
        swatch_entry(RED) + swatch_entry("reviewed") + swatch_entry("multicolor")
    )
    assert collect(Snapshots.of(ofdb, tags), "2026-12-13", path) is not None
    publish(str(out), "1", path)
    sqlite.write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
    assert plain.read(str(sqlite), "select * from color_swatches") == [["reviewed", "#FF8C00"]]
    assert plain.read(
        str(sqlite),
        "select c.id, c.hex, c.hexes, s.hex from colors c left join color_swatches s on s.color_id = c.id"
        f" where c.id in ('multicolor', 'reviewed', 'unknown', '{RED}') order by c.id",
    ) == [
        [RED, "#C12E1F", "[]", None],
        ["multicolor", None, '["#FFFF00","#0000FF"]', None],
        ["reviewed", None, "[]", "#FF8C00"],
        ["unknown", None, "[]", None],
    ]
    assert plain.read(str(sqlite), "select * from colors order by id") == original_colors
    assert plain.read(str(sqlite), "select * from color_aliases order by alias") == original_aliases
    assert {file.relative_to(out): file.read_bytes() for file in out.rglob("*.jsonl.gz")} == jsonl

    # A source starts publishing a code: the reviewed approximation is retired from the artifact.
    reviewed["color_hex"] = "#EA761F"
    assert collect(Snapshots.of(ofdb, tags), "2026-12-14", path) is not None
    with read_committed(path) as saved:
        assert not rows(saved.db, "select * from color_swatches")
        assert rows(saved.db, "select hex from colors where id = 'reviewed'") == [{"hex": "#EA761F"}]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (swatch_entry(RED, "#ff8c00"), "uppercase #RRGGBB"),
        (swatch_entry(RED, "orange"), "uppercase #RRGGBB"),
        (swatch_entry(RED) * 2, "duplicate display swatch"),
        (swatch_entry(RED_ALIAS), "not a canonical color ID"),
        (swatch_entry("bambu-pla-basic"), "not a canonical color ID"),
        (swatch_entry("unnamed"), "not a named color"),
        (swatch_entry(RED) + "source = true\n", "unknown fields"),
        (swatch_entry(RED) + 'url = "unusable"\n', "expected an HTTP"),
    ],
)
def test_invalid_reviewed_swatches_rollback_collection(tmp_path: Path, entry: str, message: str) -> None:
    path = str(tmp_path / "catalog.db")
    ofdb = fixture("ofdb")
    ofdb["variants"].append({"id": "unnamed", "filament_id": "bambu-pla-basic"})
    sources = Snapshots.of(ofdb, fixture("openprinttag"))
    collect(sources, "2026-12-12", path)
    before = Path(path).read_bytes()
    (tmp_path / "color-swatches.toml").write_text(entry)
    with pytest.raises(ValueError, match=message):
        collect(sources, "2026-12-13", path)
    assert Path(path).read_bytes() == before


def test_publish_refuses_a_committed_swatch_alongside_sourced_hex(tmp_path: Path) -> None:
    path = str(tmp_path / "catalog.db")
    collect(snapshots(), "2026-12-12", path)
    with closing(connect(path)) as db:
        db.execute("insert into color_swatches values (?, '#FF8C00')", (RED,))
        commit(db, "Conflicting swatch")
    with pytest.raises(ValueError, match="cannot accompany sourced HEX"):
        publish(str(tmp_path / "release"), "1", path)


def test_starter_swatch_names_a_real_eryone_variant() -> None:
    with read_committed(str(REPO / "catalog.db")) as saved:
        found = rows(saved.db, "select name, hex, hexes from colors where id = ?", ORANGE)
        assert [row["name"] for row in found] == ["Orange"]
        names = swatch_rows(saved.db, REPO / "color-swatches.toml")
        if found[0]["hex"] or found[0]["hexes"] not in (None, "[]"):
            assert (ORANGE, "#FF8C00") not in names
        else:
            assert (ORANGE, "#FF8C00") in names
