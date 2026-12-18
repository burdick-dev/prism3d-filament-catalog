from catalog.datasheets.checks import check
from catalog.datasheets.readers.kexcelled import MAXIMUM_FORCE, ON_EDGE, read_kexcelled
from catalog.datasheets.results import DENSITY_NOT_EXACT
from tests.helpers import fixture, record_of


def test_keeps_ranges_by_the_column_they_were_printed_in() -> None:
    text = fixture("kexcelled-k5-abs-t.txt")
    reading = read_kexcelled(text)
    assert reading is not None
    assert (reading["title"], reading["version"]) == ("THE K5 ABS T", "06")
    kept = {
        (each["property"], each["direction"]): (each.get("low"), each.get("high")) for each in reading["measurements"]
    }
    assert kept[("tensile_strength", "XY")] == (32, 36)
    assert kept[("tensile_strength", "Z")] == (16, 22)
    assert kept[("impact_strength_notched", "XY")] == (8, 14)
    assert kept[("tensile_modulus", "Z")] == (1100, 1300)
    assert kept[("melt_flow_rate", None)] == (20, 30)
    assert ("flexural_strength", "XY") not in kept
    assert {each["made"] for each in reading["measurements"] if each["direction"]} == {"printed"}
    check_problems = check(record_of(reading, "kexcelled", name="The K5 ABS T"), text)
    assert check_problems == []


def test_takes_the_heat_deflection_load_from_its_footnote() -> None:
    reading = read_kexcelled(fixture("kexcelled-k5-abs-t.txt"))
    assert reading is not None
    deflection = next(each for each in reading["measurements"] if each["property"].startswith("heat_deflection"))
    assert (deflection["property"], deflection["value"]) == ("heat_deflection_045", 91)
    melting = next(each for each in reading["measurements"] if each["property"] == "melting_temperature")
    assert (melting["value"], melting.get("approximate")) == (190, True)


def test_holds_back_the_edge_column_maximum_force_and_a_density_range() -> None:
    reading = read_kexcelled(fixture("kexcelled-k8-tpu-64d.txt"))
    assert reading is not None
    reasons = {each["reason"] for each in reading["held_back"]}
    assert {ON_EDGE, MAXIMUM_FORCE, DENSITY_NOT_EXACT} <= reasons
    assert reading["density"] is None


def test_gives_its_settings() -> None:
    reading = read_kexcelled(fixture("kexcelled-k5-abs-t.txt"))
    assert reading is not None
    assert (reading["nozzle"], reading["bed"]) == ({"min": 250, "max": 290}, {"min": 80, "max": 100})
    assert (reading["fan"], reading["print_speed"]) == ({"min": 0, "max": 60}, {"min": None, "max": 200})


def test_another_template_is_none() -> None:
    assert read_kexcelled(fixture("mosaic-pla.txt")) is None


def test_a_footnoted_row_without_its_unit_is_listed_not_read() -> None:
    text = fixture("kexcelled-k5-abs-t.txt").replace("20~30g/10min", "20~30")
    reading = read_kexcelled(text)
    assert reading is not None
    assert "Melt flow rate (MFR) | 20~30 ISO 1133" in reading["unparsed"]
