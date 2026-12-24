"""A filament with no color stays in catalog.db and ERRATA.md, and out of every published file."""

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from catalog import errata
from catalog.export import artifact
from catalog.export.colorless import hint
from catalog.storage import plain
from catalog.storage.dolt import commit, connect, open_catalog, put_record, read_committed, rows
from tests.test_catalog import collect_ofdb, record

SNAPSHOT: dict[str, Any] = {
    "brands": [{"id": "acme", "name": "Acme"}, {"id": "bare", "name": "Bare"}],
    "filaments": [
        {"id": "acme-pla", "brand_id": "acme", "name": "PLA", "material": "PLA"},
        {"id": "acme-silk", "brand_id": "acme", "name": "Silk PLA", "material": "PLA"},
        {"id": "bare-petg", "brand_id": "bare", "name": "PETG", "material": "PETG"},
    ],
    "variants": [{"id": "c1", "filament_id": "acme-pla", "name": "Red"}],
}
SILK_COLOR = {"id": "c2", "filament_id": "acme-silk", "name": "Gold"}


@pytest.fixture
def path(tmp_path: Path) -> str:
    """A catalog whose colorless Silk PLA has a sheet's record, with a result and a held-back value."""
    path = str(tmp_path / "catalog.db")
    read = record("acme-silk", "Silk PLA", 1.24)
    read["measurements"] = [
        {
            "property": "tensile_strength",
            "direction": "XY",
            "value": 40.0,
            "plus_minus": None,
            "unit": "MPa",
            "standard": "ISO 527",
            "conditioning": None,
            "source_quote": "Tensile strength 40 MPa",
        }
    ]
    read["held_back"] = [
        {
            "property": "nozzle",
            "direction": None,
            "value": 600,
            "plus_minus": None,
            "unit": "°C",
            "source_quote": None,
            "reason": "600 is outside 60 to 550",
            "kind": "failed_check",
        }
    ]
    db = open_catalog(path)
    put_record(db, read)
    commit(db, "read")
    db.close()
    collect_ofdb(SNAPSHOT, "2026-12-24", path)
    return path


def published(path: str, out: Path) -> dict[str, list[list[Any]]]:
    """What a release holds of each table that names a filament or a brand, and its brand files' ids."""
    with read_committed(path) as committed:
        files = artifact.write(committed.db, str(out), "1")
    copy = out / "copy.sqlite"
    copy.write_bytes(gzip.decompress((out / "catalog.sqlite.gz").read_bytes()))
    found = {
        table: plain.read(str(copy), f"select distinct {column} from {table} order by 1")
        for table, column in [
            ("brands", "id"),
            ("filaments", "id"),
            ("measurements", "filament_id"),
            ("errata", "filament_id"),
            ("sheet_reads", "filament_id"),
        ]
    }
    found["files"] = [
        [name, *(json.loads(line)["name"] for line in gzip.decompress((out / name).read_bytes()).splitlines())]
        for name in sorted(files)
        if name.startswith("brands/")
    ]
    return found


def test_a_filament_with_no_color_is_in_no_published_file_and_stays_in_the_catalog(path: str, tmp_path: Path) -> None:
    assert published(path, tmp_path / "out") == {
        "brands": [["acme"]],
        "filaments": [["acme-pla"]],
        "measurements": [],
        "errata": [],
        "sheet_reads": [],
        "files": [["brands/acme.jsonl.gz", "PLA"]],
    }
    with read_committed(path) as committed:
        assert rows(committed.db, "select count(*) n from filaments") == [{"n": 3}]
        assert rows(committed.db, "select count(*) n from measurements") == [{"n": 1}]


def test_a_brand_no_longer_published_leaves_no_file_in_a_folder_written_before(path: str, tmp_path: Path) -> None:
    brands = tmp_path / "out" / "brands"
    brands.mkdir(parents=True)
    (brands / "bare.jsonl.gz").write_bytes(b"an earlier release's")
    (brands / "notes.txt").write_text("a person's own", encoding="utf-8")
    published(path, tmp_path / "out")
    assert sorted(file.name for file in brands.iterdir()) == ["acme.jsonl.gz", "notes.txt"]


def test_it_is_published_whole_once_a_source_lists_a_color(path: str, tmp_path: Path) -> None:
    collect_ofdb({**SNAPSHOT, "variants": [*SNAPSHOT["variants"], SILK_COLOR]}, "2026-12-25", path)
    assert published(path, tmp_path / "out") == {
        "brands": [["acme"]],
        "filaments": [["acme-pla"], ["acme-silk"]],
        "measurements": [["acme-silk"]],
        "errata": [["acme-silk"]],
        "sheet_reads": [["acme-silk"]],
        "files": [["brands/acme.jsonl.gz", "PLA", "Silk PLA"]],
    }
    assert "Silk PLA" not in errata.made(path).split("## Filaments with no colors", 1)[1]


def test_erratamd_lists_it_by_brand_with_what_to_look_at(path: str) -> None:
    text = errata.made(path)
    assert " 2 filaments with no colors.\n" in text
    assert text.endswith(
        "## Filaments with no colors\n\n"
        "### Acme\n\n| Filament | Material | Listed by | Look at |\n|---|---|---|---|\n"
        "| Silk PLA | PLA | `ofdb` | its brand has 1 other PLA filament with colors: it may repeat one |\n\n"
        "### Bare\n\n| Filament | Material | Listed by | Look at |\n|---|---|---|---|\n"
        "| PETG | PETG | `ofdb` | its colors are missing |\n"
    )
    assert "| [Bare](#bare) | 0 | 0 | 0 | 0 | 0 | 0 | 1 |" in text


def test_a_catalog_from_before_the_merge_lists_its_own_as_the_open_filament_databases(tmp_path: Path) -> None:
    path = str(tmp_path / "old.db")
    db = connect(path)
    for statement in (
        "create table brands (id text primary key, name text not null)",
        "create table filaments (id text primary key, brand_id text not null, name text not null, material text)",
        "create table colors (id text primary key, filament_id text not null, name text)",
        "insert into brands values ('acme', 'Acme')",
        "insert into filaments values ('acme-pla', 'acme', 'PLA', 'PLA'), ('acme-abs', 'acme', 'ABS', 'ABS')",
        "insert into colors values ('c1', 'acme-pla', 'Red')",
        "select dolt_commit('-Am', 'old')",
    ):
        db.execute(statement)
    db.close()
    text = errata.made(path)
    assert " 1 filaments with no colors.\n" in text
    assert text.endswith("| ABS | ABS | `ofdb` | its colors are missing |\n")


@pytest.mark.parametrize(
    ("name", "others", "said"),
    [
        ("Jayo ABS Red", 3, "its name has a color in it: it may be a color of another filament"),
        ("Matte Grey", 0, "its name has a color in it: it may be a color of another filament"),
        ("Tempered PLA", 2, "its brand has 2 other PLA filaments with colors: it may repeat one"),
        ("Tempered PLA", 0, "its colors are missing"),
    ],
)
def test_the_hint_tells_an_entry_to_rename_or_merge_from_one_missing_its_colors(
    name: str, others: int, said: str
) -> None:
    assert hint({"filament": name, "material": "PLA", "others": others}) == said
