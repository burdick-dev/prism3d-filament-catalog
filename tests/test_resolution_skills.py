"""The scripts of the skills that carry out what was decided: what contribute-upstream sends the Open
Filament Database, and what record-decision checks of a decision."""

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SKILLS = Path(__file__).parents[1] / ".agents/skills"
ROWS = """Technical Data Sheet
PROPERTY XY Z UNIT
Density 1.24 g/cm³ ISO 1183
Tensile strength 33 ± 3 22 ± 2 MPa ISO 527
Tensile modulus 2.1 GPa ISO 527
Strength at yield 41 MPa ISO 527
Izod impact, notched 4 3,5 kJ/m² ISO180
Vicat softening
ISO 306 57 °C
"""


def script(path: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(Path(path).stem, SKILLS / path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # A dataclass looks its module up.
    spec.loader.exec_module(module)
    return module


entries = script("contribute-upstream/scripts/entries.py")
changes = script("contribute-upstream/scripts/changes.py")
evidence = script("record-decision/scripts/evidence.py")


def result(name: str, value: float | None, unit: str, quote: str, **more: Any) -> dict[str, Any]:
    given = {"property": name, "direction": None, "value": value, "plus_minus": None, "unit": unit}
    return {**given, "standard": "ISO 527", "conditioning": None, "source_quote": quote, **more}


def sent(*results: dict[str, Any], specimen: str | None = None) -> tuple[list[dict[str, Any]], list[Any]]:
    """What is sent of ``results``, when the database finds each part of a quote on the sheet."""
    sheet = entries.Sheet("https://example.test/a.pdf", "2026-12-24", ROWS, str.lower)

    def check(entry: dict[str, Any]) -> list[str]:
        parts = entry["source_quote"].split(" … ")
        held = str(entry["value"]) in entry["source_quote"].replace(",", ".")
        return [] if held and all(part in " ".join(ROWS.split()) for part in parts) else ["not found"]

    record = {"measurements": list(results), "specimen": specimen and {"process": specimen}}
    given: tuple[list[dict[str, Any]], list[Any]] = entries.entries_of(record, sheet, check)
    return given


def test_a_tables_header_and_row_are_quoted_without_what_is_between() -> None:
    quote = "PROPERTY XY Z UNIT | Tensile strength 33 ± 3 22 ± 2 MPa ISO 527"
    flat = result("tensile_strength", 33, "MPa", quote, plus_minus=3, direction="XY")
    upright = result("tensile_strength", 22, "MPa", quote, plus_minus=2, direction="Z")
    found, left = sent(flat, upright, flat)
    assert [(each["direction"], each["value"], each["plus_minus"]) for each in found] == [("XY", 33, 3), ("Z", 22, 2)]
    assert found[0]["source_quote"] == quote.replace(" | ", " … ")
    assert [why for _, why, _ in left] == ["a repeat of a row already taken"]


def test_a_value_goes_in_the_unit_the_sheet_prints() -> None:
    (entry,), _ = sent(result("tensile_modulus", 2100, "MPa", "Tensile modulus 2.1 GPa ISO 527"))
    assert (entry["value"], entry["unit"]) == (2.1, "GPa")


def test_izod_is_an_impact_strength_and_each_column_says_how_its_pieces_were_made() -> None:
    row = "Izod impact, notched | {} | kJ/m² | ISO 180"
    name = "izod_impact_strength_notched"
    printed = result(name, 4, "kJ/m2", row.format("4"), standard="ISO 180")
    moulded = result(name, 3.5, "kJ/m2", row.format("3,5"), standard="ISO 180", made="moulded", direction="XY")
    found, _ = sent(printed, moulded, specimen="printed")
    assert [each["property"] for each in found] == ["impact_strength_notched"] * 2
    assert [each["specimen"]["process"] for each in found] == ["printed", "moulded"]
    # As the sheet writes it, and no direction for a moulded piece.
    assert {each["standard"] for each in found} == {"ISO180"}
    assert found[1]["direction"] == "unknown"


def test_strength_at_yield_has_the_databases_own_name() -> None:
    (entry,), _ = sent(result("tensile_strength_yield", 41, "MPa", "Strength at yield 41 MPa ISO 527"))
    assert (entry["property"], entry["value"]) == ("yield_strength", 41)


def test_a_row_over_two_lines_is_quoted_whole_and_no_further() -> None:
    row = result("vicat_softening", 57, "°C", "Vicat softening | 57 | °C | ISO 306", standard="HDT A, ISO 306")
    (entry,), _ = sent(row)
    assert (entry["source_quote"], entry["standard"]) == ("Vicat softening ISO 306 57 °C", "ISO 306")


def test_what_the_database_does_not_take_says_why() -> None:
    _, left = sent(
        result("glass_transition", 60, "°C", "Tg 60"),
        result("tensile_strength", None, "MPa", "Tensile strength > 30"),
        result("tensile_strength", 30, "MPa", "~30", approximate=True),
        result("tensile_strength", 300, "kg/cm2", "300"),
        result("tensile_strength", 99, "MPa", "Strength 99"),
    )
    assert [why for _, why, _ in left] == [
        "the database has no property for it",
        "a range, a bound or an approximate value",
        "a range, a bound or an approximate value",
        "the database does not take it in kg/cm2",
        entries.NO_QUOTE,
    ]


def test_settings_have_the_databases_names_and_no_empty_ones() -> None:
    record = {"nozzle": {"min": 200, "max": 230}, "fan": {"min": None, "max": 15}, "bed": None, "density": 1.24}
    assert entries.settings_of({**record, "drying": {"temperature": 60, "hours": None}}) == {
        "density": 1.24,
        "min_print_temperature": 200,
        "max_print_temperature": 230,
        "max_fan_speed": 15,
        "dry_temperature": 60,
    }


def test_what_a_merged_file_changed() -> None:
    before = {"name": "PLA", "data_sheet_url": "a", "safety_sheet_url": "s"}
    after = {"name": "PLA", "data_sheet_url": "b", "density": 1.24, "mechanical": [{}, {}]}
    found = changes.changed(before, after) + changes.changed({}, {"density": 1})
    assert changes.said(Counter(found), 2) == (
        "2 | fields: `data_sheet_url` (changed), `density` ×2, `safety_sheet_url` (removed); 2 mechanical entries"
    )


@pytest.mark.parametrize(
    "page",
    [
        b'<html><p>The <b>same</b>\n material &amp; color</p><a href="/PETG_V3.pdf">TDS</a></html>',
        json.dumps({"product": {"body_html": '<p>The same\nmaterial & color</p><a href="PETG_V3.pdf">'}}).encode(),
    ],
)
def test_a_quote_is_looked_for_in_a_pages_words_and_its_links(page: bytes) -> None:
    def entry(*quotes: str) -> dict[str, Any]:
        return {"evidence": [{"url": "https://example.test", "quote": quote} for quote in quotes]}

    assert list(evidence.problems(entry("The same material & color", "PETG_V3.pdf"), lambda _: page)) == []
    (said,) = evidence.problems(entry("Another material"), lambda _: page)
    assert said == 'not found: "Another material" <https://example.test>'


def test_a_sheet_changed_since_and_a_decision_without_evidence_are_said() -> None:
    entry = {"url": "https://example.test/a.pdf", "sha256": "0" * 64, "evidence": []}
    changed, none = evidence.problems(entry, lambda _: b"<html></html>")
    assert changed.startswith("its sheet has changed")
    assert none == "it has no evidence"
