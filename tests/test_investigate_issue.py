"""The investigate-issue skill's script: what it says of an issue, and of a sheet, from the catalog."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from catalog import triage
from catalog.datasheets import refresh
from catalog.datasheets.readers import READERS
from catalog.storage.dolt import read_committed
from catalog.triage_issues import AUTHOR, Issue, issue_of, text_of
from tests.test_sheets import PLA_BASIC, pla_basic, with_record
from tests.test_triage import held

SKILL = Path(__file__).parents[1] / ".agents/skills/investigate-issue"


@pytest.fixture(scope="module")
def facts() -> ModuleType:
    spec = importlib.util.spec_from_file_location("facts", SKILL / "scripts/facts.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(refresh, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(refresh, "READERS", {"Bambu Lab": READERS["Bambu Lab"]})
    path = str(tmp_path / "catalog.db")
    record = pla_basic("a" * 64, 1.24)
    record["held_back"] = [held("Tensile strength 9000 MPa", "9000 MPa is outside 1 to 400", "failed_check")]
    with_record(path, record)
    return path


def issue(finding: triage.Finding, body: str) -> Issue:
    given = {"number": 7, "title": finding.title, "body": body, "user": {"login": AUTHOR}}
    found = issue_of({**given, "state": "open", "state_reason": None, "closed_at": None})
    assert found is not None
    return found


def test_an_issues_facts_are_the_catalogs_now(facts: ModuleType, path: str) -> None:
    with read_committed(path) as committed:
        finding = triage.triage(committed.db)[0][0]
        items = list(finding.items.values())
        said = "\n".join(facts.issue_facts(committed.db, issue(finding, text_of(finding, items))))
        assert f"ITEM {items[0].id}: 9000 MPa is outside 1 to 400 <{PLA_BASIC[1]}>" in said
        assert "the sheet's row: Tensile strength 9000 MPa" in said
        assert "density 1.24 (maker)" in said
        assert "THE MAKER'S FILAMENTS (" in said
        assert "NO LONGER" not in said

        # An item read or decided since the issue was written, and one the issue does not list yet.
        gone = f"- [ ] x <!-- item 0123456789 -->\n\n<!-- catalog-triage {finding.key} 0123456789 -->"
        said = "\n".join(facts.issue_facts(committed.db, issue(finding, gone)))
        assert "(NOT ON THE ISSUE YET)" in said
        assert "NO LONGER IN THE ERRATA: 1 of the 1 the issue lists\n  item 0123456789, by its row" in said


def test_a_link_settled_since_is_named_with_its_filament(facts: ModuleType, path: str) -> None:
    filament, url = PLA_BASIC
    finding = triage.Finding("b", "Bambu Lab", triage.WRONG_SHEET)
    item = triage.Item(url, "the sheet is for another", None, ["PLA Basic"], [filament])
    with read_committed(path) as committed:
        finding.brand_id = triage.triage(committed.db)[0][0].brand_id
        said = "\n".join(facts.issue_facts(committed.db, issue(finding, text_of(finding, [item]))))
    assert "1 of the 1 the issue lists\n  PLA Basic (PLA, bambu-pla-basic)" in said


def test_a_page_gives_its_words_and_the_sheets_it_links(facts: ModuleType) -> None:
    again = "A sentence long enough to be one, which this store says for each color."
    page = f"""<!DOCTYPE html><html><title>Glow PETG</title><nav>Menu</nav><li>Canada</li><h1>Glow PETG</h1>
        <input
          type="radio">Glows <a class="x" href="/a.pdf">TDS</a>
        <table><tr><td>Strength</td><td>48</td></tr><tr><td>Strain</td><td>8</td></tr>
        <tr>ISO 527</tr><tr>ISO 527</tr></table><p>{again}</p><p>{again}</p>"""
    said = list(facts.page_facts("https://example.test/glow", page.encode()))
    assert "a web page titled: Glow PETG" in said
    assert "links a sheet: TDS <https://example.test/a.pdf>" in said
    # The menus go and a sentence is said once, but a table keeps each of its values.
    assert said[-7:] == ["Glow PETG", "Glows [/a.pdf] TDS", "Strength 48", "Strain 8", "ISO 527", "ISO 527", again]


def test_a_records_settings_results_and_held_back_values_are_shown(facts: ModuleType) -> None:
    record = pla_basic("a" * 64, 1.24)
    assert list(facts.reading(record)) == ["  density: 1.24"]
    record["held_back"] = [held("Tensile strength 9000 MPa", "9000 MPa is outside 1 to 400", "failed_check")]
    assert "HELD BACK" in list(facts.reading(record))[-1]
