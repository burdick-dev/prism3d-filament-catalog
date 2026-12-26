"""What the weekly upstream workflow sends with nobody reading the sheet, and what it leaves for a person."""

import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.test_resolution_skills import script

SCRIPTS = "contribute-upstream/scripts"
clear = script(f"{SCRIPTS}/clear.py")


def entry(quote: str, value: float, unit: str = "MPa", **more: Any) -> dict[str, Any]:
    given = {"property": "tensile_strength", "direction": "XY", "value": value, "unit": unit, "standard": "ISO 527"}
    return {**given, "source_quote": quote, **more}


@pytest.mark.parametrize(
    "sent",
    [
        entry("Tensile Strength (X-Y) ISO 527, GB/T 1040 38 ± 2.5 MPa", 38, plus_minus=2.5),
        entry("Tensile strength … 48 MPa ASTM D638 at break, 50 mm/min", 48),
        entry("Bending Strength (X-Y) ISO 178, GB/T 9341 3.20 ± 0.07 MPa", 3.2, plus_minus=0.07),
        entry("Deflection Temperature at 0.45 MPa (66psi) ISO 75 °C 76", 76, "°C", property="heat_deflection_045"),
        entry("Izod Impact Stregth ISO 180/A kJ/M2 8", 8, "kJ/m2", property="impact_strength_notched"),
        entry("Zugfestigkeit DIN EN ISO 527 MPa 12,5", 12.5),
        entry("Vicat Softening Temperature (VST) ISO 306, 10N ℃ 95", 95, "°C", property="vicat_softening"),
    ],
    ids=lambda each: str(each["source_quote"]),
)
def test_a_row_with_no_number_but_its_own_is_clear(sent: dict[str, Any]) -> None:
    assert clear.unclear_entry(sent, "") is None


@pytest.mark.parametrize(
    ("held", "text", "why"),
    [
        (entry("Heat Distortion ISO 75 °C 100*", 100, "°C"), "* after 2 h", "its row has a footnote"),
        (entry("Tensile Strength ASTM D638 MPa 40", 40), "Annealed at 110°C", "the sheet speaks of annealing"),
        (entry("Tensile Strength, psi (MPa) 5,802 (40) 4,641 (32)", 40), "", "its row has another number"),
        (entry("Elongation at break 14 74 % ISO 527", 14, "%"), "", "its row has another number"),
        (entry("Charpy 8.5 kJ/m2", 8.5, "kJ/m2", property="impact_strength", standard=None), "", "Izod or Charpy"),
        (entry("Izod 16 J/m ASTM D256 23 °C", 16, "J/m", standard="ASTM D256 23 °C"), "", "a test condition"),
        (entry("Tensile strength X-Z 40 MPa", 40), "", "on edge (XZ) or upright (Z)"),
        (entry("Tensile strength 40 MPa", 40, direction="unknown"), "Print direction: flat", "how its pieces lay"),
    ],
)
def test_what_a_person_caught_before_is_held(held: dict[str, Any], text: str, why: str) -> None:
    assert why in str(clear.unclear_entry(held, text))


def test_a_direction_the_sheet_gives_all_its_printed_pieces_is_kept() -> None:
    flat = "Infill: 100%\nSpecimen Orientation:  XY Flat"
    printed = entry("Tensile strength 40 MPa", 40, direction="unknown", specimen={"process": "printed"})
    assert clear.laid(printed, flat)["direction"] == "XY"
    assert clear.unclear_entry(clear.laid(printed, flat), flat) is None
    moulded = {**printed, "specimen": {"process": "moulded"}}
    assert clear.laid(moulded, flat) == moulded
    assert clear.laid(printed, "Specimen Orientation: upright") == printed


def test_a_setting_is_clear_when_its_label_and_numbers_stand_together() -> None:
    text = (
        "Density 1.24 g/cm3\nNozzle temperature 190~220℃\nBed temperature\n50 - 60 °C\nPrint speed 40-80mm/s\n"
        "Cooling fan 100%\nDrying setting 55˚C for 6h"
    )
    settings = {
        "density": 1.24,
        "min_print_temperature": 190,
        "max_print_temperature": 220,
        "min_bed_temperature": 50,
        "max_bed_temperature": 60,
        "min_print_speed": 40,
        "max_print_speed": 80,
        "min_fan_speed": 100,
        "max_fan_speed": 100,
        "dry_temperature": 55,
        "dry_time": 6,
        "min_nozzle_diameter": 0.4,
    }
    words, unclear = clear.settings_words(settings, text)
    assert words["min_print_temperature"] == words["max_print_temperature"] == "Nozzle temperature 190~220℃"
    assert words["min_bed_temperature"] == "Bed temperature 50 - 60 °C"
    assert words["dry_time"] == "Drying setting 55˚C for 6h"
    assert set(unclear) == {"min_fan_speed", "max_fan_speed", "min_nozzle_diameter"}


@pytest.mark.parametrize(
    "text",
    [
        "Nozzle temp. Bed temp. 190-220 50-60",
        "Nozzle 0.4 mm, 190-220",
        "Recommended 190-220",
        "Nozzle temperature 190-230",
        "Nozzle temperature" + " of the printer" * 10 + " 190-220",
    ],
    ids=["another label between", "another number between", "no label", "another range", "far apart"],
)
def test_a_setting_whose_words_could_be_anothers_is_held(text: str) -> None:
    words, unclear = clear.settings_words({"min_print_temperature": 190, "max_print_temperature": 220}, text)
    assert words == {}
    assert set(unclear) == {"min_print_temperature", "max_print_temperature"}


def test_a_setting_above_the_databases_most_for_it_is_held() -> None:
    has = {"max_dry_temperature": 45, "max_dry_time": 8}
    assert list(clear.above_most({"dry_temperature": 50, "dry_time": 8, "density": 1.24}, has)) == ["dry_temperature"]


HOW = "*All the specimens were annealed and\ndried at 55 ° C for 8 {} before testing. Prints may be annealed."


@pytest.mark.parametrize(
    ("text", "how"),
    [
        (HOW.format("h"), "annealed and dried at 55 °C for 8 h"),
        (HOW.format("h") + HOW.format("hours"), "annealed and dried at 55 °C for 8 h"),
        (HOW.format("h") + HOW.format("h").replace("55", "65"), None),
        ("All the specimens were not annealed before testing.", None),
        ("It is recommended to anneal the printed part right after printing. Annealing settings: 90˚C for 2h", None),
    ],
    ids=["said", "said twice", "said two ways", "not annealed", "advice"],
)
def test_a_result_says_how_its_sheet_annealed_all_its_pieces(text: str, how: str | None) -> None:
    sent = entry("Tensile strength 40 MPa", 40, specimen={"process": "printed"})
    result = clear.conditioned(sent, text)
    assert result["specimen"].get("conditioning") == how
    assert (clear.unclear_entry(result, text) is None) == (how is not None)
    # A moulded piece is none of those the sheet printed and annealed.
    moulded = {**sent, "specimen": {"process": "moulded"}}
    assert clear.conditioned(moulded, text) == moulded


@pytest.mark.parametrize(
    "text",
    ["Build platform Tempered glass; PEI board", "Drying setting 55˚C for 6h\nAnnealing setting -\nTENSILE TESTING"],
)
def test_a_glass_bed_and_an_empty_annealing_setting_hold_nothing(text: str) -> None:
    sent = entry("Tensile strength 40 MPa", 40)
    assert clear.unclear_entry(sent, text) is None
    assert clear.unclear_entry(sent, f"{text} Notched (annealed)") is not None


@pytest.fixture
def propose(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The script, with stand-ins for what needs the database's own code."""
    prepare: Any = ModuleType("prepare")
    prepare.Database, prepare.fill, prepare.written = object, None, lambda done: f"{len(done)} files\n"
    prepare.Unread = type("Unread", (Exception,), {})
    monkeypatch.setitem(sys.modules, "prepare", prepare)
    return script(f"{SCRIPTS}/propose.py")


ACCEPTED = "- [ ] I agree to the [contribution terms](https://example.com/docs/contribution-terms/v{}.md): it is mine."


def template(propose: ModuleType, version: str = "1.0") -> str:
    boxes = "\n".join(f"- [ ] {item}" for item in propose.DONE)
    return f"{boxes}\n- [ ] Tested data loads\n{propose.CHANGED}\n{ACCEPTED.format(version)}\n{propose.NOTES}"


def done(**more: Any) -> dict[str, Any]:
    return {"name": "PLA", "sheet": "https://a.test/pla.pdf", "added": {}, "entries": [], "held": [], **more}


def test_fills_in_the_databases_template(propose: ModuleType) -> None:
    text = propose.body(template(propose), "Acme", [done(words={"density": "Density 1.24"})])
    assert "- [x] Updating existing data" in text
    assert "- [ ] Tested data loads" in text
    assert "Acme's own technical data sheets" in text
    assert '- PLA, `density`: "Density 1.24"' in text
    assert "- [x] I agree to the [contribution terms]" in text


def test_accepts_only_the_terms_the_operator_accepted(propose: ModuleType) -> None:
    assert "- [ ] I agree to the [contribution terms]" in propose.body(template(propose, "2.0"), "Acme", [done()])


def test_stops_when_the_template_changed(propose: ModuleType) -> None:
    with pytest.raises(SystemExit, match="All validation checks pass"):
        propose.body(template(propose).replace("All validation checks pass", "Validated"), "Acme", [done()])


def test_lists_what_a_person_should_look_at(propose: ModuleType) -> None:
    held = [("vicat_softening", 95, "its row has a footnote", "Vicat  95*"), ("min_fan_speed", 0, "is it?", "")]
    text = propose.held("Acme", [done(), done(held=held)])
    assert "- `vicat_softening` 95: its row has a footnote. `Vicat 95*`\n- `min_fan_speed` 0: is it?" in text
    assert propose.held("Acme", [done()]) is None


@pytest.mark.parametrize("most", [1, 2, 9])
def test_takes_the_first_makers_with_something_clear(
    propose: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, most: int
) -> None:
    makers = {"a": "Broken", "b": "claimed", "c": "Dull", "d": "earlier", "e": "Fine", "f": "Later"}
    paths = {at: f"data/{maker.lower()}/PLA/pla/filament.json" for at, maker in makers.items()}
    for path in paths.values():
        (tmp_path / path).parent.mkdir(parents=True)
        (tmp_path / path).write_text("{}")
    (tmp_path / "ofd").mkdir()
    (tmp_path / "ofd/brand_claims.json").write_text(json.dumps({"claims": {"claimed": {}}}))
    database: Any = ModuleType("database")
    database.root, database.paths = tmp_path, paths
    asked = []

    def fill(_database: object, record: dict[str, Any], clear_only: bool) -> dict[str, Any]:
        assert clear_only
        asked.append(record["brand"])
        if record["brand"] == "Broken":
            raise propose.Unread("HTTP 503")
        return done(added={"density": 1.24} if record["brand"] in ("Fine", "Later") else {})

    monkeypatch.setattr(propose, "fill", fill)
    records = [{"filament": at, "brand": maker, "name": "PLA"} for at, maker in makers.items()]
    pulls = [
        {"title": "Add earlier values from its data sheets", "files": [{"path": paths["d"]}]},
        {"title": "Add Fine data sheet links", "files": [{"path": paths["e"]}]},
    ]
    found = propose.propose(database, records, propose.sent_before(pulls), most)
    assert [(maker, len(filled)) for maker, filled in found] == [("Fine", 1), ("Later", 1)][:most]
    assert asked == ["Broken", "Dull", "Fine", "Later"][: 2 + most]


@pytest.mark.parametrize(
    ("error", "raised"), [("Unread", SystemExit), ("KeyError", KeyError)], ids=["no sheet can be read", "a bug"]
)
def test_a_run_that_failed_is_no_quiet_week(
    propose: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: str, raised: type[BaseException]
) -> None:
    path = "data/acme/PLA/pla/filament.json"
    (tmp_path / path).parent.mkdir(parents=True)
    (tmp_path / path).write_text("{}")
    (tmp_path / "ofd").mkdir()
    (tmp_path / "ofd/brand_claims.json").write_text('{"claims": {}}')
    database: Any = ModuleType("database")
    database.root, database.paths = tmp_path, {"a": path}

    def fill(*_: object, **__: object) -> None:
        raise (propose.Unread if error == "Unread" else KeyError)("density")

    monkeypatch.setattr(propose, "fill", fill)
    with pytest.raises(raised):
        propose.propose(database, [{"filament": "a", "brand": "Acme", "name": "PLA"}], set(), 10)


def test_a_step_that_can_fail_is_not_piped() -> None:
    """GitHub takes a pipe's last command for the step's outcome, so a failed validation would be sent."""
    lines = Path(".github/workflows/upstream.yml").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if "ofd validate" in line and "|" in line] == []
