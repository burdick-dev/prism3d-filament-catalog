import json

import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.add_north import read_add_north
from catalog.datasheets.record import Reading
from catalog.datasheets.specimens import NOT_SAID
from tests.helpers import FIXTURES, fixture, record_of, values


def items_of(name: str) -> list[Item]:
    items: list[Item] = json.loads((FIXTURES / f"add-north-{name}.items.json").read_text(encoding="utf-8"))
    return items


def read(name: str, without: str = "") -> Reading | None:
    items = [item for item in items_of(name) if item["text"] != without]
    return read_add_north(fixture(f"add-north-{name}.txt"), items)


class TestAnAddNorthSheet:
    @pytest.mark.parametrize(
        ("name", "title", "density", "glass"),
        [("petg", "PETG", 1.27, 80), ("ht-pla-pro-matte", "HT-PLA PRO MATTE", 1.4, 60)],
    )
    def test_keeps_density_and_glass_transition(self, name: str, title: str, density: float, glass: float) -> None:
        reading = read(name)
        assert reading is not None
        assert (reading["title"], reading["version"]) == (title, "1.1")
        assert reading["density"] == density
        assert values(reading) == {"glass_transition": glass}
        assert check(record_of(reading, "Add-North"), fixture(f"add-north-{name}.txt"), items=items_of(name)) == []

    def test_pairs_each_value_with_the_label_it_sits_beside(self) -> None:
        # The text layer gives this sheet's values last, from the bottom row up.
        reading = read("petg")
        assert reading is not None
        held = {each["property"]: (each["value"], each["reason"]) for each in reading["held_back"]}
        assert held == {
            "tensile_strength": (45, NOT_SAID),
            "tensile_modulus": (1651, NOT_SAID),
            "elongation_at_break": (24, NOT_SAID),
            "flexural_strength": (72, NOT_SAID),
            "flexural_modulus": (1600, NOT_SAID),
            # Its label wraps, with the load's unit on the second line.
            "heat_deflection_045": (78, NOT_SAID),
        }

    def test_passes_over_a_row_without_a_value(self) -> None:
        reading = read("petg", without="80")
        assert reading is not None
        assert reading["measurements"] == []
        assert reading["unparsed"] == []

    @pytest.mark.parametrize("missing", ["Product", "Revision", "Density", "DATE ISSUED"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read("petg", without=missing) is None

    def test_is_not_another_makers(self) -> None:
        assert read_add_north("TECHNICAL DATA SHEET", items_of("petg")) is None
