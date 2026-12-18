from catalog.datasheets.checks import check
from catalog.datasheets.readers.threedpc import read_3d_printing_canada
from tests.helpers import as_printed, fixture, made, record_of


def read(text: str) -> dict[tuple[str, str | None], float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    reading = read_3d_printing_canada(text)
    assert reading is not None
    return {
        (each["property"], each["direction"]): each["value"] for each in reading["measurements"] if as_printed(each)
    }


def test_keeps_the_plastics_own_properties_and_its_layer_adhesion_as_z() -> None:
    text = fixture("3d-printing-canada-budget-pla.txt")
    reading = read_3d_printing_canada(text)
    assert reading is not None
    assert (reading["title"], reading["version"], reading["density"]) == ("Budget PLA", "1.0", 1.26)
    assert read(text) == {
        ("melt_flow_rate", None): 6,
        ("water_absorption", None): 0.25,
        ("impact_strength", "Z"): 3.1,
        ("melting_temperature", None): 160,
    }
    assert None in made(reading).values()
    assert check(record_of(reading, "3D Printing Canada"), text) == []


def test_without_its_footnote_the_layer_adhesion_is_not_kept() -> None:
    text = fixture("3d-printing-canada-budget-pla.txt").replace("¹ Impact strength of specimens", "")
    assert ("impact_strength", "Z") not in read(text)


def test_gives_its_settings() -> None:
    reading = read_3d_printing_canada(fixture("3d-printing-canada-budget-pla.txt"))
    assert reading is not None
    assert reading["nozzle"] == {"min": 190, "max": 230}
    assert reading["bed"] == {"min": 55, "max": 65}
    assert reading["fan"] == {"min": 50, "max": 100}
    # "Up to 300 mm/s" is only its highest.
    assert reading["print_speed"] == {"min": None, "max": 300}


def test_another_template_is_none() -> None:
    assert read_3d_printing_canada(fixture("mosaic-pla.txt")) is None
