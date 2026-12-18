from catalog.datasheets.checks import check
from catalog.datasheets.readers.voxel import read_voxel
from tests.helpers import fixture, record_of


def test_keeps_printed_results_and_degrees_written_without_their_sign() -> None:
    text = fixture("voxel-petg.txt")
    reading = read_voxel(text)
    assert reading is not None
    assert (reading["title"], reading["density"]) == ("VOXELPETG+ (PRO)", 1.27)
    assert reading["specimen"] is not None
    assert {(each["property"], each["direction"]): each["value"] for each in reading["measurements"]} == {
        # "(240C/2.16KG)" is its test's condition.
        ("melt_flow_rate", None): 20,
        ("tensile_strength", "XY"): 52.5,
        ("tensile_strength", "Z"): 46.8,
        ("elongation_at_break", None): 83,
        ("flexural_strength", None): 58.5,
        ("flexural_modulus", None): 1072,
        ("izod_impact_strength", None): 5,
    }
    assert {each.get("made") for each in reading["measurements"] if each["property"] != "melt_flow_rate"} == {"printed"}
    # "Heat Distortion Temputure GB/T 1634 72 C" names no load.
    assert any(row.startswith("Heat Distortion") for row in reading["unparsed"])
    assert (reading["nozzle"], reading["bed"], reading["fan"]) == (
        {"min": 230, "max": 260},
        {"min": 60, "max": 80},
        {"min": 20, "max": 20},
    )
    assert check(record_of(reading, "Voxel PLA", name="PETG"), text) == []


def test_reads_a_melt_flow_range() -> None:
    reading = read_voxel(fixture("voxel-pla.txt"))
    assert reading is not None
    flow = next(each for each in reading["measurements"] if each["property"] == "melt_flow_rate")
    assert (flow["value"], flow.get("low"), flow.get("high")) == (None, 5, 10)


def test_another_template_is_none() -> None:
    assert read_voxel(fixture("mosaic-pla.txt")) is None


def test_without_its_printing_setting_its_pieces_are_not_said_to_be_printed() -> None:
    reading = read_voxel(fixture("voxel-pla.txt").replace("\nPRINTING SETTING\n", "\nSETTINGS\n"))
    assert reading is not None
    assert reading["specimen"] is None
