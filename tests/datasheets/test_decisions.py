"""Whether a sheet is a filament's, as a person decided it (catalog.datasheets.decisions)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from catalog.datasheets import sheet
from catalog.datasheets.decisions import Decision, decided
from catalog.datasheets.pdf import fingerprint
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import Columns, DatasheetRecord, Reading, reading
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target, brand_targets, slug
from tests.helpers import pdf

SHEET = pdf("BT /F1 9 Tf 20 20 Td (Maker PETG technical data) Tj ET")
KEPT = sorted((Path(__file__).parents[2] / "decisions").glob("*.json"))


def decision(covers: bool, sha256: str, column: str | None = None) -> Decision:
    made: Decision = {
        "filament": "f",
        "name": "Translucent PETG",
        "url": "https://example.test/petg.pdf",
        "sha256": sha256,
        "covers": covers,
        "why": "The maker says so.",
        "evidence": [{"url": "https://example.test/petg", "quote": "PETG, translucent"}],
    }
    if column is not None:
        made["column"] = column
    return made


def target(*decisions: Decision, name: str = "Translucent PETG") -> Target:
    return Target("f", "Maker", name, "PETG", "https://example.test/petg.pdf", decisions=decisions)


class TestReadingADecidedSheet:
    @staticmethod
    def read(which: Target, title: str = "PETG") -> DatasheetRecord | str:
        return read_fetched(which, lambda _text, _items: reading(title, None), None, "2026-12-23", SHEET)

    def test_one_decided_to_be_the_filaments_is_read_though_its_title_is_not(self) -> None:
        assert self.read(target()) == 'the sheet is for "PETG"; held back'
        read = self.read(target(decision(True, fingerprint(SHEET))))
        assert not isinstance(read, str)
        assert (read["filament"], read["sheet"]["title"]) == ("f", "PETG")

    def test_one_decided_not_to_be_is_held_back_though_its_title_is_the_filaments(self) -> None:
        assert not isinstance(self.read(target(), "Translucent PETG"), str)
        held = self.read(target(decision(False, fingerprint(SHEET))), "Translucent PETG")
        assert held == 'reviewed: not a sheet for "Translucent PETG"; held back'

    def test_a_decision_on_a_sheet_since_changed_says_nothing(self) -> None:
        assert self.read(target(decision(True, "0" * 64))) == 'the sheet is for "PETG"; held back'
        assert not isinstance(self.read(target(decision(False, "0" * 64)), "Translucent PETG"), str)


class TestADecidedColumn:
    MATTE, SATIN = reading("Line Matte", None), reading("Line Satin", None)
    LINE = Columns("Line", None, "PLA", {"matte": MATTE, "satin": SATIN})

    def column(self, made: Decision, name: str = "Line Gradient PLA") -> Reading | str:
        which = Target("f", "Maker", name, "PLA", "https://example.test/line.pdf")
        return sheet._for_target(which, self.LINE, False, made)

    def test_is_the_filaments(self) -> None:
        assert self.column(decision(True, "a", "satin")) is self.SATIN
        # It wins over the one its name gives.
        assert self.column(decision(True, "a", "satin"), "Line Matte PLA") is self.SATIN

    def test_the_name_still_picks_when_the_decision_names_none(self) -> None:
        assert self.column(decision(True, "a"), "Line Matte PLA") is self.MATTE

    @pytest.mark.parametrize("made", [decision(True, "a"), decision(True, "a", "silk")], ids=["none", "not there"])
    def test_a_sheet_with_no_column_to_take_is_held_back(self, made: Decision) -> None:
        assert self.column(made) == 'the sheet has no column for "Line Gradient PLA"; held back'


def test_a_decision_is_found_by_the_sheets_fingerprint() -> None:
    old, new = decision(False, "a"), decision(True, "b")
    assert decided([old, new], "b") is new
    assert decided([old, new], "c") is None


def test_a_brands_targets_carry_the_decisions_on_their_own_filament(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    snapshot: Any = {
        "brands": [{"id": "b", "name": "Two Words"}],
        "filaments": [
            {"id": each, "brand_id": "b", "name": each, "data_sheet_url": f"https://example.test/{each}.pdf"}
            for each in ("f", "g")
        ],
    }
    assert [each.decisions for each in brand_targets(snapshot, "Two Words")] == [(), ()]
    made = decision(True, "a")
    Path("decisions").mkdir()
    Path("decisions/two-words.json").write_text(json.dumps([made]), encoding="utf-8")
    assert [each.decisions for each in brand_targets(snapshot, "Two Words")] == [(made,), ()]


@pytest.mark.parametrize("path", KEPT, ids=lambda path: path.stem)
def test_each_decision_kept_says_which_sheet_and_shows_its_evidence(path: Path) -> None:
    assert path.stem in {slug(brand) for brand in READERS}
    kept: list[Decision] = json.loads(path.read_text(encoding="utf-8"))
    known = Decision.__required_keys__ | Decision.__optional_keys__
    for each in kept:
        assert Decision.__required_keys__ <= set(each) <= known, each
        assert re.fullmatch(r"[0-9a-f]{64}", each["sha256"]), each["name"]
        assert isinstance(each["covers"], bool)
        assert each["name"]
        assert each["why"]
        assert each["evidence"]
        for shown in each["evidence"]:
            assert shown["url"].startswith("https://"), each["name"]
            assert shown["quote"].strip(), each["name"]
        # A column is one the filament has: a sheet that is not its own has none.
        assert each["covers"] or "column" not in each
    assert len({(each["filament"], each["sha256"]) for each in kept}) == len(kept)
