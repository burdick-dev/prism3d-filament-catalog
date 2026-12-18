from catalog.datasheets.checks import check
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.sunlu import read_sunlu
from catalog.datasheets.record import Reading
from tests.helpers import as_printed, fixture, made, record_of


def read(name: str) -> Reading:
    reading = read_sunlu(fixture(name))
    assert reading is not None
    return reading


def by_direction(reading: Reading) -> dict[str, float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and, when the row gives
    one, its direction."""
    return {
        result["property"] + ("" if result["direction"] is None else f" {result['direction']}"): result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


GLOW = read("sunlu-pla-glow.txt")
PETG = read("sunlu-petg-glow.txt")
PETG_2 = read("sunlu-petg-2.txt")
ABS_FR = read("sunlu-abs-fr.txt")


class TestASunluSheetInEnglish:
    def test_names_its_product_and_version(self) -> None:
        assert GLOW["title"] == "PLA Glow In The Dark"
        assert GLOW["version"] == "A/1"

    def test_quotes_note_1_which_says_how_its_pieces_were_printed(self) -> None:
        specimen = GLOW["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "[1] Test specimens were printed at a printing speed of 160-260 mm/s and a printing temperature of "
            "220 °C. Infill: 100%, with a 90° raster orientation."
        )

    def test_reads_every_result_with_the_direction_its_row_gives(self) -> None:
        assert GLOW["density"] == 1.23
        assert by_direction(GLOW) == {
            "tensile_strength XY": 40,
            "elongation_at_break XY": 10,
            "flexural_strength XY": 65,
            "flexural_modulus XY": 2300,
            # "(X-Y) Izod Impact Strength of Notched" / "Specimen" / "ISO 180 23℃ KJ/m2 5±3"
            "izod_impact_strength_notched XY": 5,
            "izod_impact_strength Z": 4.5,
            "heat_deflection_045 XY": 55,
            "glass_transition": 63,
            "melting_temperature": 164,
            "vicat_softening": 54,
            # After "101 ×10" "-6", which belongs to the row above it.
            "melt_flow_rate": 6.9,
        }
        assert GLOW["unparsed"] == []
        assert GLOW["excluded"] == []

    def test_reads_the_nozzle_and_speed_from_every_line_of_the_nozzle_table(self) -> None:
        # "200-210 50-100" and "210-240 100-200".
        assert GLOW["nozzle"] == {"min": 200, "max": 240}
        assert GLOW["print_speed"] == {"min": 50, "max": 200}
        assert GLOW["bed"] == {"min": 50, "max": 60}
        assert GLOW["drying"] == {"temperature": 50, "hours": None}

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(GLOW, "SUNLU"), fixture("sunlu-pla-glow.txt")) == []


class TestASunluSheetWhoseTableRunsOntoPageTwo:
    def test_reads_the_rows_below_the_print_settings(self) -> None:
        # "Density ISO 1183 23℃ g/cm3 1.27" follows the settings and "TENSILE TESTING SPECIMEN".
        assert PETG["density"] == 1.27
        assert PETG["unparsed"] == []

    def test_reads_a_speed_given_only_as_its_highest(self) -> None:
        # "240-260 ≤300".
        assert PETG["nozzle"] == {"min": 240, "max": 260}
        assert PETG["print_speed"] == {"min": None, "max": 300}

    def test_leaves_out_a_drying_temperature_given_as_a_range(self) -> None:
        # "Drying Temp. 60-65℃": the record holds one temperature.
        assert PETG["drying"] is None

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PETG, "SUNLU"), fixture("sunlu-petg-glow.txt")) == []

    def test_keeps_a_label_wrapped_before_the_method_below_the_settings(self) -> None:
        izod = "(Z-X) Izod Impact Strength of Unnotched\nSpecimen\nISO 180 23℃ KJ/m2 5.0±5\n"
        sheet = fixture("sunlu-petg-glow.txt").replace(izod, "")
        sheet = sheet.replace("TENSILE TESTING SPECIMEN\n", f"TENSILE TESTING SPECIMEN\n{izod}")
        assert sheet.index(izod) > sheet.index("Recommended Printing Parameters")
        reading = read_sunlu(sheet)
        assert reading is not None
        assert by_direction(reading) == by_direction(PETG)
        assert (reading["density"], reading["nozzle"], reading["unparsed"]) == (1.27, PETG["nozzle"], [])
        assert check(record_of(reading, "SUNLU"), sheet) == []


class TestASunluSheetInChineseAndEnglish:
    def test_names_its_product_and_version(self) -> None:
        assert PETG_2["title"] == "PETG 2.0"
        assert PETG_2["version"] == "A/0"

    def test_takes_the_chinese_note_1_as_saying_its_pieces_were_printed(self) -> None:
        specimen = PETG_2["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == "[1] 测试样条打印速度 45 mm/s,打印温度 255 °C。填充 100%,走线方式为 90 度。"

    def test_reads_each_direction_of_a_table_with_rows_for_both(self) -> None:
        assert PETG_2["density"] == 1.22
        assert by_direction(PETG_2) == {
            "tensile_modulus XY": 500,
            "tensile_modulus Z": 300,
            "tensile_strength XY": 43,
            "tensile_strength Z": 20,
            "elongation_at_break XY": 12,
            "elongation_at_break Z": 8,
            "flexural_modulus XY": 1900,
            "flexural_modulus Z": 1650,
            "flexural_strength XY": 70,
            "flexural_strength Z": 35,
            "izod_impact_strength XY": 38,
            "izod_impact_strength Z": 4.5,
            "izod_impact_strength_notched XY": 4,
            "heat_deflection_045 XY": 71,
            "glass_transition": 83,
            "melt_flow_rate": 3.42,
        }
        assert PETG_2["unparsed"] == []

    def test_names_a_product_whose_name_the_sheet_breaks_around_chinese(self) -> None:
        # "Product Name:", "ABS", "阻燃" (flame retardant), "(ABS-FR)".
        assert ABS_FR["title"] == "ABS (ABS-FR)"
        assert check(record_of(ABS_FR, "SUNLU"), fixture("sunlu-abs-fr.txt")) == []

    def test_reads_the_settings_beside_their_chinese_names(self) -> None:
        assert PETG_2["nozzle"] == {"min": 230, "max": 270}
        assert PETG_2["print_speed"] == {"min": 50, "max": 200}
        assert PETG_2["bed"] == {"min": 70, "max": 80}
        assert PETG_2["drying"] == {"temperature": 65, "hours": None}

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PETG_2, "SUNLU"), fixture("sunlu-petg-2.txt")) == []


class TestASunluSheetWithoutNote1:
    def test_labels_printed_only_results_naming_a_direction(self) -> None:
        sheet = fixture("sunlu-pla-glow.txt").replace("[1] Test specimens were printed", "[1] Test specimens were")
        reading = read_sunlu(sheet)
        assert reading is not None
        assert reading["specimen"] is None
        assert reading["density"] == 1.23
        assert by_direction(reading)["tensile_strength XY"] == 40
        assert made(reading) == {"Vicat Softening Temp. ISO 306 5kg, 50°C/h °C 54": None}
        assert reading["excluded"] == []
        assert check(record_of(reading, "SUNLU"), sheet) == []


def test_reads_a_nozzle_whose_speed_is_left_empty() -> None:
    # PCL's sheet: "75-85℃ /". The checks, not the reader, hold back a nozzle that low.
    sheet = fixture("sunlu-pla-glow.txt").replace("200-210 50-100\n210-240 100-200", "75-85℃ /")
    reading = read_sunlu(sheet)
    assert reading is not None
    assert reading["nozzle"] == {"min": 75, "max": 85}
    assert reading["print_speed"] is None


def test_a_result_given_as_a_range_is_read_as_its_ends_not_its_standards_number() -> None:
    sheet = fixture("sunlu-pla-glow.txt").replace("℃ 164", "℃ 160-215")
    reading = read_sunlu(sheet)
    assert reading is not None
    (melting,) = [result for result in reading["measurements"] if result["property"] == "melting_temperature"]
    assert (melting["value"], melting.get("low"), melting.get("high")) == (None, 160, 215)
    assert melting["standard"] == "ISO 11357-3 10 °C/min"
    assert reading["unparsed"] == []


def test_another_makers_sheet_is_not_sunlus() -> None:
    assert read_sunlu(fixture("fiberlogy-abs.txt")) is None
    assert read_sunlu(fixture("3dxtech-abs-cf.txt")) is None
    assert read_sunlu(fixture("bambu-v3.txt")) is None


def test_jayos_sheets_are_sunlus() -> None:
    text = fixture("jayo-pla-plus-2.txt")
    reading = READERS["JAYO"](text, [])
    assert isinstance(reading, dict)
    assert (reading["title"], reading["density"]) == ("PLA+2.0", 1.21)
    assert (reading["measurements"][0]["property"], reading["measurements"][0]["value"]) == ("tensile_strength", 46)
    assert reading["nozzle"] == {"min": 205, "max": 245}
    assert reading["drying"] == {"temperature": 50, "hours": None}
    assert check(record_of(reading, "JAYO"), text) == []
