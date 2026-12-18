import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.inslogic import _drying, read_inslogic
from catalog.datasheets.record import Drying, Range, Reading
from tests.helpers import fixture, record_of, unprinted, values


def read(name: str, *replaced: tuple[str, str]) -> Reading:
    text = fixture(f"inslogic-{name}.txt")
    for old, new in replaced:
        assert old in text
        text = text.replace(old, new)
    reading = read_inslogic(text)
    assert reading is not None
    return reading


class TestAnInslogicSheet:
    def test_is_titled_by_its_product_and_versioned_by_its_date(self) -> None:
        reading = read("high-speed-marble-pla")
        assert (reading["title"], reading["version"]) == ("Inslogic High-Speed Marble PLA Filament", "1.20.2024")

    def test_keeps_a_result_from_a_piece_only_where_its_row_names_its_direction(self) -> None:
        reading = read("high-speed-marble-pla")
        assert reading["density"] == 1.25
        assert values(reading) == {
            "melting_temperature": 165,
            "glass_transition": 63,
            "izod_impact_strength_notched": 11.2,
        }
        assert reading["measurements"][-1]["direction"] == "XY"
        held = unprinted(reading)
        assert held["tensile_strength"] == (42, None)
        assert held["heat_deflection_045"] == (55.8, None)
        assert check(record_of(reading, "Inslogic"), fixture("inslogic-high-speed-marble-pla.txt")) == []

    def test_gives_its_settings(self) -> None:
        reading = read("high-speed-marble-pla")
        assert reading["nozzle"] == {"min": 190, "max": 260}
        assert reading["print_speed"] == {"min": 50, "max": 600}
        assert reading["bed"] == {"min": 50, "max": 60}
        assert reading["fan"] == {"min": 100, "max": 100}
        assert reading["min_nozzle"] == 0.4
        assert reading["drying"] == {"temperature": 50, "hours": 4}

    def test_gives_only_the_highest_speed_where_it_says_no_lowest(self) -> None:
        reading = read("tpu-90a")
        assert reading["nozzle"] == {"min": 220, "max": 240}
        assert reading["print_speed"] == {"min": None, "max": 40}
        assert unprinted(reading) == {
            "heat_deflection_045": (36, None),
            "tensile_strength": (30, None),
            # "≥1000%".
            "elongation_at_break": (None, None),
        }
        (elongation,) = [each for each in reading["measurements"] if each["property"] == "elongation_at_break"]
        assert (elongation.get("low"), elongation.get("high")) == (1000, None)

    @pytest.mark.parametrize(
        ("said", "fan"),
        [
            ("Off", {"min": 0, "max": 0}),
            ("Off. Set the auxiliary part cooling fan to 20%", {"min": 0, "max": 0}),
            ("0-20%", {"min": 0, "max": 20}),
        ],
    )
    def test_a_fan_that_is_off_is_at_0(self, said: str, fan: Range) -> None:
        assert read("tpu-90a", ("Cooling Fan Speed 100%", f"Cooling Fan Speed {said}"))["fan"] == fan

    def test_without_its_settings_has_none(self) -> None:
        reading = read("tpu-90a", ("Nozzle ", "Tip "), ("Bed Temp", "Plate Temp"), ("Drying Settings", "Dry"))
        assert (reading["nozzle"], reading["print_speed"], reading["bed"]) == (None, None, None)
        assert (reading["min_nozzle"], reading["drying"]) == (None, None)


@pytest.mark.parametrize(
    ("setting", "drying"),
    [
        ("50 °C, 4h", {"temperature": 50, "hours": 4}),
        ("50 °C, 4-6h", {"temperature": 50, "hours": None}),
        ("90 °C for 12h, 110 °C for 4h", {"temperature": 90, "hours": 12}),
        ("Not needed", None),
    ],
)
def test_drying_is_the_first_way_and_hours_only_when_one_number(setting: str, drying: Drying | None) -> None:
    assert _drying(setting) == drying


def test_another_makers_sheet_is_not_read() -> None:
    assert read_inslogic("") is None
    assert read_inslogic(fixture("siddament-petg.txt")) is None
    assert read_inslogic("Property Method Metric\nTECHNICAL DATA SHEET") is None
