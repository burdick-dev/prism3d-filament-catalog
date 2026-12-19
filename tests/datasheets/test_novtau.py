from catalog.datasheets.checks import check
from catalog.datasheets.readers.novtau import NOT_READ, read_novtau
from tests.helpers import fixture, record_of


def test_reads_the_title_version_and_print_settings_of_a_sheet_with_no_results() -> None:
    text = fixture("novtau-pc.txt")
    reading = read_novtau(text)
    assert reading is not None
    assert (reading["title"], reading["version"]) == ("PC", "Rev. 1.0")
    assert (reading["nozzle"], reading["bed"], reading["print_speed"]) == (
        {"min": 250, "max": 270},
        {"min": 90, "max": 105},
        # "Up to 200 mm/s" is only the fastest.
        {"min": None, "max": 200},
    )
    assert reading["drying"] == {"temperature": 75, "hours": 6}
    # "Batch COA / test data on request": no result, nothing listed.
    assert (reading["measurements"], reading["unparsed"], reading["density"]) == ([], [], None)
    assert check(record_of(reading, "NOVTAU"), text) == []


def test_reads_a_range_of_drying_as_its_lowest_temperature_and_fewest_hours() -> None:
    reading = read_novtau(fixture("novtau-petg-glow.txt"))
    assert reading is not None
    assert reading["drying"] == {"temperature": 60, "hours": 4}
    assert reading["print_speed"] == {"min": 40, "max": 180}


def test_lists_petg_basics_rows_of_both_directions_unread() -> None:
    text = fixture("novtau-petg-basic.txt")
    reading = read_novtau(text)
    assert reading is not None
    assert reading["measurements"] == []
    assert [row.split(" GB/T")[0] for row in reading["unparsed"]] == [
        "Tensile Strength (X-Y in-plane / Z inter-layer)",
        "Elongation at Break (X-Y / Z)",
        "Tensile Modulus (X-Y / Z)",
        "Flexural Strength / Flexural Modulus",
        "Charpy Notched Impact Strength",
    ]
    # Each value they state is held back, with why.
    assert {held["reason"] for held in reading.get("held_back", [])} == {NOT_READ}
    assert check(record_of(reading, "NOVTAU"), text) == []


def test_is_not_another_template() -> None:
    assert read_novtau("TECHNICAL DATA SHEET\nPETG 3D Printer Filament\nNozzle Temperature 230 °C") is None
