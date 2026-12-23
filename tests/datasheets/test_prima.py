import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.prima import FOOTNOTED_LOAD, read_prima
from catalog.datasheets.record import Reading
from catalog.datasheets.rows import SEVERAL_NUMBERS
from tests.helpers import fixture, record_of, unprinted, values


def read(name: str, *replaced: tuple[str, str]) -> Reading:
    text = fixture(f"{name}.txt")
    for old, new in replaced:
        assert old in text
        text = text.replace(old, new)
    reading = read_prima(text)
    assert reading is not None
    return reading


class TestAPrimaSheet:
    @pytest.mark.parametrize(
        ("name", "title", "version"),
        [
            ("primaselect-pla-satin", "PrimaSelect PLA Satin", "04 (12/01/2022)"),
            ("primaselect-pc", "PrimaSelect PC", "04 (13/01/2022)"),
            # Its title is drawn over the one of the sheet it was made from, "Select PLA".
            ("primavalue-pla-plus", "PrimaValue PLA+", "04 (11/01/2022)"),
        ],
    )
    def test_is_titled_by_the_product_it_is_sold_as(self, name: str, title: str, version: str) -> None:
        reading = read(name)
        assert (reading["title"], reading["version"]) == (title, version)
        assert check(record_of(reading, "PrimaSelect"), fixture(f"{name}.txt")) == []

    def test_gives_its_settings(self) -> None:
        reading = read("primaselect-pla-satin")
        assert reading["nozzle"] == {"min": 210, "max": 230}
        assert reading["bed"] == {"min": 30, "max": 60}
        assert reading["chamber"] is None
        assert reading["fan"] == {"min": 50, "max": 100}
        assert reading["print_speed"] == {"min": 40, "max": 80}

    def test_gives_the_chamber_and_a_fan_that_is_off(self) -> None:
        reading = read("primaselect-pc")
        assert reading["chamber"] == {"min": 60, "max": 90}
        assert reading["fan"] == {"min": 0, "max": 0}

    def test_keeps_density_and_reads_each_range_bound_or_approximate_value(self) -> None:
        reading = read("primaselect-pla-satin")
        assert reading["density"] == 1.24
        ends = {
            each["source_quote"]: (each["value"], each.get("low"), each.get("high"), each.get("approximate", False))
            for each in reading["measurements"]
        }
        assert ends["Tensile strength(Mpa) 31~33"] == (None, 31, 33, False)
        assert ends["Elongation at break(%) >30"] == (None, 30, None, False)
        assert ends["Melt temperature ~160°C ISO 11357"] == (160, None, None, True)
        # Its footnote's mark runs into its range.
        held = {each["source_quote"]: each["reason"] for each in reading["held_back"]}
        assert held["Melt flow rate (MFR) 1 5~10g/10min ISO 1133"] == SEVERAL_NUMBERS
        assert read("primavalue-pla-plus")["density"] is None

    def test_labels_vicat_as_not_said_and_holds_back_heat_deflection_whose_load_a_footnote_gives(self) -> None:
        reading = read("primaselect-pla-satin")
        assert unprinted(reading) == {"vicat_softening": (60, None)}
        held = {each["property"]: (each["value"], each["reason"]) for each in reading["held_back"]}
        assert held["heat_deflection_045"] == (53, FOOTNOTED_LOAD)

    def test_without_its_footnotes_still_leaves_heat_deflection_out(self) -> None:
        reading = read("primaselect-pla-satin", ("test conditions", "notes"))
        assert "Heat deflection temperature(HDT)2 53°C ISO 75" in reading["excluded"]

    def test_keeps_an_exact_result_of_a_printed_piece(self) -> None:
        reading = read("primaselect-pla-satin", ("31~33", "32"))
        assert values(reading)["tensile_strength"] == 32
        assert reading["specimen"] == {"process": "printed", "source_quote": "All test specimens were printed"}

    def test_without_a_revision_or_its_statement_has_neither(self) -> None:
        reading = read("primaselect-pla-satin", ("KT005", ""), ("were printed", "were made"))
        assert (reading["version"], reading["specimen"]) == (None, None)


def test_a_sheet_whose_trade_name_is_of_another_plastic_is_not_read() -> None:
    assert "Trade name THE K7TM PET CF10" in fixture("primaselect-pc-cf.txt")
    assert "Select PC-CF" in fixture("primaselect-pc-cf.txt")
    assert read_prima(fixture("primaselect-pc-cf.txt")) is None


def test_another_makers_sheet_is_not_read() -> None:
    assert read_prima("") is None
    assert read_prima(fixture("inslogic-tpu-90a.txt")) is None
    assert read_prima("Trade name THE K5™ PLA\nSelect PLA") is None
