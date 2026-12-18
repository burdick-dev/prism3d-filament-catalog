import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.fiberthree import BASE_MATERIAL, read_fiberthree
from catalog.datasheets.record import Reading
from tests.helpers import fixture, record_of, values


def read(name: str, *replaced: tuple[str, str]) -> Reading:
    text = fixture(f"fiberthree-{name}.txt")
    for old, new in replaced:
        assert old in text
        text = text.replace(old, new)
    reading = read_fiberthree(text)
    assert reading is not None
    return reading


class TestAFiberThreeSheet:
    def test_is_titled_by_its_product_and_versioned_by_its_month(self) -> None:
        reading = read("pa-cf-pro")
        assert (reading["title"], reading["version"]) == ("F3 PA-CF Pro", "Dezember 2024")

    def test_has_no_version_where_no_month_follows_its_product(self) -> None:
        assert read("pa-cf-pro", ("Dezember 2024", "Issue 3"))["version"] is None

    def test_keeps_the_results_of_its_printed_pieces(self) -> None:
        reading = read("pa-cf-pro")
        assert reading["density"] == 1.25
        assert values(reading) == {
            "tensile_modulus": 10500,
            "tensile_strength": 110,
            "elongation_at_break": 0.98,
            "flexural_modulus": 4780,
            "impact_strength": 47,
            "impact_strength_notched": 5.46,
            "glass_transition": 68,
            # ">0,3".
            "water_absorption": None,
        }
        assert reading["specimen"] == {
            "process": "printed",
            "source_quote": "Test specimen printed: 1.75mm filament; v=50 mm/s",
        }

    def test_leaves_a_results_quality_grade_out(self) -> None:
        strength = read("pa-cf-pro")["measurements"][1]
        assert strength["source_quote"].endswith("MPa (N/mm²) 110")
        assert strength["plus_minus"] is None

    def test_keeps_the_result_along_the_piece_and_lists_those_at_an_angle(self) -> None:
        reading = read("pa-cf-pro")
        strength = reading["measurements"][1]
        assert (strength["direction"], strength["standard"]) == ("XY", "(0°), ISO 527-2 Typ 1A")
        repeated = [
            held["value"]
            for held in reading["held_back"]
            if held["property"] == "tensile_strength" and held["reason"].startswith("repeated")
        ]
        assert repeated == [85, 70]

    def test_says_how_the_starred_rows_pieces_were_kept(self) -> None:
        kept = {result["property"]: result["conditioning"] for result in read("pa-cf-pro")["measurements"]}
        assert kept["tensile_strength"] == "24h at 50% RH"
        assert kept["impact_strength"] is None

    def test_says_nothing_of_how_they_were_kept_where_its_note_does_not(self) -> None:
        reading = read("pa-cf-pro", ("conditioned 24h at 50% RF", "conditioned"))
        assert {result["conditioning"] for result in reading["measurements"]} == {None}

    def test_reads_thousands_written_with_a_dot(self) -> None:
        assert values(read("pa-esd"))["tensile_modulus"] == 12200

    def test_leaves_out_what_it_does_not_call_a_printed_specimens(self) -> None:
        reading = read("tpu-80a")
        assert values(reading) == {
            "tensile_modulus": 28,
            "tensile_strength": 6,
            # "< 250" and ">0,2".
            "elongation_at_break": None,
            "water_absorption": None,
        }
        held = {each["source_quote"]: each["reason"] for each in reading["held_back"]}
        assert held["Tensile strength DIN EN ISO 527 MPa (N/mm²) 32,68"] == BASE_MATERIAL
        assert held["Heat deflection temperature Fiberthree GmbH °C 100"] == BASE_MATERIAL

    def test_has_no_specimen_without_its_note(self) -> None:
        reading = read("pa-cf-pro", ("Test specimen printed:", "Test specimen:"))
        assert reading["specimen"] is None

    @pytest.mark.parametrize("name", ["pa-cf-pro", "pa-esd", "pp-gf25", "tpu-80a"])
    def test_passes_the_checks(self, name: str) -> None:
        assert check(record_of(read(name), "FiberThree"), fixture(f"fiberthree-{name}.txt")) == []

    def test_gives_its_settings(self) -> None:
        reading = read("pp-gf25")
        assert reading["nozzle"] == {"min": 230, "max": 230}
        assert reading["bed"] == {"min": 80, "max": 80}
        assert reading["fan"] == {"min": 50, "max": 100}
        assert reading["print_speed"] == {"min": 50, "max": 50}
        assert reading["min_nozzle"] == 0.4

    def test_gives_only_the_highest_of_a_setting_with_no_lowest(self) -> None:
        assert read("pa-cf-pro")["bed"] == {"min": None, "max": 80}
        esd = read("pa-esd")
        assert esd["chamber"] == {"min": None, "max": 60}
        assert esd["bed"] is None
        assert esd["min_nozzle"] is None

    @pytest.mark.parametrize("missing", ["technical datasheet", "www.fiberthree.com"])
    def test_is_not_another_template(self, missing: str) -> None:
        assert read_fiberthree(fixture("fiberthree-pa-esd.txt").replace(missing, "")) is None
