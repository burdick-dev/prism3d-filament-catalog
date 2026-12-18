import json

import pytest

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.spectrum import (
    Row,
    _add_specimen,
    _footnotes,
    _keep_exact,
    _lines,
    _rows,
    _take_row,
    _take_settings,
    read_spectrum,
    read_the_filament,
)
from catalog.datasheets.record import Reading
from catalog.datasheets.record import reading as empty_reading
from catalog.datasheets.results import NOT_EXACT
from tests.helpers import fixture, made, record_of, values

TOP = "TECHNICAL DATA SHEET\nPLA Test\nwww.spectrumfilaments.com Preparation date: 01-10-2023"


def items_of(name: str) -> list[Item]:
    items: list[Item] = json.loads(fixture(f"{name}.items.json"))
    return items


def read(name: str) -> Reading:
    reading = read_spectrum(fixture(f"{name}.txt"), items_of(name))
    assert reading is not None
    return reading


def item(x: float, y: float, text: str, height: float = 11.2) -> Item:
    return {"page": 1, "x": x, "y": y, "h": height, "text": text}


def drawn(rows: list[list[str]]) -> list[Item]:
    """Rows of cells as a page draws them, from the top, those starting with a star in small type."""
    return [
        item(26 + 130 * column, 710 - 18 * line, cell, 7.5 if cells[0].startswith("*") else 11.2)
        for line, cells in enumerate(rows)
        for column, cell in enumerate(cells)
    ]


def sheet(results: list[list[str]], settings: list[list[str]]) -> Reading:
    """A sheet of these rows of cells."""
    rows = [["MATERIAL PROPERTIES"], *results, ["GUIDELINE FOR PRINT SETTINGS*"], *settings]
    reading = read_spectrum(TOP, drawn(rows))
    assert reading is not None
    return reading


def why(reading: Reading) -> dict[str | None, str]:
    return {held["source_quote"]: held["reason"] for held in reading["held_back"]}


TOUGH = read("spectrum-pla-tough")
MATT = read("spectrum-pla-matt")
CARBON = read("spectrum-pla-carbon")
HURACAN = read("spectrum-huracan-pla")
#: Two pages, with no disclaimer on the first, and footnotes of one to four stars.
PETG_V0 = read("spectrum-petg-fr-v0")
PA6_CF = read("spectrum-pa6-cf15")
PPS = read("spectrum-pps-am230")
PETG_FAST = read("spectrum-petg-premium-high-speed")


class TestWhatTheSheetIs:
    def test_names_its_product_and_its_date(self) -> None:
        assert (TOUGH["title"], TOUGH["version"]) == ("PLA Tough", "06-04-2022")
        assert (PETG_V0["title"], PETG_V0["version"]) == ("PET-G FR V0", "06-04-2022")

    @pytest.mark.parametrize("missing", ["TECHNICAL DATA SHEET", "spectrumfilaments.com"])
    def test_a_text_without_the_templates_marks_is_not_read(self, missing: str) -> None:
        text = fixture("spectrum-pla-tough.txt").replace(missing, "")
        assert read_spectrum(text, items_of("spectrum-pla-tough")) is None

    @pytest.mark.parametrize("missing", ["MATERIAL PROPERTIES", "GUIDELINE FOR PRINT SETTINGS*"])
    def test_a_page_without_its_headings_is_not_read(self, missing: str) -> None:
        items = [item for item in items_of("spectrum-pla-tough") if item["text"] != missing]
        assert read_spectrum(fixture("spectrum-pla-tough.txt"), items) is None

    def test_a_sheet_without_a_date_has_no_version(self) -> None:
        text = fixture("spectrum-pla-tough.txt").replace("Preparation date", "")
        reading = read_spectrum(text, items_of("spectrum-pla-tough"))
        assert reading is not None
        assert reading["version"] is None


class TestItsPrintSettings:
    def test_ranges(self) -> None:
        assert TOUGH["nozzle"] == {"min": 190, "max": 230}
        assert TOUGH["bed"] == {"min": 0, "max": 45}
        assert TOUGH["print_speed"] == {"min": 40, "max": 130}
        # "YES (up to 100%)".
        assert TOUGH["fan"] == {"min": None, "max": 100}
        assert TOUGH["chamber"] is None
        assert TOUGH["drying"] is None
        assert TOUGH["min_nozzle"] is None

    def test_one_range_over_standard_and_high_speed(self) -> None:
        assert PETG_FAST["nozzle"] == {"min": 240, "max": 270}

    def test_a_bound_in_either_speeds_range_leaves_that_end_open(self) -> None:
        reading = sheet([], [["Nozzle temperature", "200-220°C"], ["Nozzle temperature - high speed", "> 230°C"]])
        assert reading["nozzle"] == {"min": 200, "max": None}

    def test_up_to_in_polish(self) -> None:
        assert sheet([], [["Active cooling fan", "do 100%"]])["fan"] == {"min": None, "max": 100}

    def test_the_smallest_nozzle_a_heated_chamber_and_the_drying_footnote(self) -> None:
        assert PA6_CF["min_nozzle"] == 0.5
        # "at least 12h at 80 using": the sheet leaves out its °C.
        assert PA6_CF["drying"] == {"temperature": 80, "hours": 12}
        assert PPS["drying"] == {"temperature": 90, "hours": 3}
        assert PPS["chamber"] == {"min": 60, "max": 80}


class TestItsResults:
    def test_the_plastics_own_properties(self) -> None:
        assert TOUGH["density"] == 1.2
        # Its glass transition is a range, "55-60°C".
        assert values(HURACAN) == {"melt_flow_rate": 15, "glass_transition": None}
        glass = next(each for each in PETG_FAST["measurements"] if each["property"] == "glass_transition")
        assert glass["standard"] == "D3418"

    def test_a_density_whose_power_is_a_raised_digit_of_its_own(self) -> None:
        assert CARBON["density"] == 1.3

    def test_a_range_or_a_bound_is_read_as_its_ends(self) -> None:
        ends = {
            each["source_quote"]: (each["value"], each.get("low"), each.get("high"))
            for each in TOUGH["measurements"] + PA6_CF["measurements"]
        }
        assert ends["Glass Transition Temperature | 55-60°C | D3418"] == (None, 55, 60)
        assert ends["Water absorption, 23°C/24h | <0.3% | ISO 62"] == (None, None, 0.3)
        # Only a row whose cells it cannot tell apart is listed.
        assert set(why(TOUGH).values()) == {NOT_EXACT}
        assert TOUGH["unparsed"] == ["Heat Distortion Temperature | 55°C | E 2092 | 3D printed horizontal (XY axis)"]

    def test_a_footnote_no_row_points_to_speaks_of_the_whole_table(self) -> None:
        assert TOUGH["specimen"] == {
            "process": "printed",
            "source_quote": "3D printed horizontal (XY axis), at 100% infill",
        }
        assert values(TOUGH) == {
            "melt_flow_rate": 9.42,
            "tensile_strength": 53.2,
            # Not the 14,50% "at max. force".
            "elongation_at_break": 15,
            "tensile_modulus": 432.8,
            "flexural_modulus": 2493,
            # 2,09 J/cm2.
            "impact_strength": 20.9,
            # "55-60°C".
            "glass_transition": None,
        }
        assert [(each["property"], each["direction"]) for each in TOUGH["measurements"]][:2] == [
            ("melt_flow_rate", None),
            ("tensile_strength", "XY"),
        ]

    def test_only_the_rows_that_say_they_were_printed(self) -> None:
        assert values(MATT) == {
            "impact_strength": 14,
            "impact_strength_notched": 3.5,
            "elongation_at_break": 2.9,
            "tensile_strength": 30,
        }
        assert values(CARBON) == {"elongation_at_break": 0.5, "tensile_strength": 65}
        assert made(MATT)["Elastic modulus | 2750 MPa | ISO 527 (1)"] is None

    def test_a_row_under_a_label_of_its_own_is_quoted_with_it(self) -> None:
        assert MATT["measurements"][0]["source_quote"] == (
            "Charpy impact strength (sample 80x10x4 mm) | Unnotched, 3D printing | 14 kJ/m2 | ISO 179-1eU"
        )

    def test_the_specimen_is_each_rows_word_for_it(self) -> None:
        assert MATT["specimen"] is not None
        assert MATT["specimen"]["source_quote"].split("; ") == [
            "Unnotched, 3D printing",
            "Notched, 3D printing",
            "Tensile elongation at break (3D printing) *",
            "Tensile strength at break (3D printing) *",
        ]

    def test_annealed_by_its_label_its_footnote_or_its_headings(self) -> None:
        held = made(MATT)
        assert held["Heat Deflection Temperature | 0.45 MN/m2, annealed (4h @ 90°C) | 116°C | ISO 75"] == "annealed"
        assert held["VICAT softening point ** | 85°C | ISO 306"] == "annealed"
        assert made(HURACAN)["Tensile Strength | 42 MPa | D 638"] == "annealed"

    def test_injection_moulded_by_its_footnote(self) -> None:
        held = made(PETG_V0)
        assert held["Elastic modulus*** | 2350 MPa | ISO 527 (1)"] == "moulded"
        assert held["VICAT Softening point**** | 70°C | ISO 306"] == "moulded"
        assert values(PETG_V0) == {}
        assert PETG_V0["specimen"] is None

    def test_a_row_that_names_its_own_result_is_not_under_the_label_above(self) -> None:
        reading = sheet(
            [
                ["Heat Deflection Temperature"],
                ["0.45mn/m2", "70°C", "ISO 75"],
                ["Flammability 1.5mm", "HB", "UL94"],
                ["1.81mn/m2", "60°C", "ISO 75"],
            ],
            [],
        )
        assert made(reading) == {"Heat Deflection Temperature | 0.45mn/m2 | 70°C | ISO 75": None}
        assert reading["held_back"] == []

    def test_a_heading_ends_the_label_above(self) -> None:
        reading = sheet(
            [["Charpy impact strength"], ["Thermal Properties", "(dry)"], ["Notched @ 23°C", "4 kJ/m2"]], []
        )
        assert reading["held_back"] == []

    def test_a_property_the_row_gives_no_value_for_is_passed_over(self) -> None:
        assert sheet([["Melting temperature", "N/A"]], [])["held_back"] == []

    @pytest.mark.parametrize(
        ("name", "reading"),
        [
            ("spectrum-pla-tough", TOUGH),
            ("spectrum-pla-matt", MATT),
            ("spectrum-pla-carbon", CARBON),
            ("spectrum-huracan-pla", HURACAN),
            ("spectrum-petg-fr-v0", PETG_V0),
            ("spectrum-pa6-cf15", PA6_CF),
            ("spectrum-pps-am230", PPS),
            ("spectrum-petg-premium-high-speed", PETG_FAST),
        ],
    )
    def test_passes_every_check(self, name: str, reading: Reading) -> None:
        assert check(record_of(reading, "Spectrum"), fixture(f"{name}.txt")) == []


class TestItsParts:
    def test_lines_are_the_pieces_at_one_height_from_left_to_right(self) -> None:
        items = [
            item(215, 692.5, "1.30 g/cm"),
            item(26, 692, "Density"),
            item(246, 695, "3", 6.6),
            item(26, 674, "Mechanical Properties"),
            item(26, 475, "*speed 5mm/min", 7.5),
        ]
        assert _lines(items) == [["Density", "1.30 g/cm"], ["Mechanical Properties"]]
        assert _footnotes(items) == {"*": "speed 5mm/min"}

    def test_rows_carry_what_their_stars_and_their_headings_point_to(self) -> None:
        lines = [["Mechanical Properties*"], ["Charpy impact strength"], ["Notched**", "4 kJ/m2"]]
        assert _rows(lines, {"*": "dry", "**": "annealed", "***": "at 23°C"}) == [
            Row(
                ["Charpy impact strength", "Notched**", "4 kJ/m2"],
                ["Charpy impact strength Notched**", "dry", "annealed", "at 23°C"],
            )
        ]

    def test_take_row_keeps_labels_or_passes_over(self) -> None:
        read = empty_reading("PLA", None)
        seen: set[str] = set()
        _take_row(read, Row(["Tensile strength", "50 MPa"], ["Tensile strength"]), seen)
        _take_row(read, Row(["Flammability", "HB"], ["Flammability"]), seen)
        _take_row(read, Row(["Glass transition", "57°C"], ["Glass transition"]), seen)
        assert read["excluded"] == []
        assert made(read) == {"Tensile strength | 50 MPa": None}
        assert values(read) == {"glass_transition": 57}

    def test_keep_exact_adds_the_specimen_only_for_a_result_that_needs_it(self) -> None:
        read = empty_reading("PLA", None)
        _keep_exact(read, "Density | 1.24 g/cm3", ["3D printed"], set())
        assert (read["density"], read["specimen"]) == (1.24, None)
        _keep_exact(read, "Tensile strength | 50 MPa", ["3D printed"], set())
        assert read["specimen"] == {"process": "printed", "source_quote": "3D printed"}

    def test_add_specimen_adds_each_statement_once(self) -> None:
        read = empty_reading("PLA", None)
        _add_specimen(read, ["Tensile strength (3D printing)", "speed 5mm/min"])
        _add_specimen(read, ["Tensile strength (3D printing)"])
        _add_specimen(read, ["Elastic modulus 3D printing"])
        assert read["specimen"] is not None
        assert read["specimen"]["source_quote"] == "Tensile strength (3D printing); Elastic modulus 3D printing"

    def test_take_settings_by_either_templates_labels(self) -> None:
        read = empty_reading("PEBA", None)
        _take_settings(
            read,
            [
                item(26, 343, "Recommended printing speed"),
                item(246, 343, "15-70 mm/s"),
                item(26, 325, "Cooling"),
                item(247, 325, "up to 100%"),
                item(26, 235, "Surface finish"),
            ],
        )
        assert read["print_speed"] == {"min": 15, "max": 70}
        assert read["fan"] == {"min": None, "max": 100}


class TestASheetOfTheFilament:
    def test_keeps_what_does_not_depend_on_a_test_piece(self) -> None:
        text = fixture("the-filament-pla-cf.txt")
        reading = read_the_filament(text, items_of("the-filament-pla-cf"))
        assert reading is not None
        assert (reading["title"], reading["version"]) == ("THE FILAMENT PLA CF", "23-09-2024")
        assert reading["density"] == 1.25
        assert values(reading) == {"melt_flow_rate": 4, "glass_transition": 60}
        assert made(reading)["Tensile Strength at Yield | 57.5 MPa | ISO 527"] is None
        assert check(record_of(reading, "The Filament"), text) == []

    def test_gives_its_settings(self) -> None:
        reading = read_the_filament(fixture("the-filament-pla-cf.txt"), items_of("the-filament-pla-cf"))
        assert reading is not None
        assert reading["nozzle"] == {"min": 200, "max": 230}
        assert reading["bed"] == {"min": 35, "max": 45}
        assert reading["fan"] == {"min": None, "max": 100}

    def test_is_not_read_without_its_name_or_its_tables(self) -> None:
        text = fixture("the-filament-pla-cf.txt")
        assert read_the_filament(TOP, items_of("the-filament-pla-cf")) is None
        assert read_the_filament(text, []) is None
