import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.extrudr import read_extrudr
from catalog.datasheets.record import Reading
from tests.helpers import fixture, made, record_of, unprinted, values


def read(name: str) -> Reading:
    reading = read_extrudr(fixture(name))
    assert reading is not None
    return reading


PETG = read("extrudr-petg.txt")
#: Its print settings are drawn before its results.
ASA_GF = read("extrudr-durapro-asa-gf.txt")
FLEX = read("extrudr-flex-medium.txt")
#: Two pages, with the date and the company's line above the title.
PC_PBT = read("extrudr-durapro-pc-pbt.txt")
ABS = read("extrudr-durapro-abs.txt")


class TestWhatTheSheetIs:
    def test_names_its_product_and_its_date(self) -> None:
        assert [(each["title"], each["version"]) for each in (PETG, ASA_GF, FLEX, PC_PBT, ABS)] == [
            ("PETG", "20. 06. 2024"),
            ("DURAPRO ASA GF", "28. 10. 2025"),
            ("FLEX MEDIUM", "19. 06. 2026"),
            ("DURAPRO PC/PBT", "03.11.2026"),
            ("DURAPRO ABS", "19. 06. 2024"),
        ]

    @pytest.mark.parametrize("missing", ["TECHNICAL DATA SHEET", "TEST METHOD UNIT VALUE", "PRINT SETTINGS"])
    def test_a_sheet_without_one_of_the_templates_headings_is_not_read(self, missing: str) -> None:
        assert read_extrudr(fixture("extrudr-petg.txt").replace(missing, "")) is None

    def test_a_text_that_ends_at_its_heading_is_not_read(self) -> None:
        assert read_extrudr("TEST METHOD UNIT VALUE\nPRINT SETTINGS\nTECHNICAL DATA SHEET") is None


class TestItsPrintSettings:
    def test_ranges(self) -> None:
        assert PETG["nozzle"] == {"min": 210, "max": 230}
        assert PETG["bed"] == {"min": 60, "max": 90}
        assert PETG["fan"] == {"min": 20, "max": 50}
        # Not the "Speed" of "Max. Volumetric Speed", which wraps onto a line of its own.
        assert PETG["print_speed"] == {"min": 20, "max": 200}

    def test_a_speed_that_is_only_a_limit_has_no_lowest(self) -> None:
        assert ASA_GF["print_speed"] == {"min": None, "max": 180}
        assert PC_PBT["print_speed"] == {"min": None, "max": 280}
        maximum = read_extrudr(fixture("extrudr-petg.txt").replace("Speed 20-200mm/s", "Speed max. 150 mm/s"))
        assert maximum is not None
        assert maximum["print_speed"] == {"min": None, "max": 150}

    def test_settings_drawn_before_the_results(self) -> None:
        assert ASA_GF["nozzle"] == {"min": 230, "max": 270}
        assert ASA_GF["bed"] == {"min": 110, "max": 110}
        assert ASA_GF["density"] == 1.18

    def test_the_bed_called_a_build_plate(self) -> None:
        assert PC_PBT["bed"] == {"min": 110, "max": 110}

    def test_drying_keeps_the_temperature_but_not_a_range_of_hours(self) -> None:
        assert PC_PBT["drying"] == {"temperature": 65, "hours": None}
        assert PETG["drying"] is None


class TestItsResults:
    def test_labels_how_the_pieces_of_each_result_were_made_as_the_sheet_says(self) -> None:
        # No sheet says its pieces were printed, and the PC/PBT sheet says they were molded.
        assert PETG["density"] == 1.29
        # Its melting temperature is a range, "180-200".
        assert values(PETG) == {"melting_temperature": None, "melt_flow_rate": 6}
        assert PC_PBT["density"] == 1.2
        assert values(PC_PBT) == {"water_absorption": 0.5}
        assert made(PETG)["Flexural strength ISO 178 MPa 68"] is None
        assert set(made(PC_PBT).values()) == {"moulded"}
        assert unprinted(PC_PBT)["heat_deflection_18"] == (85, "moulded")
        assert PETG["excluded"] == []
        # An impact strength below freezing is not the one at room temperature.
        assert PC_PBT["excluded"] == ["Charpy notched (-30°C) ISO 179-1eA kJ/m² 40"]
        assert PETG["specimen"] is None

    def test_elongation_at_break_is_not_the_one_at_strength(self) -> None:
        # The sheet's row above it is "Elongation at strength ISO 527 % 4".
        breaks = [each for each in PETG["measurements"] if each["property"] == "elongation_at_break"]
        assert [(each["value"], each["source_quote"]) for each in breaks] == [
            (28, "Nominal elongation at break ISO 527-2 % 28")
        ]

    def test_reads_a_degree_sign_typed_as_a_letter(self) -> None:
        assert values(FLEX)["glass_transition"] == -30

    @pytest.mark.parametrize(
        ("name", "reading"),
        [
            ("extrudr-petg.txt", PETG),
            ("extrudr-durapro-asa-gf.txt", ASA_GF),
            ("extrudr-flex-medium.txt", FLEX),
            ("extrudr-durapro-pc-pbt.txt", PC_PBT),
        ],
    )
    def test_passes_the_checks_against_its_own_text(self, name: str, reading: Reading) -> None:
        assert check(record_of(reading, "extrudr"), fixture(name)) == []

    def test_a_melt_flow_rate_in_a_densitys_unit_fails_its_check(self) -> None:
        problems = check(record_of(ABS, "extrudr"), fixture("extrudr-durapro-abs.txt"))
        assert len(problems) == 1
        assert "g/cm³" in str(problems[0])
