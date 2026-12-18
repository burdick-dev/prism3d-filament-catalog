import gzip
import json
from pathlib import Path

import pytest

from catalog.export import artifact, jsonld
from catalog.jsontext import dumps
from catalog.storage.dolt import commit, open_catalog, put_record, read_committed
from tests.test_catalog import VARIANTS, collect_ofdb, ofdb, record


@pytest.fixture
def path(tmp_path: Path) -> str:
    collect = str(tmp_path / "catalog.db")
    collect_ofdb(ofdb(VARIANTS[:3]), "2026-12-11", collect)
    db = open_catalog(collect)
    put_record(db, record("acme-pla", "PLA", 1.24))
    commit(db, "read")
    db.close()
    return collect


def written(path: str, out: Path, version: str = "2026.12.11") -> dict[str, str]:
    with read_committed(path) as committed:
        return artifact.write(committed.db, str(out), version)


def lines_of(out: Path, name: str) -> list[dict[str, object]]:
    text = gzip.decompress((out / name).read_bytes()).decode("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_every_file_is_written_and_the_manifest_lists_each_one_by_its_hash(path: str, tmp_path: Path) -> None:
    out = tmp_path / "out"
    files = written(path, out)
    assert sorted(files) == ["brands/acme.jsonl.gz", "catalog.sqlite.gz", "context.jsonld", "index.jsonl.gz"]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"] == files
    assert (manifest["version"], manifest["license"]) == ("2026.12.11", "MIT")
    assert not (out / "catalog.sqlite").exists()


def test_the_index_has_a_line_per_color_and_the_brand_file_one_per_filament(path: str, tmp_path: Path) -> None:
    out = tmp_path / "out"
    written(path, out)
    assert len(lines_of(out, "index.jsonl.gz")) == 3
    filaments = lines_of(out, "brands/acme.jsonl.gz")
    assert len(filaments) == 1
    assert len(filaments[0]["hasVariant"]) == 3  # type: ignore[arg-type]
    assert len(filaments[0]["dataSheets"]) == 1  # type: ignore[arg-type]


def test_the_same_commit_and_version_give_the_same_bytes(path: str, tmp_path: Path) -> None:
    assert written(path, tmp_path / "a") == written(path, tmp_path / "b")


def test_jsonld_writes_whole_floats_as_integers_but_keeps_text_unchanged() -> None:
    line = {"name": "1000.0 °C", "sizes": [{"weight": 1000.0, "diameter": 1.75}, "1.0", -0.0, True]}
    assert dumps(jsonld.whole(line)) == '{"name":"1000.0 °C","sizes":[{"weight":1000,"diameter":1.75},"1.0",0,true]}'


def test_the_version_changes_the_lines_but_not_the_sqlite_copy(path: str, tmp_path: Path) -> None:
    first, second = written(path, tmp_path / "a", "2026.12.11"), written(path, tmp_path / "b", "2026.12.12")
    assert first["index.jsonl.gz"] != second["index.jsonl.gz"]
    assert first["catalog.sqlite.gz"] == second["catalog.sqlite.gz"]


def test_a_result_gives_its_value_or_its_ends_and_how_its_pieces_were_made() -> None:
    row = {
        "property": "tensile_strength",
        "direction": "XY",
        "value": None,
        "low": 40.0,
        "high": None,
        "approximate": 0,
        "made": "moulded",
        "plus_minus": None,
        "unit": "MPa",
        "standard": "ISO 527",
        "source": "maker",
    }
    assert jsonld.measurement(row) == {
        "property": "tensile_strength",
        "direction": "XY",
        "minValue": 40.0,
        "made": "moulded",
        "unitCode": jsonld.UNITS["MPa"],
        "unitText": "MPa",
        "standard": "ISO 527",
        "source": "maker",
    }
    exact = jsonld.measurement({**row, "value": 41.5, "low": None, "approximate": 1, "made": None})
    assert (exact["value"], exact["approximate"], "made" in exact, "minValue" in exact) == (41.5, True, False, False)
