"""The filaments we found discontinued ourselves (catalog.merge.discontinued)."""

import datetime
import json
from pathlib import Path

import pytest

from catalog.collect import Snapshots, collect
from catalog.feeds import ofdb as ofdb_feed
from catalog.merge.build import Merged, build
from catalog.merge.discontinued import Discontinued, discontinued_in
from catalog.storage.dolt import open_catalog, rows
from tests.helpers import FIXTURES

KEPT = Path(__file__).parents[2] / "discontinued.json"
OFDB = json.loads((FIXTURES / "catalog" / "ofdb.json").read_text(encoding="utf-8"))


def entry(filament: str, name: str) -> Discontinued:
    return {
        "filament": filament,
        "brand": "Bambu Lab",
        "name": name,
        "why": "Its maker lists it no more.",
        "evidence": [{"url": "https://example.test/products", "quote": "All products"}],
        "seen": "2026-12-23",
    }


def built(*entries: Discontinued) -> tuple[Merged, dict[str, bool]]:
    catalog = build(ofdb_feed.decode(OFDB), None, [], discontinued=list(entries))
    return catalog, {each.id: each.discontinued for each in catalog.filaments}


def test_marks_its_filament_and_no_other() -> None:
    before, plain = built()
    after, marked = built(entry("bambu-pla-basic", "PLA Basic"))
    assert (before.notes, after.notes) == ([], [])
    assert not plain["bambu-pla-basic"]
    assert marked == {**plain, "bambu-pla-basic": True}


def test_says_which_entries_can_go() -> None:
    catalog, marked = built(entry("bambu-pla-silk", "PLA Silk"), entry("gone", "PLA Gone"))
    assert marked["bambu-pla-silk"]
    assert catalog.notes == [
        "discontinued.json: Bambu Lab PLA Silk is marked by the Open Filament Database too; drop our entry",
        "discontinued.json: Bambu Lab PLA Gone is no filament a source lists; drop our entry",
    ]


def test_a_collect_run_marks_them_and_unmarks_one_whose_entry_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    def marked(day: str) -> int:
        collect(Snapshots.of(OFDB), day, "catalog.db")
        db = open_catalog("catalog.db")
        found = rows(db, "select discontinued from filaments where id = 'bambu-pla-basic'")
        db.close()
        return int(found[0]["discontinued"])

    assert discontinued_in() == []
    assert marked("2026-12-23") == 0
    Path("discontinued.json").write_text(
        json.dumps([entry("bambu-pla-basic", "PLA Basic"), entry("gone", "PLA Gone")]), encoding="utf-8"
    )
    assert marked("2026-12-24") == 1
    assert "::warning::discontinued.json: Bambu Lab PLA Gone is no filament a source lists" in capsys.readouterr().out
    Path("discontinued.json").unlink()
    assert marked("2026-12-25") == 0


def test_each_entry_kept_shows_its_evidence() -> None:
    kept = discontinued_in(KEPT)
    for each in kept:
        assert set(each) == Discontinued.__required_keys__, each
        assert each["brand"]
        assert each["name"]
        assert each["why"]
        assert datetime.date.fromisoformat(each["seen"])
        assert each["evidence"]
        for shown in each["evidence"]:
            assert shown["url"].startswith("https://"), each["name"]
            assert shown["quote"].strip(), each["name"]
    assert len({each["filament"] for each in kept}) == len(kept)
