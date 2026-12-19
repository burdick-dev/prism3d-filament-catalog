from catalog.datasheets.checks import check
from catalog.datasheets.readers.aurapol import read_aurapol
from tests.helpers import fixture, record_of, unprinted


def test_reads_the_rows_and_printing_properties() -> None:
    text = fixture("aurapol-asa.txt")
    reading = read_aurapol(text)
    assert reading is not None
    # The sheet's text has no "ASA 3D Filament" line: its description names the material.
    assert (reading["title"], reading["version"], reading["density"]) == ("ASA", None, 1.07)
    # Read whole; none says how its pieces were made.
    assert unprinted(reading) == {
        "heat_deflection_045": (96, None),
        "heat_deflection_18": (86, None),
        "vicat_softening": (94, None),
        "tensile_strength_yield": (40, None),
        "tensile_modulus": (1726, None),
        "elongation_at_break": (35, None),
        "elongation_at_yield": (5, None),
    }
    assert (reading["nozzle"], reading["bed"], reading["fan"]) == (
        {"min": 255, "max": 265},
        {"min": 105, "max": 115},
        {"min": 0, "max": 30},
    )
    assert reading["drying"] == {"temperature": 80, "hours": None}
    assert check(record_of(reading, "AURAPOL"), text) == []


def test_takes_the_title_line_and_a_drying_ranges_lowest_temperature() -> None:
    reading = read_aurapol(fixture("aurapol-abs.txt"))
    assert reading is not None
    # The maker titled ABS's sheet "ASA": it is held back as another product's (catalog.datasheets.targets).
    assert reading["title"] == "ASA"
    # "2 - 4 hours at 80-85°C".
    assert reading["drying"] == {"temperature": 80, "hours": None}


def test_a_setting_that_says_no_amount_is_none() -> None:
    text = fixture("aurapol-pla-ht110.txt")
    reading = read_aurapol(text)
    assert reading is not None
    assert (reading["title"], reading["density"]) == ("PLA HT110", 1.35)
    # "Cooling print object yes"; its drying's "2 -4 hours at 60" has no unit and sits apart.
    assert (reading["fan"], reading["drying"]) == (None, None)
    assert check(record_of(reading, "AURAPOL"), text) == []


def test_the_other_sheets_pass_their_checks() -> None:
    for name in ["petg", "pla"]:
        text = fixture(f"aurapol-{name}.txt")
        reading = read_aurapol(text)
        assert reading is not None
        assert check(record_of(reading, "AURAPOL"), text) == []


def test_another_template_is_none() -> None:
    assert read_aurapol(fixture("filamentworld-abs.txt")) is None
    assert read_aurapol("DATA SHEET\nPLA 3D Filament\nAURAPOL") is None
