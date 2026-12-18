import json

import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.nobufil import read_nobufil
from catalog.datasheets.record import Reading
from tests.helpers import FIXTURES, fixture, made, record_of, values


def read(name: str, without: str = "") -> Reading | None:
    items: list[Item] = json.loads((FIXTURES / f"nobufil-{name}.items.json").read_text(encoding="utf-8"))
    return read_nobufil(fixture(f"nobufil-{name}.txt"), [item for item in items if item["text"] != without])


class TestANobufilSheet:
    def test_keeps_the_results_of_its_printed_column(self) -> None:
        reading = read("pctg")
        assert reading is not None
        assert (reading["title"], reading["version"], reading["density"]) == ("PCTG", "23.12", 1.23)
        assert values(reading) == {
            "tensile_strength": 50,
            "elongation_at_break": 14,
            "izod_impact_strength_notched": 4,
            "izod_impact_strength": 41,
        }
        assert {each["direction"] for each in reading["measurements"]} == {None}
        assert check(record_of(reading, "Nobufil"), fixture("nobufil-pctg.txt")) == []

    def test_labels_the_results_of_its_injection_moulded_column(self) -> None:
        reading = read("pctg")
        assert reading is not None
        moulded = {each["source_quote"]: each for each in reading["measurements"] if each.get("made") == "moulded"}
        # One value in its row, and only where it sits says which column it is in.
        assert moulded["HDT A | 65 | °C | ISO 75"]["value"] == 65
        assert set(made(reading).values()) == {"moulded"}
        # "no break" is no result to keep.
        unbroken = {each["source_quote"]: each for each in reading["held_back"]}[
            "Izod Impact strength unnotched | no break | kJ/m² | ISO 180"
        ]
        assert (unbroken["property"], unbroken["value"]) == ("izod_impact_strength", None)

    def test_takes_a_rows_only_value_from_the_column_it_sits_in(self) -> None:
        reading = read("pctg-cf")
        assert values(reading)["heat_deflection_18"] == 72
        assert values(reading)["izod_impact_strength_notched"] == 0.7

    def test_gives_its_settings(self) -> None:
        reading = read("pctg")
        assert reading is not None
        assert reading["nozzle"] == {"min": 245, "max": 265}
        assert reading["bed"] == {"min": 75, "max": 95}
        assert reading["fan"] == {"min": 20, "max": 50}
        assert reading["drying"] == {"temperature": 60, "hours": None}

    def test_takes_no_drying_temperature_from_a_range(self) -> None:
        reading = read("pctg-cf")
        assert "at 60 - 70°C (max.)" in fixture("nobufil-pctg-cf.txt").replace("–", "-")
        assert reading is not None
        assert reading["drying"] is None

    def test_a_fan_at_most_a_speed_says_only_its_highest(self) -> None:
        items: list[Item] = json.loads((FIXTURES / "nobufil-pctg.items.json").read_text(encoding="utf-8"))
        text = fixture("nobufil-pctg.txt").replace("Fan Speed 20-50%", "Fan Speed max. 15%").replace("Bed temp", "Bed")
        reading = read_nobufil(text.replace("version 23.12", ""), items)
        assert reading is not None
        assert (reading["fan"], reading["bed"], reading["version"]) == ({"min": None, "max": 15}, None, None)

    @pytest.mark.parametrize("missing", ["FDM H", "Injection", "Properties", "Print settings"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read("pctg", without=missing) is None
