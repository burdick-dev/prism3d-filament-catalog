import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.nebula import read_nebula
from catalog.datasheets.record import Reading
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_nebula(fixture(f"nebula-{name}.txt"))
    assert reading is not None
    return reading


class TestANebulaSheet:
    @pytest.mark.parametrize(
        ("name", "title", "density", "kept"),
        [
            # Its glass transition is a range, "55-60".
            ("pla-premium", "PREMIUM PLA", 1.24, {"melt_flow_rate": 6, "glass_transition": None}),
            ("petg-premium", "PREMIUM PET-G", 1.23, {"glass_transition": 80}),
            # The line above its material says more than the heading's "HIPS 404".
            ("hips-404", "TECH HIPS 404", 1.05, {}),
            # Its text layer gives the first values before their labels.
            ("pla-607", "TECH PLA 607", 1.22, {"glass_transition": None}),
        ],
    )
    def test_keeps_the_plastics_own_properties(
        self, name: str, title: str, density: float, kept: dict[str, float | None]
    ) -> None:
        reading = read(name)
        assert (reading["title"], reading["density"]) == (title, density)
        assert values(reading) == kept
        assert check(record_of(reading, "Nebula"), fixture(f"nebula-{name}.txt")) == []

    def test_gives_its_temperatures(self) -> None:
        reading = read("pla-premium")
        assert reading["nozzle"] == {"min": 190, "max": 240}
        assert reading["bed"] == {"min": 0, "max": 60}

    def test_leaves_out_results_from_pieces_it_does_not_say_were_printed(self) -> None:
        reading = read("pla-premium")
        held = {each["source_quote"]: (each["property"], each["reason"]) for each in reading["held_back"]}
        # A label wrapped onto a second line is one row with its value.
        row = "WYTRZYMAŁOŚĆ NA ROZCIĄGANIE PRZY ZERWANIU, PSI (MPa) 7700 (53) D882"
        assert held[row] == ("tensile_strength", NOT_SAID)
        assert {property for property, reason in held.values() if reason == NOT_SAID} == {
            "tensile_strength",
            "tensile_modulus",
            "elongation_at_break",
            "izod_impact_strength",
            "flexural_strength",
            # "66 PSI" is method B's load.
            "heat_deflection_045",
        }

    def test_does_not_take_the_density_of_a_heap_of_pellets(self) -> None:
        assert "Gęstość nasypowa 0.72" in fixture("nebula-petg-premium.txt")
        assert read("petg-premium")["density"] == 1.23

    @pytest.mark.parametrize("missing", ["KARTA TECHNICZNA", "WŁAŚCIWOŚCI JEDNOSTKI"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read_nebula(fixture("nebula-pla-premium.txt").replace(missing, "")) is None

    def test_is_titled_by_its_heading_where_it_names_no_material(self) -> None:
        reading = read_nebula("KARTA TECHNICZNA PLA\nWŁAŚCIWOŚCI JEDNOSTKI\nCIĘŻAR WŁAŚCIWY, G / CM3 1.24 D792")
        assert reading is not None
        assert (reading["title"], reading["density"], reading["nozzle"]) == ("PLA", 1.24, None)
