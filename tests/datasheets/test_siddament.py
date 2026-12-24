import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.readers.siddament import _drying, read_siddament
from catalog.datasheets.record import Drying, Reading
from tests.helpers import as_printed, fixture, record_of, unprinted, values

HEADER = "PROPERTY XY Z UNIT M E T H O D"


def read(name: str, *replaced: tuple[str, str]) -> Reading:
    text = fixture(f"siddament-{name}.txt")
    for old, new in replaced:
        assert old in text
        text = text.replace(old, new)
    reading = read_siddament(text)
    assert reading is not None
    return reading


def directed(reading: Reading) -> dict[str, float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        f"{result['property']}:{result['direction']}": result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


@pytest.mark.parametrize("name", ["petg", "v2-petg", "v2-pctg-rev2", "v2-tpu-85a-rev2", "asa-cf-n3d", "matte-pla-2025"])
def test_every_value_a_sheet_gives_passes_the_checks(name: str) -> None:
    assert check(record_of(read(name), "Siddament"), fixture(f"siddament-{name}.txt")) == []


class TestASheetOfTheFirstRange:
    def test_labels_its_moulded_pieces_results_moulded(self) -> None:
        reading = read("petg")
        assert (reading["title"], reading["version"], reading["density"]) == ("PETG", None, 1.23)
        # Its water absorption is a bound, "<0.4".
        assert values(reading) == {"water_absorption": None}
        held = unprinted(reading)
        assert held["tensile_strength"] == (55, "moulded")
        assert {made for _, made in held.values()} == {"moulded"}

    def test_gives_its_settings(self) -> None:
        reading = read("petg")
        assert reading["nozzle"] == {"min": 240, "max": 260}
        assert reading["bed"] == {"min": 70, "max": 70}
        assert reading["fan"] == {"min": 50, "max": 100}
        assert reading["print_speed"] == {"min": 50, "max": 200}
        assert reading["min_nozzle"] == 0.2
        assert reading["drying"] == {"temperature": 50, "hours": None}


class TestAV2Sheet:
    def test_keeps_the_results_whose_rows_name_their_direction(self) -> None:
        reading = read("v2-petg")
        assert (reading["title"], reading["version"], reading["specimen"]) == ("PETG+", "V1.0", None)
        assert directed(reading) == {
            "melt_flow_rate:None": 12,
            "tensile_strength:XY": 34,
            "tensile_strength:Z": 20,
            "elongation_at_break:XY": 10.5,
            "elongation_at_break:Z": 4.5,
            "flexural_strength:XY": 60,
            "flexural_strength:Z": 30,
            "flexural_modulus:XY": 2400,
            "flexural_modulus:Z": 1450,
            "impact_strength:XY": 30,
            "impact_strength:Z": 5,
            # "220-245 °C".
            "melting_temperature:None": None,
        }
        assert reading["nozzle"] == {"min": 230, "max": 250}
        assert reading["bed"] == {"min": 60, "max": 80}
        assert reading["drying"] is None


class TestAV2SheetsSecondRevision:
    def test_keeps_each_columns_result_quoted_with_the_header_that_names_it(self) -> None:
        reading = read("v2-pctg-rev2")
        assert (reading["title"], reading["version"]) == ("PCTG", "Rev 2 (2 Dec 2026)")
        assert directed(reading) == {
            "melt_flow_rate:None": 15,
            "tensile_strength:XY": 45.5,
            "tensile_strength:Z": 21,
            "elongation_at_break:XY": 8.5,
            "elongation_at_break:Z": 4.5,
            "flexural_strength:XY": 73,
            "flexural_strength:Z": 46.5,
            "flexural_modulus:XY": 1850,
            "flexural_modulus:Z": 1550,
            "impact_strength:XY": 36,
            "impact_strength:Z": 4.5,
        }
        assert reading["measurements"][1]["source_quote"] == (
            f"{HEADER} | Tensile strength 45.5 ± 2 21 ± 2 MPa GB/T 1040"
        )
        assert reading["specimen"] == {
            "process": "printed",
            "source_quote": "XY: printed flat on the bed. Z: tested across the layers.",
        }
        assert reading["nozzle"] == {"min": 245, "max": 270}
        assert reading["bed"] == {"min": 60, "max": 80}

    def test_passes_over_a_column_with_a_dash(self) -> None:
        reading = read("v2-tpu-85a-rev2")
        assert reading["density"] == 1.12
        assert directed(reading) == {
            "glass_transition:None": -40,
            "tensile_strength:XY": 5,
            "elongation_at_break:XY": 530,
        }
        assert reading["unparsed"] == []

    def test_lists_a_row_it_cannot_read_exactly(self) -> None:
        tensile = "Tensile strength 5 ± 3 — MPa GB/T 1040"
        for row in ("Tensile strength 5 ± 3 MPa GB/T 1040", "Tensile strength 5 ± 3 4 ± 2 GB/T 1040"):
            reading = read("v2-tpu-85a-rev2", (tensile, row))
            assert reading["unparsed"] == [f"{HEADER} | {row}"]
            assert "tensile_strength" not in values(reading)

    def test_without_its_number_or_its_table_is_not_read(self) -> None:
        text = fixture("siddament-v2-tpu-85a-rev2.txt")
        assert read_siddament(text.replace("SD-V2-", "SD-")) is None
        assert read_siddament(text.replace("PROPERTY VALUE", "PROPERTY")) is None


class TestThePlainSheetOf2025:
    def test_keeps_its_results_as_from_pieces_it_does_not_say_were_printed(self) -> None:
        reading = read("matte-pla-2025")
        assert (reading["title"], reading["version"], reading["density"]) == ("PLA Matte", None, 1.24)
        assert unprinted(reading) == {
            "tensile_strength": (50.5, None),
            "elongation_at_break": (9.6, None),
            "flexural_modulus": (2234, None),
            "flexural_strength": (61, None),
            "impact_strength_notched": (4.9, None),
        }

    def test_joins_a_row_whose_label_is_wrapped(self) -> None:
        reading = read("matte-pla-2025")
        assert reading["measurements"][0]["source_quote"] == "Water Absorption (23°C/24h) ISO 62 % <0.3"
        # Its heat deflection gives no load.
        assert reading["unparsed"] == ["Heat Deflection Temperature ISO 75 °C 53"]

    def test_lists_a_row_without_its_result(self) -> None:
        reading = read("matte-pla-2025", ("ISO 75 °C 53", "ISO 75 °C"))
        assert reading["unparsed"] == ["Heat Deflection Temperature ISO 75 °C"]

    def test_gives_its_settings(self) -> None:
        reading = read("matte-pla-2025")
        assert reading["nozzle"] == {"min": 200, "max": 230}
        assert reading["bed"] == {"min": 60, "max": 60}
        assert reading["fan"] == {"min": 50, "max": 100}
        assert reading["print_speed"] == {"min": 50, "max": 200}
        assert reading["min_nozzle"] == 0.2
        assert reading["drying"] == {"temperature": 50, "hours": None}

    def test_without_its_table_is_not_read(self) -> None:
        text = fixture("siddament-matte-pla-2025.txt")
        assert read_siddament(text.replace("Property Test Method", "Property")) is None


class TestTheNature3dSheet:
    def test_keeps_heat_deflection_from_the_pieces_it_says_were_printed(self) -> None:
        reading = read("asa-cf-n3d")
        assert reading["title"] == "ASA-CF"
        assert reading["specimen"] is not None
        assert directed(reading)["heat_deflection_045:None"] == 88
        tensile = next(result for result in reading["measurements"] if result["property"] == "tensile_strength")
        assert (tensile["value"], tensile.get("low"), tensile.get("high"), tensile.get("made")) == (
            None,
            39,
            42,
            "printed",
        )
        # A filament records one density, so one given as a range is held back.
        assert reading["density"] is None
        assert reading["unparsed"] == ["Density ISO 1183 g/cm3 1.09~1.10"]

    def test_gives_the_settings_it_recommends(self) -> None:
        reading = read("asa-cf-n3d")
        assert reading["nozzle"] == {"min": 250, "max": 280}
        assert reading["bed"] == {"min": 100, "max": 120}
        assert reading["print_speed"] == {"min": 40, "max": 60}
        assert reading["drying"] == {"temperature": 80, "hours": 5}


@pytest.mark.parametrize(
    ("text", "drying"),
    [
        ("If damp, dry at 50°C for 2-4 hours.", {"temperature": 50, "hours": None}),
        ("Dry in a dryer at 80°C for at least 5 hours", {"temperature": 80, "hours": 5}),
        ("dry at 70-80°C for 4-6 hours", None),
    ],
)
def test_drying_is_kept_only_at_one_temperature(text: str, drying: Drying | None) -> None:
    assert _drying(text) == drying


def test_a_sheet_of_another_kind_is_not_read() -> None:
    assert read_siddament("") is None
    assert read_siddament(fixture("inslogic-tpu-90a.txt")) is None
    assert read_siddament("SIDDAMENT V2\nSafety Data Sheet\nPLA+") is None
    assert read_siddament("SIDDAMENT V2\nTechnical Data Sheet (TDS)\nPLA+ · V1.0") is None
