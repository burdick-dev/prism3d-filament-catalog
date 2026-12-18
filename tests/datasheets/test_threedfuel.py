from catalog.datasheets.checks import check
from catalog.datasheets.readers.threedfuel import ANNEALED, MIXED, SECOND_FLAT, read_3d_fuel
from catalog.datasheets.record import Reading
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_3d_fuel(fixture(f"3d-fuel-{name}.txt"))
    assert reading is not None
    return reading


class TestATough3DFuelSheet:
    def test_keeps_the_flat_and_the_upright_result_of_each_row(self) -> None:
        reading = read("tough-pro-pla")
        assert (reading["title"], reading["version"], reading["density"]) == ("Tough Pro PLA+", "October 2026", 1.22)
        taken = {(each["property"], each["direction"]): each["value"] for each in reading["measurements"]}
        assert taken == {
            # Ranges: "9-15", "165-180" and "55-60".
            ("melt_flow_rate", None): None,
            ("melting_temperature", None): None,
            ("glass_transition", None): None,
            ("tensile_strength", "XY"): 40,
            ("tensile_strength", "Z"): 24,
            ("tensile_modulus", "XY"): 2865,
            ("tensile_modulus", "Z"): 2477,
            ("flexural_strength", "XY"): 73,
            ("flexural_strength", "Z"): 46,
            ("flexural_modulus", "XY"): 2414,
            ("flexural_modulus", "Z"): 2352,
            ("izod_impact_strength_notched", "XY"): 160,
            ("izod_impact_strength_notched", "Z"): 109,
        }
        # Its impact strength is in J/m, which the checks hold back.
        problems = check(record_of(reading, "3D Fuel"), fixture("3d-fuel-tough-pro-pla.txt"))
        assert len(problems) == 2
        assert all("kJ/m2" in str(problem) for problem in problems)

    def test_passes_over_the_second_flat_orientation_and_annealed_pieces(self) -> None:
        held = {each["source_quote"]: each["reason"] for each in read("tough-pro-pla")["held_back"]}
        assert held["Tensile Strength, psi (MPa) | YX Axis | (32) | D638"] == SECOND_FLAT
        crystalline = "Notched Izod Impact [crystalline], ft-lb/in (J/m) 4.37 (233) 3.74 (200) 1.19 (64) D256"
        assert held[crystalline] == ANNEALED

    def test_gives_its_settings(self) -> None:
        reading = read("tough-pro-pla")
        assert reading["nozzle"] == {"min": 230, "max": 250}
        assert reading["bed"] == {"min": 0, "max": 60}
        assert reading["print_speed"] == {"min": 60, "max": 250}
        assert reading["drying"] == {"temperature": 50, "hours": None}


class TestAStandard3DFuelSheet:
    def test_keeps_its_printed_results_and_its_settings_in_words(self) -> None:
        reading = read("standard-pla")
        assert reading["title"] == "Standard PLA"
        assert values(reading) == {
            "tensile_strength": 41,
            "tensile_strength_yield": 37,
            "tensile_modulus": 3200,
            "elongation_at_break": 1.8,
        }
        assert reading["nozzle"] == {"min": 185, "max": 205}
        assert reading["print_speed"] == {"min": 50, "max": 100}
        assert check(record_of(reading, "3D Fuel"), fixture("3d-fuel-standard-pla.txt")) == []


class TestAPro3DFuelSheet:
    def test_keeps_only_the_plastics_own_properties(self) -> None:
        reading = read("pro-pctg")
        assert (reading["title"], reading["density"]) == ("Pro PCTG", 1.23)
        assert values(reading) == {"glass_transition": 84}
        assert MIXED in {each["reason"] for each in reading["held_back"]}
        assert check(record_of(reading, "3D Fuel"), fixture("3d-fuel-pro-pctg.txt")) == []


def test_another_template_is_none() -> None:
    assert read_3d_fuel(fixture("francofil-pla.txt")) is None
