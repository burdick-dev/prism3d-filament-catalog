from catalog.datasheets.checks import check
from catalog.datasheets.readers.anycubic import read_anycubic
from tests.helpers import fixture, record_of, values

TEXT = fixture("anycubic-pla-high-speed.txt")


class TestAnAnycubicSheet:
    def test_is_titled_by_its_product_and_says_its_pieces_were_printed(self) -> None:
        reading = read_anycubic(TEXT)
        assert reading is not None
        assert (reading["title"], reading["version"]) == ("Anycubic PLA High Speed", "3.0")
        assert reading["specimen"] == {
            "process": "printed",
            "source_quote": "All data are based on printed test samples",
        }

    def test_keeps_every_result_with_the_direction_its_row_names(self) -> None:
        reading = read_anycubic(TEXT)
        assert reading is not None
        assert reading["density"] == 1.19
        found = [(each["property"], each["direction"], each["value"]) for each in reading["measurements"]]
        assert found == [
            ("melt_flow_rate", None, 13.2),
            ("tensile_strength", "XY", 45),
            ("tensile_strength", "Z", 22.1),
            ("tensile_modulus", "XY", 2750),
            ("elongation_at_break", "XY", 9),
            ("flexural_strength", "XY", 82),
            ("flexural_modulus", "XY", 3905),
            ("izod_impact_strength", "XY", 21),
            ("glass_transition", None, 55.1),
            ("melting_temperature", None, 157),
            ("crystallization_temperature", None, 109),
            ("vicat_softening", None, 54.1),
            ("heat_deflection_045", None, 52),
        ]
        assert reading["measurements"][1]["source_quote"] == "Tensile Strength / MPa (X-Y) ISO 527 MPa 45±5"
        assert (reading["unparsed"], reading["excluded"]) == ([], [])
        assert check(record_of(reading, "Anycubic"), TEXT) == []

    def test_gives_one_print_speed_for_all_its_nozzle_temperatures(self) -> None:
        reading = read_anycubic(TEXT)
        assert reading is not None
        assert reading["nozzle"] == {"min": 190, "max": 260}
        assert reading["bed"] == {"min": 55, "max": 65}
        assert reading["fan"] == {"min": 100, "max": 100}
        assert reading["print_speed"] == {"min": 50, "max": 600}
        assert reading["drying"] is None

    def test_gives_the_print_speed_on_its_own_line(self) -> None:
        reading = read_anycubic(TEXT.replace("Printing Speed\n", "Printing Speed 50-200mm/s\n"))
        assert reading is not None
        assert reading["print_speed"] == {"min": 50, "max": 200}

    def test_keeps_no_heat_deflection_without_its_word_that_its_pieces_were_printed(self) -> None:
        reading = read_anycubic(TEXT.replace("printed test samples", "test samples"))
        assert reading is not None
        assert reading["specimen"] is None
        assert "heat_deflection_045" not in values(reading)
        assert values(reading)["tensile_modulus"] == 2750


def test_another_makers_sheet_is_not_read() -> None:
    assert read_anycubic("") is None
    assert read_anycubic(fixture("siddament-petg.txt")) is None
    assert read_anycubic("Version: 3.0\nProduct Name:") is None
