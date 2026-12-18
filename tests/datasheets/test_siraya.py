"""Siraya Tech's data sheets, web pages read as sheets."""

from dataclasses import replace

import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.page import page_text
from catalog.datasheets.pdf import fingerprint
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.siraya import FOAMED, _drying, _min_nozzle, _range, _said, _tables, read_siraya
from catalog.datasheets.record import Range, Reading
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target
from tests.helpers import FIXTURES, as_printed, made, record_of

NAMES = ["abs-gf", "abs-ht-hf", "pet-cf", "flex-tpu-85a", "flex-tpu-air", "roamr-80a"]


def page(name: str) -> bytes:
    return (FIXTURES / f"siraya-{name}.html").read_bytes()


def text(name: str) -> str:
    found = page_text(page(name))
    assert found is not None
    return found


def read(name: str) -> Reading:
    reading = read_siraya(text(name))
    assert reading is not None
    return reading


def directed(reading: Reading) -> dict[str, float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        f"{result['property']}:{result['direction']}": result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


def why(reading: Reading) -> dict[str | None, str]:
    return {held["source_quote"]: held["reason"] for held in reading["held_back"]}


def sheet(*lines: str) -> Reading:
    reading = read_siraya("\n".join(["Fibreheart Test TDS", *lines]))
    assert reading is not None
    return reading


class TestASirayaTechPage:
    def test_is_titled_by_its_product(self) -> None:
        assert [read(name)["title"] for name in NAMES] == [
            "Fibreheart ABS-GF",
            "Fibreheart ABS HT HF",
            "Siraya Tech Fibreheart PET-CF",
            "Siraya Tech Fibreheart Flex TPU 85A",
            "Siraya Tech Flex TPU Air",
            "Roamr TPU Air HR 80A",
        ]
        assert read("abs-gf")["version"] is None

    def test_labels_a_result_from_a_piece_printed_only_where_its_row_names_its_direction(self) -> None:
        reading = read("abs-gf")
        assert directed(reading) == {
            "tensile_strength:XY": 44,
            "elongation_at_break:XY": 3,
            "melting_temperature:None": 250,
        }
        assert reading["measurements"][0]["plus_minus"] == 3
        assert reading["measurements"][0]["source_quote"] == (
            "Tensile Stress at Break (MPa) | 44± 3.0 | ISO 527 | Tested on X/Y axis"
        )
        assert made(reading)["Bending Strength (MPa) | 66.4"] is None
        # Two loads' values in one cell, and a row without its unit.
        assert reading["unparsed"] == ["Glass Transition Temperature | 101", "HDT (°C) | 93°C / 97°C | Method A/B"]

    def test_reads_the_column_of_unannealed_pieces_and_labels_the_annealed(self) -> None:
        reading = read("pet-cf")
        assert directed(reading) == {
            "tensile_strength:XY": 74,
            "tensile_strength:Z": 35,
            "tensile_modulus:XY": 5950,
            "tensile_modulus:Z": 3400,
            "elongation_at_break:XY": 2.5,
            "elongation_at_break:Z": 1.15,
            "melting_temperature:None": 250,
            "water_absorption:None": 0.5,
        }
        held = made(reading)
        assert held["Tensile Stress at Break X-Y | 73 MPa | ASTM D638"] == "annealed"
        # "-" under the annealed is no value.
        assert not any(quote is not None and "Break Z" in quote for quote in held)
        assert held["HDT @ 1.80 MPa (°C) | 76.6 | Method A"] is None

    def test_leaves_out_a_foaming_filaments_value_per_temperature(self) -> None:
        reading = read("flex-tpu-air")
        assert directed(reading) == {"melt_flow_rate:None": 8}
        # The filament's own density, not the foamed print's.
        assert reading["density"] == 1.15
        assert why(reading)["Printed Part Density (g/cm³) | 0.88 | 0.7 | ISO 845"] == FOAMED
        assert set(why(reading).values()) == {FOAMED}
        roamr = read("roamr-80a")
        assert (directed(roamr), roamr["density"]) == ({"melt_flow_rate:None": 8}, 1.05)
        assert set(why(roamr).values()) == {FOAMED}

    def test_does_not_take_a_molded_look_for_molded_test_pieces(self) -> None:
        # "For a glossy, injection-molded look, parts can be briefly exposed to acetone vapor."
        reading = read("abs-ht-hf")
        assert made(reading)["Tensile Stress at Break (MPa) | 39 | ASTM D638"] is None
        assert reading["density"] == 1.05

    def test_gives_its_settings_from_its_table(self) -> None:
        reading = read("abs-ht-hf")
        assert reading["nozzle"] == {"min": 240, "max": 260}
        assert reading["bed"] == {"min": 100, "max": 110}
        assert reading["fan"] == {"min": 0, "max": 30}
        assert reading["print_speed"] == {"min": 30, "max": 200}
        assert reading["min_nozzle"] == 0.2
        # From the sentence "If your printer has a heated chamber, set it to 50-70°C."
        assert reading["chamber"] == {"min": 50, "max": 70}
        # "70-80°C for 4-6 hours" is not one temperature.
        assert reading["drying"] is None
        pet = read("pet-cf")
        # The table's 60-80°C, not the 70°C to 90°C its text recommends above it.
        assert pet["bed"] == {"min": 60, "max": 80}
        assert pet["fan"] == {"min": 0, "max": 0}
        assert pet["drying"] == {"temperature": 90, "hours": None}

    def test_gives_its_settings_from_its_sentences_where_it_has_no_table(self) -> None:
        reading = read("flex-tpu-85a")
        assert reading["nozzle"] == {"min": 200, "max": 225}
        assert reading["bed"] == {"min": 20, "max": 50}
        assert reading["print_speed"] == {"min": 30, "max": 90}
        assert reading["fan"] is None
        # "greater than 0.2mm" does not include it.
        assert reading["min_nozzle"] is None
        assert read("abs-gf")["bed"] == {"min": 100, "max": 110}

    @pytest.mark.parametrize("name", NAMES)
    def test_passes_every_check(self, name: str) -> None:
        assert check(record_of(read(name), "Siraya Tech"), text(name)) == []

    def test_is_not_a_page_without_a_table_of_properties_or_its_title(self) -> None:
        assert read_siraya("Fibreheart ABS-GF Filament TDS\nNozzle Temperature | 250°C") is None
        assert read_siraya("All our data sheets\nMechanical Properties | Value") is None


class TestTheTablesOfAPage:
    def test_end_where_a_line_is_no_row_or_another_header_starts(self) -> None:
        lines = [
            "Nozzle | 0.4mm",
            "Specifications | Data",
            "Color | Black",
            "Mechanical Properties | Value",
            "Elongation at Break (%) | 3",
            "3. Printing",
            "Bed Temperature | 80°C",
        ]
        assert _tables(lines) == [lines[1:3], lines[3:5]]

    def test_read_a_property_of_the_plastic_from_its_own_column_not_the_annealed(self) -> None:
        reading = sheet("Properties | Unannealed | Annealed | Method", "Density (g/cm³) | 1.24 | 1.27 | ISO 1183")
        assert reading["density"] == 1.24
        assert reading["measurements"] == []

    def test_give_a_row_shorter_than_its_header_as_it_stands(self) -> None:
        reading = sheet("Properties | Unannealed | Annealed | Method", "Melting Point (℃) | 220")
        assert directed(reading) == {"melting_temperature:None": 220}


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("250°C to 270°C", {"min": 250, "max": 270}),
        ("230°C - 270°C", {"min": 230, "max": 270}),
        ("Capable of 30 mm/s up to 300 mm/s", {"min": 30, "max": 300}),
        ("60-80°C to prevent warping", {"min": 60, "max": 80}),
        ("300°C", {"min": 300, "max": 300}),
        ("OFF", {"min": 0, "max": 0}),
        ("Off or run very low (10-20%)", {"min": 0, "max": 20}),
        ("Recommended", None),
    ],
)
def test_a_settings_range_however_it_is_written(written: str, expected: Range | None) -> None:
    assert _range(written) == expected


def test_a_setting_no_sentence_gives_is_none() -> None:
    assert _said("fan", ["Ensure the cooling fan is operational."]) is None
    assert _said("bed", ["A clean, level print bed is essential."]) is None


def test_the_smallest_nozzle_is_the_first_size_a_nozzles_row_gives() -> None:
    assert _min_nozzle([["Nozzle", "Hardened steel"], ["Nozzle Diameter", "0.4-1.0mm"]]) == 0.4
    assert _min_nozzle([["Nozzle", "≥ 0.2 mm (≥ 0.4mm is recommended for ease of use)"]]) == 0.2
    assert _min_nozzle([["Nozzle Material", "0.4mm"]]) is None


def test_the_drying_temperature_is_the_first_given_when_it_is_one_number() -> None:
    assert _drying(["Drying | Dry at 100°C for 4-6 hours"]) == {"temperature": 100, "hours": None}
    assert _drying(["dry at 50°C - 65°C for 4-6 hours", "anneal at 90°C for 4 hours"]) is None
    assert _drying(["Keep it dry."]) is None


class TestAPageReadAsASheet:
    TARGET = Target(
        "f", "Siraya Tech", "Flex TPU Air 85A", "TPU", "https://siraya.tech/pages/siraya-tech-flex-tpu-air-tds"
    )

    def test_is_taken_by_the_name_its_products_page_gives_it(self) -> None:
        data = page("flex-tpu-air")
        assert read_fetched(self.TARGET, READERS["Siraya Tech"], None, "2026-12-17", data) == (
            'the sheet is for "Siraya Tech Flex TPU Air"; held back'
        )
        named = replace(self.TARGET, named="Flex TPU Air 85A")
        record = read_fetched(named, READERS["Siraya Tech"], None, "2026-12-17", data)
        assert isinstance(record, dict)
        assert record["sheet"]["sha256"] == fingerprint(data)

    def test_is_unchanged_when_only_the_store_around_it_changed(self) -> None:
        data = page("flex-tpu-air")
        assert fingerprint(data.replace(b"over $99", b"over $49")) == fingerprint(data)
        assert fingerprint(data.replace(b"1.15", b"1.16")) != fingerprint(data)
