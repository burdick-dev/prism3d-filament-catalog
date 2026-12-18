import json

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.esun import read_esun
from catalog.datasheets.record import Reading
from tests.helpers import FIXTURES, as_printed, fixture, made, record_of, unprinted


def items(name: str) -> list[Item]:
    found: list[Item] = json.loads((FIXTURES / f"{name}.items.json").read_text(encoding="utf-8"))
    return found


def read(name: str) -> Reading:
    reading = read_esun(fixture(f"{name}.txt"), items(name))
    assert reading is not None
    return reading


PETG = read("esun-petg-basic")
METAL = read("esun-pla-metal")
ABS = read("esun-abs")


def directed(reading: Reading) -> dict[tuple[str, str | None], float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        (result["property"], result["direction"]): result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


class TestTheNewerTemplate:
    def test_names_its_product_and_version(self) -> None:
        assert (PETG["title"], PETG["version"]) == ("PETG-Basic", "JUL.2024 Version 1.0")

    def test_gives_the_recommended_settings(self) -> None:
        # "Nozzle Temperature 250℃" rather than "Extruder Temperature 250±5℃".
        assert PETG["nozzle"] == {"min": 250, "max": 250}
        assert PETG["bed"] == {"min": 70, "max": 70}
        assert PETG["fan"] == {"min": 100, "max": 100}
        assert PETG["print_speed"] == {"min": None, "max": 250}
        assert PETG["min_nozzle"] == 0.4
        assert PETG["drying"] == {"temperature": 60, "hours": None}
        assert PETG["density"] == 1.27

    def test_keeps_the_mechanical_tables_results_in_each_direction(self) -> None:
        assert directed(PETG) == {
            ("tensile_strength", "XY"): 68.41,
            ("tensile_strength", "Z"): 35.84,
            ("elongation_at_break", "XY"): 7.56,
            ("elongation_at_break", "Z"): 3.17,
            ("flexural_strength", "XY"): 100.2,
            ("flexural_strength", "Z"): 59.7,
            ("flexural_modulus", "XY"): 2636.66,
            ("flexural_modulus", "Z"): 2207.6,
            ("izod_impact_strength", "XY"): 2.28,
            ("izod_impact_strength", "Z"): 2.06,
        }
        assert PETG["measurements"][0]["source_quote"] == "Tensile Strength (X-Y) | GB/T 1040 | 68.41MPa"

    def test_quotes_the_sheet_saying_its_pieces_were_printed(self) -> None:
        specimen = PETG["specimen"]
        assert specimen is not None
        assert specimen["source_quote"].startswith("Test Conditions of Mechanical Properties;")
        assert "standard samples printed by eSUN" in specimen["source_quote"]
        assert specimen["source_quote"].endswith("*Based on Bambu P1S 0.4 mm nozzle and Orcaslicer 2.1.0 Beta.")

    def test_leaves_melt_flow_without_a_unit_and_the_thermal_tables_heat_distortion_with_two_values(self) -> None:
        assert PETG["excluded"] == []
        assert PETG["unparsed"] == [
            "Melt Flow Index | GB/T 3682 | 28 (250°C,2.16KG)",
            "Heat Distortion Temperature | GB/T 1634 | 73.8 | (xy轴) | /68.1 | (z轴) (0.45Mpa)",
        ]

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PETG, "eSUN 3D"), fixture("esun-petg-basic.txt")) == []


class TestPlaMetalsTemplate:
    def test_keeps_the_printing_performance_tables_results_in_each_direction(self) -> None:
        assert (METAL["title"], METAL["version"]) == ("PLA-Metal", "December 2026 Version 1.0")
        assert directed(METAL) == {
            ("melt_flow_rate", None): 5.7,
            ("tensile_strength", "XY"): 57,
            ("elongation_at_break", "XY"): 5.1,
            ("tensile_strength", "Z"): 30,
            ("elongation_at_break", "Z"): 2.9,
            ("flexural_strength", "XY"): 93,
            ("flexural_modulus", "XY"): 3240,
            ("flexural_strength", "Z"): 50,
            ("flexural_modulus", "Z"): 2679,
            ("izod_impact_strength", "XY"): 15.2,
            ("izod_impact_strength", "Z"): 2.1,
        }
        specimen = METAL["specimen"]
        assert specimen is not None
        assert "Wire performance is tested using eSUN's standard printed samples" in specimen["source_quote"]

    def test_labels_the_basic_tables_results_which_do_not_say_how_their_pieces_were_made(self) -> None:
        assert METAL["excluded"] == []
        assert unprinted(METAL) == {
            "tensile_strength": (60, None),
            "elongation_at_break": (5.2, None),
            "flexural_strength": (95, None),
            "flexural_modulus": (3422, None),
            "izod_impact_strength": (8.4, None),
        }

    def test_leaves_heat_distortion_without_its_load(self) -> None:
        assert METAL["unparsed"][-3:] == [
            "Heat distortion temperature | GB/T 1634 | 53°C",
            "Heat distortion temperature (XY axis) | GB/T 1634 | 53°C",
            "Heat distortion temperature (Z axis) | GB/T 1634 | 51°C",
        ]

    def test_lists_a_density_given_as_a_bound(self) -> None:
        assert METAL["density"] is None
        assert "Density | GB/T 1033 | <1.24 g/cm | ³" in METAL["unparsed"]

    def test_gives_the_settings_and_passes_the_checks(self) -> None:
        assert (METAL["nozzle"], METAL["bed"], METAL["fan"]) == (
            {"min": 200, "max": 220},
            {"min": 45, "max": 65},
            {"min": 100, "max": 100},
        )
        assert METAL["print_speed"] == {"min": None, "max": 250}
        assert check(record_of(METAL, "eSUN 3D"), fixture("esun-pla-metal.txt")) == []


class TestTheOlderTemplate:
    def test_rebuilds_the_table_its_text_reads_column_by_column(self) -> None:
        assert (ABS["title"], ABS["version"]) == ("ABS+", "Nov.2021 Version 4.0")
        assert ABS["density"] == 1.06
        assert "Tensile Strength | GB/T 1040 | 40 | MPa" in made(ABS)

    def test_labels_each_result_from_injection_moulded_pieces_moulded(self) -> None:
        assert ABS["specimen"] is None
        assert directed(ABS) == {}
        assert made(ABS) == {
            "Tensile Strength | GB/T 1040 | 40 | MPa": "moulded",
            "Elongation at Break | GB/T 1040 | 30 | %": "moulded",
            "Flexural Strength | GB/T 9341 | 68 | MPa": "moulded",
            "Flexural Modulus | GB/T 9341 | 1203 | MPa": "moulded",
            "IZOD Impact Strength | GB/T 1843 | 42 | kJ/m | 2": "moulded",
        }
        assert ABS["excluded"] == []
        # Without its load, its heat distortion is no one result.
        assert "Heat distortion Temperature | GB/T 1634 | 73 | °C" in ABS["unparsed"]

    def test_gives_the_recommended_settings_not_the_print_test_conditions(self) -> None:
        assert ABS["nozzle"] == {"min": 230, "max": 270}
        assert ABS["bed"] == {"min": 95, "max": 110}
        assert ABS["fan"] == {"min": 100, "max": 100}
        assert ABS["print_speed"] == {"min": 40, "max": 100}
        assert check(record_of(ABS, "eSUN 3D"), fixture("esun-abs.txt")) == []

    def test_a_printing_note_alone_does_not_make_the_pieces_printed(self) -> None:
        # The injection-moulded sheet's "Print test condition" list is not a statement that its pieces were printed.
        assert "Print test condition:" in fixture("esun-abs.txt").replace("：", ":")
        assert ABS["specimen"] is None


def test_a_setting_drawn_in_pieces_is_not_read() -> None:
    split: list[Item] = [
        {**item, "text": "230- 2"} if item["text"] == "230- 270℃" else item for item in items("esun-abs")
    ]
    split.append({"page": 2, "x": 380.0, "y": 696.3, "h": 14.0, "text": "70℃"})
    reading = read_esun(fixture("esun-abs.txt"), split)
    assert reading is not None
    assert reading["nozzle"] is None


def test_another_makers_sheet_is_not_esuns() -> None:
    assert read_esun(fixture("bambu-v3.txt"), []) is None
    assert read_esun(fixture("fiberlogy-abs.txt"), []) is None
