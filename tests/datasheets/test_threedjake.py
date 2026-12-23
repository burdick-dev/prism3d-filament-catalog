import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.threedjake import read_3djake
from catalog.datasheets.record import Reading
from catalog.datasheets.rows import SEVERAL_LOADS
from tests.helpers import fixture, record_of, unprinted, values


def read(name: str) -> Reading:
    reading = read_3djake(fixture(f"3djake-{name}.txt"))
    assert reading is not None
    return reading


class TestA3djakeSheet:
    def test_keeps_the_results_of_pieces_it_says_were_printed(self) -> None:
        reading = read("ecopla-silk")
        assert (reading["title"], reading["version"], reading["density"]) == ("ecoPLA Silk", "1.1", 1.224)
        # Its decimals are commas with three digits after them.
        assert values(reading) == {
            "melt_flow_rate": 10.92,
            "tensile_strength_yield": 39.928,
            "elongation_at_yield": 10.166,
            "elongation_at_break": 44.554,
            "tensile_modulus": 411.583,
            "impact_strength": 3.309,
        }
        # "non-injection molded" does not say its pieces were injection moulded.
        assert check(record_of(reading, "3DJAKE"), fixture("3djake-ecopla-silk.txt")) == []

    def test_of_other_sheets_keeps_results_without_saying_how_their_pieces_were_made(self) -> None:
        reading = read("asa")
        assert reading["specimen"] is None
        assert reading["density"] == 1.1
        assert values(reading) == {"melt_flow_rate": 15, "melting_temperature": 190}
        # Its strengths in kg / cm² are converted to MPa.
        assert unprinted(reading, by="source_quote") == {
            "VICAT A 95 °C ISO 306": (95, None),
            "Tensile strength 800 kg / cm² ASTM D790": (78.5, None),
            "Tensile modulus 22100 kg / cm² ASTM D790": (2170, None),
        }
        assert reading["held_back"] == []
        assert check(record_of(reading, "3DJAKE"), fixture("3djake-asa.txt")) == []

    def test_reads_a_specific_gravity_without_a_unit_and_a_row_of_three_lines(self) -> None:
        reading = read("pctg")
        assert reading["density"] == 1.23
        row = "Heat Distortion Temp @0,455 MPa/@ 1,820 MPa 76 / 64 °C ISO 75"
        assert [each["reason"] for each in reading["held_back"] if each["source_quote"] == row] == [SEVERAL_LOADS]

    @pytest.mark.parametrize(
        ("name", "nozzle", "bed"), [("asa", (210, 250), (60, 100)), ("pctg", (250, 270), (90, 110))]
    )
    def test_gives_its_temperatures(self, name: str, nozzle: tuple[int, int], bed: tuple[int, int]) -> None:
        reading = read(name)
        assert reading["nozzle"] == {"min": nozzle[0], "max": nozzle[1]}
        assert reading["bed"] == {"min": bed[0], "max": bed[1]}

    def test_a_temperature_around_a_middle_is_both_ends(self) -> None:
        text = fixture("3djake-asa.txt").replace(
            "Printing temperature 210 – 250 °C", "Printing temperature 215 ± 10 °C"
        )
        reading = read_3djake(text.replace("recommended temperature is", ""))
        assert reading is not None
        assert (reading["nozzle"], reading["bed"]) == ({"min": 205, "max": 225}, None)

    @pytest.mark.parametrize("missing", ["Technical Data Sheet", "Product name: 3DJAKE", "Packaging:"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read_3djake(fixture("3djake-asa.txt").replace(missing, "")) is None
