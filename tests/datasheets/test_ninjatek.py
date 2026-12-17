from catalog.datasheets.checks import check
from catalog.datasheets.readers.ninjatek import read_ninjatek
from catalog.datasheets.record import Reading
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_ninjatek(fixture(f"ninjatek-{name}.txt"))
    assert reading is not None
    return reading


class TestANinjaTekSheet:
    def test_keeps_the_metric_results_of_its_printed_pieces(self) -> None:
        reading = read("cheetah")
        assert (reading["title"], reading["density"]) == ("Cheetah", 1.22)
        assert values(reading) == {
            "water_absorption": 0.18,
            "tensile_strength_yield": 9,
            "tensile_strength": 39,
            "tensile_modulus": 26,
            "elongation_at_yield": 55,
            "elongation_at_break": 580,
            "izod_impact_strength_notched": 19.1,
            "melting_temperature": 220,
            "glass_transition": -24,
            "heat_deflection_045": 49,
        }
        quotes = {each["source_quote"] for each in reading["measurements"]}
        assert "Tensile Strength, Yield | ASTM D638 | 9 Mpa" in quotes
        assert check(record_of(reading, "NinjaTek"), fixture("ninjatek-cheetah.txt")) == []

    def test_a_heat_deflection_at_another_load_is_not_kept(self) -> None:
        unparsed = read("cheetah")["unparsed"]
        assert unparsed == ["Heat Deflection Temperature (HDT) @ 10.75psi/ 0.07 MPa | ASTM D648 | 74° C"]

    def test_without_its_test_pieces_keeps_only_the_plastics_own_properties(self) -> None:
        reading = read("chinchilla")
        assert values(reading) == {"water_absorption": 0.8, "melting_temperature": 180, "glass_transition": -80}
        assert {each["reason"] for each in reading["held_back"]} == {NOT_SAID}

    def test_is_not_another_template(self) -> None:
        assert read_ninjatek(fixture("ninjatek-cheetah.txt").replace("Imperial Metric", "")) is None
