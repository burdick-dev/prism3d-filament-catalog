import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.francofil import read_francofil
from catalog.datasheets.record import Reading
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import fixture, record_of, values


def read(name: str, text: str | None = None) -> Reading:
    reading = read_francofil(fixture(f"francofil-{name}.txt") if text is None else text)
    assert reading is not None
    return reading


class TestAFrancofilSheet:
    def test_keeps_the_results_of_its_printed_pieces(self) -> None:
        reading = read("pla")
        assert (reading["title"], reading["density"]) == ("PLA", 1.24)
        assert reading["specimen"] is not None
        assert values(reading) == {
            "tensile_modulus": 2612,
            "tensile_strength_yield": 53,
            # "tensile strenght", as the sheet spells it.
            "tensile_strength": 51,
            "elongation_at_yield": 2.1,
            "elongation_at_break": 2.5,
            "flexural_strength": 100,
            "flexural_modulus": 4960,
            "impact_strength_notched": 2.6,
            "melt_flow_rate": 7.2,
            "glass_transition": 57.5,
            "melting_temperature": 139,
        }
        assert check(record_of(reading, "Francofil"), fixture("francofil-pla.txt")) == []

    @pytest.mark.parametrize(("name", "density"), [("asa", 1.06), ("tpu-95a", 1.21)])
    def test_reads_a_row_in_either_order_and_a_density_without_its_unit(self, name: str, density: float) -> None:
        reading = read(name)
        assert reading["density"] == density
        assert reading["measurements"]
        assert check(record_of(reading, "Francofil"), fixture(f"francofil-{name}.txt")) == []

    def test_gives_its_recommended_settings_not_its_test_pieces(self) -> None:
        reading = read("tpu-95a")
        assert reading["nozzle"] == {"min": 240, "max": 260}
        assert reading["bed"] == {"min": 40, "max": 60}
        assert reading["print_speed"] == {"min": 30, "max": 40}

    def test_without_its_test_pieces_settings_keeps_only_the_plastics_own_properties(self) -> None:
        text = fixture("francofil-pla.txt").replace("des éprouvettes - specimen printing settings", "")
        reading = read("pla", text)
        assert values(reading) == {"melt_flow_rate": 7.2, "glass_transition": 57.5, "melting_temperature": 139}
        assert {each["reason"] for each in reading["held_back"]} == {NOT_SAID}

    def test_is_not_another_template(self) -> None:
        text = fixture("francofil-pla.txt").replace("DONNÉES TECHNIQUES - TECHNICAL DATA SHEET", "", 1)
        assert read_francofil(text) is None
