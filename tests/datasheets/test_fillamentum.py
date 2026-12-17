import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.fillamentum import read_fillamentum
from catalog.datasheets.record import Reading
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import fixture, record_of, values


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

    def test_leaves_out_results_from_pieces_it_does_not_say_were_printed(self) -> None:
        held = {each["source_quote"]: each for each in read("abs-extrafill")["held_back"]}
        assert held["Flexural modulus 1900 MPa ISO 178 2 mm/min"]["reason"] == NOT_SAID
        # A result under a label of its own is quoted with it; one at yield or at break is named by neither.
        assert held["Izod impact strength | 24 kJ/m2 ISO 180-1A 23 °C, notched"]["value"] == 24
        yielding = held["Tensile strength | 39 MPa ISO 527 at yield, 50 mm/min"]
        assert (yielding["value"], yielding["reason"]) == (None, NOT_SAID)

    def test_is_not_another_template(self) -> None:
        assert read_fillamentum(fixture("fillamentum-abs-extrafill.txt").replace("fillamentum.com", "")) is None
