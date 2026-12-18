from catalog.datasheets.checks import check
from catalog.datasheets.readers.filamentive import read_filamentive
from tests.helpers import fixture, made, record_of


def test_joins_labels_wrapped_onto_lines_of_their_own() -> None:
    text = fixture("filamentive-rpetg.txt")
    reading = read_filamentive(text)
    assert reading is not None
    assert (reading["title"], reading["density"]) == ("rPETg", 1.27)
    kept = {each["property"]: each["value"] for each in reading["measurements"]}
    # "Tensile Strength at\nYield\nISO 527 50.4 MPa", and "gr/10 min".
    assert kept["tensile_strength_yield"] == 50.4
    assert kept["melt_flow_rate"] == 6.4
    # No sheet says how its pieces were made.
    assert set(made(reading).values()) == {None}
    assert reading["nozzle"] == {"min": 195, "max": 235}
    assert check(record_of(reading, "Filamentive"), text) == []


def test_reads_the_last_table_a_range_and_a_gpa() -> None:
    text = fixture("filamentive-rpla.txt")
    reading = read_filamentive(text)
    assert reading is not None
    assert (reading["title"], reading["version"]) == ("rPLA", "April 2025")
    kept = {each["property"]: each for each in reading["measurements"]}
    assert (kept["glass_transition"].get("low"), kept["glass_transition"].get("high")) == (55, 60)
    assert kept["tensile_modulus"]["value"] == 3500
    # "D12386", the sheet's D1238.
    assert kept["melt_flow_rate"]["value"] == 6


def test_glyph_codes_are_not_read() -> None:
    assert read_filamentive(fixture("filamentive-asa.txt")) is None
