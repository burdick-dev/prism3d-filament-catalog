import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.devil_design import read_devil_design
from catalog.datasheets.record import Reading
from catalog.datasheets.results import NOT_EXACT
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_devil_design(fixture(f"devil-design-{name}.txt"))
    assert reading is not None
    return reading


class TestADevilDesignCard:
    @pytest.mark.parametrize(
        ("name", "title", "density", "kept"),
        [
            ("asa", "ASA", 1.07, {}),
            # Its colors come before its properties.
            ("pet-g", "PET-G", 1.23, {"glass_transition": 80}),
            ("pa12", "PA12 (nylon)", None, {}),
        ],
    )
    def test_keeps_the_plastics_own_properties(
        self, name: str, title: str, density: float | None, kept: dict[str, float]
    ) -> None:
        reading = read(name)
        assert (reading["title"], reading["density"]) == (title, density)
        assert values(reading) == kept
        assert check(record_of(reading, "Devil Design"), fixture(f"devil-design-{name}.txt")) == []

    def test_gives_its_temperatures(self) -> None:
        reading = read("asa")
        assert reading["nozzle"] == {"min": 230, "max": 240}
        assert reading["bed"] == {"min": 90, "max": 100}

    def test_leaves_out_results_from_pieces_it_does_not_say_were_printed(self) -> None:
        held = {each["source_quote"]: each["reason"] for each in read("asa")["held_back"]}
        assert held == {
            "Vicat Softening Temperature 96°C ASTM D1525": NOT_SAID,
            "Tensile Strength - Yield 500 kg/cm2 ASTM D638": NOT_EXACT,
            "Tensile Elongation - Break 20% ASTM D638": NOT_SAID,
        }

    def test_a_card_without_a_temperature_gives_none(self) -> None:
        reading = read_devil_design(fixture("devil-design-asa.txt").replace("Hotend", ""))
        assert reading is not None
        assert reading["nozzle"] is None

    @pytest.mark.parametrize("missing", ["Product card:", "Physical properties of the material:"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read_devil_design(fixture("devil-design-asa.txt").replace(missing, "")) is None
