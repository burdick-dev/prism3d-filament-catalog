from catalog.datasheets.checks import check
from catalog.datasheets.readers.mosaic import read_mosaic
from tests.helpers import fixture, made, record_of, values


def test_a_mosaic_sheet_keeps_its_density_and_settings() -> None:
    reading = read_mosaic(fixture("mosaic-pla.txt"))
    assert reading is not None
    assert (reading["title"], reading["version"], reading["density"]) == ("Mosaic PL A", "11/2025", 1.31)
    assert values(reading) == {}
    assert set(made(reading).values()) == {None}
    assert reading["nozzle"] == {"min": 215, "max": 215}
    assert reading["drying"] == {"temperature": 70, "hours": 6}
    assert check(record_of(reading, "Mosaic", name="PLA"), fixture("mosaic-pla.txt")) == []


def test_another_template_is_none() -> None:
    assert read_mosaic(fixture("mosaic-pla.txt").replace("Property Standard Typical Value", "")) is None
