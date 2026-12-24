import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.fillamentum import read_fillamentum
from catalog.datasheets.record import Reading
from tests.helpers import fixture, record_of, unprinted, values


def read(name: str) -> Reading:
    reading = read_fillamentum(fixture(f"fillamentum-{name}.txt"))
    assert reading is not None
    return reading


class TestAFillamentumSheet:
    @pytest.mark.parametrize(
        ("name", "title", "density", "kept"),
        [
            ("abs-extrafill", "ABS Extrafill", 1.04, {}),
            # Two melt flow rates, under one label of its own: the first is kept.
            ("cpe-hg100", "CPE HG100", 1.25, {"melt_flow_rate": 1.6, "glass_transition": 90}),
        ],
    )
    def test_keeps_the_plastics_own_properties(
        self, name: str, title: str, density: float, kept: dict[str, float]
    ) -> None:
        reading = read(name)
        assert (reading["title"], reading["density"]) == (title, density)
        assert values(reading) == kept
        assert check(record_of(reading, "Fillamentum"), fixture(f"fillamentum-{name}.txt")) == []

    def test_gives_its_settings(self) -> None:
        reading = read("cpe-hg100")
        assert reading["nozzle"] == {"min": 255, "max": 275}
        assert reading["bed"] == {"min": 70, "max": 85}
        assert reading["drying"] == {"temperature": 60, "hours": None}

    def test_labels_results_from_pieces_it_does_not_say_were_printed_as_not_said(self) -> None:
        reading = read("abs-extrafill")
        kept = unprinted(reading, by="source_quote")
        assert kept["Flexural modulus 1900 MPa ISO 178 2 mm/min"] == (1900, None)
        # A result under a label of its own is quoted with it.
        assert kept["Izod impact strength | 24 kJ/m2 ISO 180-1A 23 °C, notched"] == (24, None)
        assert kept["Elongation at break 20 % ISO 527 50 mm/min"] == (20, None)

    def test_tells_a_strength_at_yield_from_one_at_break(self) -> None:
        by_quote = {each["source_quote"]: each for each in read("abs-extrafill")["measurements"]}
        yielding = by_quote["Tensile strength | 39 MPa ISO 527 at yield, 50 mm/min"]
        breaking = by_quote["Tensile strength | 32 MPa ISO 527 at break, 50 mm/min"]
        assert (yielding["property"], yielding["value"]) == ("tensile_strength_yield", 39)
        assert (breaking["property"], breaking["value"]) == ("tensile_strength", 32)
        assert (yielding["standard"], breaking["standard"]) == ("ISO 527, 50 mm/min", "ISO 527, 50 mm/min")

    @pytest.mark.parametrize("apart", ["\n", " "])
    def test_a_result_at_yield_is_so_called_on_its_labels_line_or_the_next(self, apart: str) -> None:
        text = fixture("fillamentum-abs-extrafill.txt")
        text = text.replace("Tensile strength\n39 MPa", f"Tensile strength{apart}39 MPa")
        text = text.replace("Elongation at break 20 % ISO 527", f"Elongation{apart}8 % ISO 527 at yield,")
        reading = read_fillamentum(text)
        assert reading is not None
        kept = {each["property"]: each["value"] for each in reading["measurements"]}
        assert (kept["tensile_strength_yield"], kept["elongation_at_yield"]) == (39, 8)
        assert "elongation_at_break" not in kept
        assert check(record_of(reading, "Fillamentum"), text) == []

    def test_is_not_another_template(self) -> None:
        assert read_fillamentum(fixture("fillamentum-abs-extrafill.txt").replace("fillamentum.com", "")) is None
