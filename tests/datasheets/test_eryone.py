import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.eryone import TWO_CONDITIONS, read_eryone
from catalog.datasheets.record import Reading
from tests.helpers import as_printed, fixture, record_of, unprinted


def read(name: str) -> Reading:
    reading = read_eryone(fixture(name))
    assert reading is not None
    return reading


def results(reading: Reading) -> dict[str, float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        ":".join(filter(None, [result["property"], result["direction"]])): result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


#: Some of its values wrap onto a line of their own.
PLA = read("eryone-pla.txt")
#: Its title's letters are set apart, and its temperatures wrap.
ASA_HIGH_SPEED = read("eryone-asa-high-speed.txt")
#: It gives one elongation in MPa, and runs directions into their labels.
ASA_CF = read("eryone-asa-cf.txt")
#: Its description, above the tables, has a line starting "tensile strength".
ABS_PC = read("eryone-abs-pc.txt")
#: The older template, with injection moulded pieces.
ABS = read("eryone-abs.txt")


class TestWhatTheSheetIs:
    def test_names_its_product_and_version(self) -> None:
        assert [(each["title"], each["version"]) for each in (PLA, ASA_HIGH_SPEED, ABS_PC, ABS)] == [
            ("Standard PLA", "1.0"),
            ("Hyper-Speed ASA", "1.0"),
            ("Injection Alloy Filament", "1.0"),
            ("ABS", None),
        ]

    def test_another_makers_sheet_is_not_read(self) -> None:
        assert read_eryone(fixture("overture-abs.txt")) is None

    def test_a_text_that_ends_at_its_heading_is_not_read(self) -> None:
        assert read_eryone("version 1.0\nTechnical Data Sheet (TDS)") is None


class TestItsPrintSettings:
    def test_ranges(self) -> None:
        assert PLA["nozzle"] == {"min": 190, "max": 220}
        assert PLA["bed"] == {"min": 50, "max": 75}
        assert PLA["print_speed"] == {"min": 30, "max": 100}

    def test_a_value_on_the_line_below_its_label(self) -> None:
        assert ASA_HIGH_SPEED["nozzle"] == {"min": 230, "max": 260}
        assert ASA_HIGH_SPEED["bed"] == {"min": 75, "max": 90}

    def test_a_speed_that_is_only_a_limit_has_no_lowest(self) -> None:
        limited = read_eryone(fixture("eryone-pla.txt").replace("30-100mm/s", "≤300mm/s"))
        assert limited is not None
        assert limited["print_speed"] == {"min": None, "max": 300}

    def test_drying_only_at_one_temperature(self) -> None:
        assert ASA_CF["drying"] == {"temperature": 80, "hours": 4}
        # "65-75℃, 12h"
        assert PLA["drying"] is None

    def test_the_older_sheets_settings(self) -> None:
        assert ABS["nozzle"] == {"min": 230, "max": 270}
        # Not the 95 °C and 40 mm/s of "Print test condition", further down.
        assert ABS["bed"] == {"min": 95, "max": 110}
        assert ABS["print_speed"] == {"min": 40, "max": 100}
        assert ABS["fan"] == {"min": 100, "max": 100}


class TestItsResults:
    def test_keeps_results_from_printed_pieces_with_their_directions(self) -> None:
        assert PLA["density"] == 1.24
        assert results(PLA) == {
            "vicat_softening": 54,
            # On the line below its row.
            "glass_transition": 62,
            "tensile_strength:XY": 57.3,
            "tensile_modulus:XY": 1902.1,
            "elongation_at_break:XY": 2.2,
            "tensile_strength:Z": 28.4,
            "tensile_modulus:Z": 1823.9,
            "elongation_at_break:Z": 1.8,
            "flexural_strength": 91.1,
            "flexural_modulus": 3093.4,
            "impact_strength": 3.6,
        }

    def test_quotes_how_its_pieces_were_printed(self) -> None:
        assert PLA["specimen"] == {
            "process": "printed",
            "source_quote": "Note: All splines are printed under the following conditions: "
            "printing temperature=220 ° C, printing speed=80mm/s, base plate 60 ° C, "
            "filling=100%, nozzle diameter=0.4mm",
        }

    def test_holds_back_a_melt_index_at_either_of_two_conditions(self) -> None:
        held = [each for each in PLA["held_back"] if each["property"] == "melt_flow_rate"]
        assert [(each["value"], each["reason"]) for each in held] == [(14, TWO_CONDITIONS)]

    def test_keeps_a_melt_index_at_one_condition(self) -> None:
        one = read_eryone(fixture("eryone-pla.txt").replace("220 ° C, 10kg 240 ° C, 2.16 kg", "220℃ 2.16kg"))
        assert one is not None
        assert results(one)["melt_flow_rate"] == 14

    def test_holds_back_a_heat_deflection_at_either_of_two_loads(self) -> None:
        assert any(each["property"] == "heat_deflection" for each in PLA["held_back"])

    def test_reads_rows_only_from_its_tables(self) -> None:
        assert not any("approximately" in row for row in ABS_PC["unparsed"])
        assert results(ABS_PC)["tensile_strength:XY"] == 37.2

    def test_labels_the_results_of_injection_moulded_pieces_moulded(self) -> None:
        assert ABS["specimen"] is None
        assert ABS["density"] == 1.04
        assert results(ABS) == {}
        assert unprinted(ABS) == {
            "tensile_strength": (43, "moulded"),
            "elongation_at_break": (22, "moulded"),
            "flexural_strength": (66, "moulded"),
            "flexural_modulus": (1177, "moulded"),
            "izod_impact_strength": (29, "moulded"),
        }
        assert ABS["excluded"] == []

    @pytest.mark.parametrize(
        ("name", "reading"),
        [("eryone-pla.txt", PLA), ("eryone-asa-high-speed.txt", ASA_HIGH_SPEED), ("eryone-abs.txt", ABS)],
    )
    def test_passes_the_checks_against_its_own_text(self, name: str, reading: Reading) -> None:
        assert check(record_of(reading, "Eryone"), fixture(name)) == []

    def test_an_elongation_in_mpa_fails_its_check(self) -> None:
        problems = check(record_of(ASA_CF, "Eryone"), fixture("eryone-asa-cf.txt"))
        assert len(problems) == 1
        assert "elongation_at_break should be in %, not MPa" in str(problems[0])
