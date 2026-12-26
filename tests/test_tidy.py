"""Dropping our own entries the Open Filament Database has too (catalog.tidy)."""

import json
from pathlib import Path
from typing import Any

import pytest

from catalog import tidy as module
from catalog.feeds import ofdb as feed
from catalog.tidy import Changed, main, tidy

SHEET = "https://example.test/pla.pdf"
OTHER = "https://example.test/petg.pdf"


def raw(**basic: Any) -> dict[str, Any]:
    """Two filaments of Bambu Lab's: ``basic``, as given, and one with no sheet."""
    return {
        "brands": [{"id": "b", "name": "Bambu Lab"}],
        "filaments": [
            {"id": "basic", "name": "PLA Basic", "brand_id": "b", "material": "PLA", **basic},
            {"id": "petg", "name": "PETG HF", "brand_id": "b", "material": "PETG"},
        ],
    }


def found(filament: str, url: str, **more: str) -> dict[str, str]:
    return {"filament": filament, "url": url, "found_on": "https://example.test/", **more}


def keep(name: str, entries: list[dict[str, str]]) -> Path:
    path = Path(name)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # targets/ and discontinued.json are read from the working folder.
    monkeypatch.chdir(tmp_path)


def test_drops_a_sheet_the_database_links_too_and_keeps_the_others() -> None:
    path = keep("targets/bambu-lab.json", [found("basic", SHEET), found("petg", OTHER)])
    assert tidy(feed.decode(raw(data_sheet_url=SHEET))) == {"targets/bambu-lab.json": (1, 1)}
    assert json.loads(path.read_text(encoding="utf-8")) == [found("petg", OTHER)]


def test_deletes_a_file_left_with_no_entry() -> None:
    path = keep("targets/bambu-lab.json", [found("basic", SHEET)])
    assert tidy(feed.decode(raw(data_sheet_url=SHEET))) == {"targets/bambu-lab.json": (1, 0)}
    assert not path.exists()


@pytest.mark.parametrize(
    ("entry", "linked"),
    [(found("basic", SHEET), OTHER), (found("basic", SHEET, named="PLA Basic"), SHEET), (found("gone", SHEET), SHEET)],
    ids=["another sheet", "a name only we give", "a filament not listed"],
)
def test_leaves_an_entry_the_database_does_not_replace(entry: dict[str, str], linked: str) -> None:
    path = keep("targets/bambu-lab.json", [entry])
    was = path.read_bytes()
    assert tidy(feed.decode(raw(data_sheet_url=linked))) == {}
    assert path.read_bytes() == was


def test_puts_everything_back_when_a_sheet_would_change(monkeypatch: pytest.MonkeyPatch) -> None:
    path = keep("targets/bambu-lab.json", [found("basic", SHEET)])
    was = path.read_bytes()
    # As if an entry that was no duplicate had been taken for one.
    monkeypatch.setattr(module, "settled", lambda _, entries: entries)
    with pytest.raises(Changed):
        tidy(feed.decode(raw(data_sheet_url=OTHER)))
    assert path.read_bytes() == was


def test_drops_a_filament_the_database_marks_discontinued_and_keeps_the_file() -> None:
    path = keep("discontinued.json", [{"filament": "basic"}, {"filament": "petg"}, {"filament": "gone"}])
    assert tidy(feed.decode(raw(discontinued=True))) == {"discontinued.json": (1, 2)}
    assert tidy(feed.decode(raw(discontinued=True))) == {}
    assert json.loads(path.read_text(encoding="utf-8")) == [{"filament": "petg"}, {"filament": "gone"}]


def test_prints_a_table_of_what_went_and_nothing_when_nothing_did(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    keep("targets/bambu-lab.json", [found("basic", SHEET)])
    Path("all.json").write_text(json.dumps(raw(data_sheet_url=SHEET)), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["catalog-tidy", "--ofdb", "all.json"])
    main()
    assert capsys.readouterr().out == "| File | Dropped | Left |\n|---|---|---|\n| `targets/bambu-lab.json` | 1 | 0 |\n"
    main()
    assert capsys.readouterr().out == ""
