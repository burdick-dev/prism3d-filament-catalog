import json
from typing import ClassVar

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.polymaker import _widest, read_cospla, read_polymaker
from catalog.datasheets.readers.polymaker_layout import (
    _below,
    _body_under,
    _cells_by_row,
    _column_of,
    _end_of,
    _footnote_under,
    _is_annealed,
    _keeps,
    _product,
    _quote_column,
    _quoted_row,
    _rows_of,
    _rows_under,
    _starts_of,
    _tables,
    _title_of,
    read_polymaker_layout,
)
from catalog.datasheets.record import Reading
from catalog.datasheets.sheet import column_for
from catalog.datasheets.targets import Target, for_filament
from tests.helpers import FIXTURES, as_printed, fixture, made, record_of, unprinted, values


def read(name: str) -> Reading:
    reading = read_polymaker(fixture(name))
    assert reading is not None
    return reading


def by_direction(reading: Reading) -> dict[tuple[str, str | None], float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        (result["property"], result["direction"]): result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


def items(name: str) -> list[Item]:
    found: list[Item] = json.loads((FIXTURES / f"{name}.items.json").read_text(encoding="utf-8"))
    return found


def read_layout(name: str) -> Reading:
    reading = read_polymaker_layout(fixture(f"{name}.txt"), items(name))
    assert reading is not None
    return reading


PLA = read("polymaker-polylite-pla.txt")
COPA = read("polymaker-copa.txt")
ABS = read("polymaker-polylite-abs.txt")
PLA_PRO = read_layout("polymaker-pla-pro")
HT_PLA_PRO = read_layout("polymaker-ht-pla-pro")
ASA = read_layout("polymaker-asa")
PA6_CF20 = read_layout("fiberon-pa6-cf20")
PPS_GF20 = read_layout("fiberon-pps-gf20")
PET_CF17 = read_layout("fiberon-pet-cf17")


class TestAPolymakerDataSheet:
    def test_names_its_product_and_version(self) -> None:
        assert (PLA["title"], PLA["version"]) == ("PolyLite™ PLA", "V5.4")

    def test_gives_the_recommended_printing_conditions(self) -> None:
        assert PLA["nozzle"] == {"min": 190, "max": 230}
        assert PLA["bed"] == {"min": 25, "max": 60}
        assert PLA["print_speed"] == {"min": 50, "max": 200}
        assert PLA["drying"] == {"temperature": 55, "hours": 6}
        assert PLA["density"] == 1.17

    def test_keeps_x_y_and_z_apart_and_a_row_whose_method_and_value_wrap(self) -> None:
        assert by_direction(PLA) == {
            # "7-11 g/10min".
            ("melt_flow_rate", None): None,
            ("glass_transition", None): 61,
            ("melting_temperature", None): 150,
            ("crystallization_temperature", None): 114,
            ("vicat_softening", None): 63,
            ("heat_deflection_18", None): 58,
            ("heat_deflection_045", None): 60,
            ("tensile_modulus", "XY"): 3426.9,
            ("tensile_modulus", "Z"): 3064.9,
            ("tensile_strength", "XY"): 52.3,
            ("tensile_strength", "Z"): 40.5,
            ("elongation_at_break", "XY"): 6.3,
            ("elongation_at_break", "Z"): 1.8,
            ("flexural_modulus", "XY"): 3230.9,
            ("flexural_strength", "XY"): 86.9,
            ("impact_strength_notched", "XY"): 3.3,
            ("water_absorption", None): 0.51,
        }
        modulus = PLA["measurements"][7]
        assert modulus["source_quote"] == "Young’s modulus (X-Y) ISO 527, GB/T 1040 3426.9 ± 64.8 MPa"
        assert (modulus["plus_minus"], modulus["standard"]) == (64.8, "ISO 527, GB/T 1040")

    def test_quotes_how_its_test_pieces_were_printed(self) -> None:
        specimen = PLA["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "HOW TO MAKE SPECIMENS; Printing temperature 230 °C; Bed temperature 50 °C; Shell 2; "
            "Top & bottom layer 3; Infill 100 %; Environmental temperature Ambient temperature; Cooling fan ON"
        )

    def test_reads_a_melt_index_given_as_a_range(self) -> None:
        melt = PLA["measurements"][0]
        assert melt["source_quote"] == "Melt index 210°C, 2.16kg 7-11 g/10min"
        assert (melt["value"], melt.get("low"), melt.get("high"), melt["unit"]) == (None, 7, 11, "g/10 min")
        assert PLA["unparsed"] == []
        assert PLA["excluded"] == []

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PLA, "Polymaker"), fixture("polymaker-polylite-pla.txt")) == []


class TestANylonSheetWithDryAndWetTables:
    def test_keeps_the_dry_results_and_lists_the_wet_ones_as_repeats(self) -> None:
        # As CoPA's sheet would read if its pieces were not annealed.
        copa = read_polymaker(fixture("polymaker-copa.txt").replace("were annealed", "were conditioned"))
        assert copa is not None
        assert by_direction(copa)[("tensile_strength", "XY")] == 78
        assert by_direction(copa)[("tensile_modulus", "Z")] == 2209
        assert {result["conditioning"] for result in copa["measurements"] if result["direction"] is not None} == {"dry"}
        assert "(repeated) Tensile strength (X-Y) ISO 527, GB/T 1040 34.3 ± 2.5 MPa" in copa["unparsed"]

    def test_labels_both_tables_annealed_when_their_notes_say_the_pieces_were(self) -> None:
        assert {direction for _, direction in by_direction(COPA)} == {None}
        assert made(COPA)["Tensile strength (X-Y) ISO 527, GB/T 1040 78.0 ± 0.7 MPa"] == "annealed"
        assert set(made(COPA).values()) == {"annealed"}
        # The wet table's are annealed too, so they repeat the dry table's.
        assert "(repeated) Tensile strength (X-Y) ISO 527, GB/T 1040 34.3 ± 2.5 MPa" in COPA["unparsed"]
        assert COPA["excluded"] == []
        assert values(COPA)["melt_flow_rate"] == 12

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(COPA, "Polymaker"), fixture("polymaker-copa.txt")) == []


class TestPolySonicsTwoSpeeds:
    def test_settings_cover_both_speeds_and_the_classic_results_are_kept(self) -> None:
        sonic = read("polymaker-polysonic-pla.txt")
        assert sonic["nozzle"] == {"min": 190, "max": 230}
        assert sonic["print_speed"] == {"min": 50, "max": 300}
        assert sonic["bed"] == {"min": 30, "max": 60}
        assert by_direction(sonic)[("tensile_strength", "XY")] == 46
        assert "(repeated) Tensile strength (X-Y) ISO 527, GB/T 1040 43.9 ± 0.4 MPa" in sonic["unparsed"]

    def test_an_end_only_one_speed_gives_is_kept(self) -> None:
        assert _widest({"min": 50, "max": 100}, None) == {"min": 50, "max": 100}
        assert _widest({"min": None, "max": 100}, {"min": 100, "max": 300}) == {"min": 100, "max": 300}


class TestCosplasTwoVersions:
    LINE = read_cospla(fixture("polymaker-cospla.txt"))

    def column(self, name: str) -> Reading | None:
        assert self.LINE is not None
        return column_for(Target("f", "PolyLite", name, "PLA", "https://example.test/cospla.pdf"), self.LINE)

    def test_each_version_takes_its_own_sheet(self) -> None:
        a, b = self.column("CosPLA Version A"), self.column("CosPLA Version B")
        assert a is not None
        assert b is not None
        assert (a["title"], a["density"], a["print_speed"]) == (
            "PolyLite™ CosPLA Version A",
            1.24,
            {"min": 50, "max": 300},
        )
        assert (b["title"], b["density"], b["print_speed"]) == (
            "PolyLite™ CosPLA Version B",
            1.22,
            {"min": 50, "max": 200},
        )
        assert by_direction(a)[("tensile_strength", "XY")] == 31.1
        assert by_direction(b)[("tensile_strength", "XY")] == 49.8
        assert not any("(repeated)" in row for row in [*a["unparsed"], *b["unparsed"]])

    def test_a_name_that_gives_no_version_takes_neither(self) -> None:
        assert self.column("CosPLA") is None
        assert self.column("CosPLA Version C") is None

    def test_a_sheet_for_one_product_is_not_this_file(self) -> None:
        assert read_cospla(fixture("polymaker-polylite-pla.txt")) is None
        assert read_cospla(fixture("bambu-v3.txt")) is None


class TestASheetThatDoesNotSayHowItsPiecesWereMade:
    def test_labels_results_naming_a_direction_printed_and_the_rest_as_not_said(self) -> None:
        assert (ABS["title"], ABS["version"], ABS["specimen"]) == ("Polylite™ABS", "V5.5", None)
        assert ABS["density"] == 1.04
        # A row naming the direction its piece was printed in is from a printed piece.
        assert by_direction(ABS)[("tensile_modulus", "XY")] == 2246.6
        assert made(ABS) == {
            "Vicat softening temperature ISO 306, GB/T 1633 104 °C": None,
            "Heat deflection temperature ISO 75 1.8MPa 98 °C": None,
            "Heat deflection temperature ISO 75 0.45MPa 100 °C": None,
        }
        assert ABS["excluded"] == []

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(ABS, "Polymaker"), fixture("polymaker-polylite-abs.txt")) == []


class TestOtherSheets:
    def test_an_impact_strength_at_minus_30_is_not_taken_as_the_usual_one(self) -> None:
        sheet = fixture("polymaker-polylite-pla.txt").replace(
            "N/A\nParameter",
            "N/A\nLow temperature impact\nstrength (X-Y)\nISO 179-1/1eA:2010,\n-30°C\n13 ± 2 kJ/m2\nParameter",
        )
        reading = read_polymaker(sheet)
        assert reading is not None
        assert by_direction(reading)[("impact_strength_notched", "XY")] == 3.3
        assert "Low temperature impact strength (X-Y) ISO 179-1/1eA:2010, -30°C 13 ± 2 kJ/m2" in reading["unparsed"]

    def test_a_printing_speed_up_to_a_limit_has_no_lowest(self) -> None:
        sheet = fixture("polymaker-polylite-pla.txt").replace("Printing speed 50 - 200", "Printing speed Up to 300")
        reading = read_polymaker(sheet)
        assert reading is not None
        assert reading["print_speed"] == {"min": None, "max": 300}

    def test_the_specimen_list_ends_at_the_next_heading_without_a_disclaimer(self) -> None:
        text = fixture("polymaker-polylite-pla.txt")
        sheet = text[: text.index("DISCLAIMER:")] + "STORAGE CONDITIONS\nKeep dry in a PolyBox from Polymaker"
        reading = read_polymaker(sheet)
        assert reading is not None
        assert reading["specimen"] == PLA["specimen"]

    def test_a_specimen_list_with_no_end_gives_no_specimen_rather_than_a_cut_off_one(self) -> None:
        text = fixture("polymaker-polylite-pla.txt")
        sheet = text[: text.index("DISCLAIMER:")] + "Nozzle diameter 0.4 mm\nLayer height 0.2 mm\nPolymaker"
        reading = read_polymaker(sheet)
        assert reading is not None
        assert reading["specimen"] is None
        assert made(reading)["Heat deflection temperature ISO 75 1.8MPa 58 °C"] is None

    def test_another_makers_sheet_is_not_polymakers(self) -> None:
        assert read_polymaker(fixture("bambu-v3.txt")) is None
        assert read_polymaker(fixture("fiberlogy-abs.txt")) is None
        unsigned = fixture("polymaker-polylite-pla.txt").replace("Polymaker", "Example")
        assert read_polymaker(unsigned) is None


class TestTheOnePageSheets:
    def test_name_their_product_and_version(self) -> None:
        assert (PLA_PRO["title"], PLA_PRO["version"]) == ("Polymaker™ PLA Pro", "V6.0")
        assert (HT_PLA_PRO["title"], HT_PLA_PRO["version"]) == ("POLYMAKER HT-PLA Pro", "V1.0")
        assert (ASA["title"], ASA["version"]) == ("Polymaker™ ASA", "V6.0")

    def test_give_the_recommended_printing_conditions(self) -> None:
        assert PLA_PRO["nozzle"] == {"min": 210, "max": 230}
        assert PLA_PRO["bed"] == {"min": 30, "max": 60}
        assert PLA_PRO["print_speed"] == {"min": None, "max": 300}
        assert PLA_PRO["drying"] == {"temperature": 55, "hours": 6}
        assert PLA_PRO["density"] == 1.237

    def test_a_setting_whose_label_is_a_picture_is_not_read(self) -> None:
        # HT-PLA Pro's "Printing Speed" and "Drying temp. and time" are not in its text.
        assert HT_PLA_PRO["nozzle"] == {"min": 230, "max": 230}
        assert HT_PLA_PRO["bed"] == {"min": 25, "max": 65}
        assert (HT_PLA_PRO["print_speed"], HT_PLA_PRO["drying"]) == (None, None)

    def test_keep_x_y_and_z_apart_with_a_test_method_spanning_both_rows(self) -> None:
        assert by_direction(PLA_PRO) == {
            ("melt_flow_rate", None): 13.4,
            ("glass_transition", None): 58.3,
            ("melting_temperature", None): 158.9,
            ("crystallization_temperature", None): 113.3,
            ("vicat_softening", None): 63.5,
            ("heat_deflection_18", None): 55.6,
            ("heat_deflection_045", None): 58.1,
            ("tensile_modulus", "XY"): 2531.08,
            ("tensile_modulus", "Z"): 2265.58,
            ("tensile_strength", "XY"): 39.93,
            ("tensile_strength", "Z"): 25.39,
            ("elongation_at_break", "XY"): 16.57,
            ("elongation_at_break", "Z"): 3.05,
            ("flexural_modulus", "XY"): 2438.41,
            ("flexural_modulus", "Z"): 2368.62,
            ("flexural_strength", "XY"): 62.12,
            ("flexural_strength", "Z"): 49.96,
            ("impact_strength_notched", "XY"): 20.76,
            ("impact_strength", "XY"): 51.7,
            ("impact_strength", "Z"): 21.7,
            ("water_absorption", None): 0.449,
        }
        quotes = [result["source_quote"] for result in PLA_PRO["measurements"]]
        assert "Young’s modulus (X-Y) | ISO 527, GB/T 1040 | 2531.08 ± 25.16 MPa" in quotes
        assert "Young’s modulus (Z) | ISO 527, GB/T 1040 | 2265.58 ± 48.68 MPa" in quotes
        assert "Un-notched charpy impact strength (Z) | ISO 179, GB/T 1043 | 21.7 ± 2.22 kJ/m2" in quotes

    def test_quote_how_their_test_pieces_were_printed(self) -> None:
        specimen = PLA_PRO["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "H O W T O M A K E SP E CI M EN S; Printing temperature | 230°C | Infill | 100%; "
            "Bed temperature | 60°C | Shell | 2; Top & bottom layer | 3 | Cooling fan | 100%; "
            "Environmental Temperature | 24°C"
        )

    def test_keep_results_as_printed_and_label_annealed_ones(self) -> None:
        found = by_direction(HT_PLA_PRO)
        assert (found[("vicat_softening", None)], found[("heat_deflection_18", None)]) == (148.3, 53.8)
        assert made(HT_PLA_PRO) == {
            "Vicat softening temp. | ISO 306: 2022 | 150.5°C | (annealed)": "annealed",
            "Heat deflection temp. | ISO 75-1: 2020 | ISO 75-2: 2013 1.8MPa | 68.6°C | (annealed)": "annealed",
            "Heat deflection temp. | ISO 75-1: 2020 | ISO 75-2: 2013 0.45MPa | 107.6°C | (annealed)": "annealed",
        }
        assert unprinted(HT_PLA_PRO)["heat_deflection_18"] == (68.6, "annealed")
        assert HT_PLA_PRO["excluded"] == []

    def test_a_units_power_set_apart_completes_its_unit(self) -> None:
        found = by_direction(HT_PLA_PRO)
        assert found[("impact_strength_notched", "XY")] == 10.1
        assert found[("tensile_modulus", "XY")] == 2270
        assert HT_PLA_PRO["density"] == 1.24
        notched = next(
            result for result in HT_PLA_PRO["measurements"] if result["property"] == "impact_strength_notched"
        )
        assert notched["source_quote"] == "Notched charpy impact strength (X-Y) | 10.1±1.3 kJ/m | 2"

    def test_a_plus_minus_drawn_apart_from_its_numbers_is_left_out(self) -> None:
        assert {result["property"] for result in ASA["measurements"]} == {
            "melt_flow_rate",
            "glass_transition",
            "vicat_softening",
            "heat_deflection_18",
            "heat_deflection_045",
            "water_absorption",
        }
        assert ASA["density"] == 1.13
        assert "Young’s modulus (X-Y) | ISO 527, GB/T 1040 | 2379 157 MPa | + | _" in ASA["unparsed"]
        assert len(ASA["unparsed"]) == 10

    def test_without_the_print_settings_of_its_pieces_keeps_the_plastics_own_properties_and_directed_results(
        self,
    ) -> None:
        unsaid = [item for item in items("polymaker-pla-pro") if item["text"] != "Printing temperature"]
        reading = read_polymaker_layout(fixture("polymaker-pla-pro.txt"), unsaid)
        assert reading is not None
        assert reading["specimen"] is None
        # A row naming the direction its piece was printed in is from a printed piece.
        assert by_direction(reading)[("tensile_modulus", "XY")] == 2531.08
        assert {direction for _, direction in by_direction(reading)} == {None, "XY", "Z"}
        # Those naming none, which depend on their test piece, are labelled as not said.
        assert made(reading) == {
            "Vicat softening temp. | ISO 306, GB/T 1633 | 63.5°C": None,
            "Heat deflection temp. | ISO 75 1.8MPa | 55.6°C": None,
            "Heat deflection temp. | ISO 75 0.45MPa | 58.1°C": None,
        }
        assert reading["excluded"] == []

    def test_pass_the_checks_against_their_own_text(self) -> None:
        for name, reading in (
            ("polymaker-pla-pro", PLA_PRO),
            ("polymaker-ht-pla-pro", HT_PLA_PRO),
            ("polymaker-asa", ASA),
        ):
            assert check(record_of(reading, "Polymaker"), fixture(f"{name}.txt")) == [], name

    def test_are_read_for_polymaker_and_not_by_the_v5_reader(self) -> None:
        assert read_polymaker(fixture("polymaker-pla-pro.txt")) is None
        assert READERS["Polymaker"](fixture("polymaker-pla-pro.txt"), items("polymaker-pla-pro")) == PLA_PRO

    def test_a_result_given_as_a_range_is_read_and_one_without_its_unit_is_listed(self) -> None:
        ranged: list[Item] = [
            {**item, "text": "11-15 g/10min"} if item["text"] == "13.4 g/10min" else item
            for item in items("polymaker-pla-pro")
        ]
        reading = read_polymaker_layout(fixture("polymaker-pla-pro.txt"), ranged)
        assert reading is not None
        melt = next(result for result in reading["measurements"] if result["property"] == "melt_flow_rate")
        assert (melt["value"], melt.get("low"), melt.get("high")) == (None, 11, 15)
        assert reading["unparsed"] == []
        unitless: list[Item] = [
            {**item, "text": "13.4"} if item["text"] == "13.4 g/10min" else item for item in items("polymaker-pla-pro")
        ]
        reading = read_polymaker_layout(fixture("polymaker-pla-pro.txt"), unitless)
        assert reading is not None
        assert reading["unparsed"] == ["Melt index | 210°C, 2.16 kg | 13.4"]

    def test_another_template_is_not_this_one(self) -> None:
        assert read_polymaker_layout(fixture("polymaker-polylite-pla.txt"), []) is None
        assert read_polymaker_layout(fixture("esun-abs.txt"), items("esun-abs")) is None
        unsigned = fixture("polymaker-pla-pro.txt").replace("Polymaker", "Example")
        assert read_polymaker_layout(unsigned, items("polymaker-pla-pro")) is None
        text, found = fixture("polymaker-pla-pro.txt"), items("polymaker-pla-pro")
        paged: list[Item] = [{**item, "page": 2} if item["text"] == "Density" else item for item in found]
        assert read_polymaker_layout(text, paged) is None
        assert read_polymaker_layout(text, [item for item in found if item["text"] != "TECHNICAL"]) is None
        assert read_polymaker_layout(text, [item for item in found if item["h"] < 20]) is None
        no_tables = [item for item in found if item["text"].replace(" ", "") != "PROPERTY"]
        assert read_polymaker_layout(text, no_tables) is None
        untitled = [item for item in found if item["text"].replace(" ", "") != "RECOMMENDEDPRINTINGCONDITIONS"]
        reading = read_polymaker_layout(text, untitled)
        assert reading is not None
        assert (reading["nozzle"], reading["drying"]) == (None, None)


class TestFiberonsSheets:
    def test_name_their_product_without_the_spaces_between_its_letters(self) -> None:
        assert (PA6_CF20["title"], PA6_CF20["version"]) == ("FIBERON PA6-CF20", "V1.1")
        assert PPS_GF20["title"] == "FIBERON PPS-GF20"
        unnamed = "https://example.test/sheet.pdf"
        assert for_filament(Target("f", "Fiberon", "PA6-CF20", "PA6", unnamed), PA6_CF20["title"])
        assert not for_filament(Target("f", "Fiberon", "PA6-GF25", "PA6", unnamed), PA6_CF20["title"])

    def test_give_their_settings(self) -> None:
        assert PA6_CF20["nozzle"] == {"min": 280, "max": 300}
        assert PA6_CF20["bed"] == {"min": 40, "max": 50}
        assert PA6_CF20["print_speed"] == {"min": None, "max": 300}
        assert PA6_CF20["drying"] == {"temperature": 100, "hours": 10}
        assert PA6_CF20["density"] == 1.17

    def test_label_each_table_annealed_whose_footnote_says_its_pieces_were(self) -> None:
        # The thermal table has no such footnote, so its results are kept.
        assert by_direction(PA6_CF20) == {
            ("melt_flow_rate", None): 20.5,
            ("glass_transition", None): 74.2,
            ("melting_temperature", None): 218.5,
            ("crystallization_temperature", None): 184.6,
            ("vicat_softening", None): 219.2,
            ("heat_deflection_18", None): 173,
            ("heat_deflection_045", None): 215,
        }
        assert len(made(PA6_CF20)) == 13
        assert made(PA6_CF20)["Tensile strength (X-Y) | ISO 527, GB/T 1040 | 109.3 ± 2.4 MPa"] == "annealed"
        assert set(made(PA6_CF20).values()) == {"annealed"}
        assert PA6_CF20["excluded"] == []
        # The second table's are annealed too, so they repeat the first's; nothing below the last table
        # is read as a row of it.
        assert len(PA6_CF20["unparsed"]) == 13
        assert all(row.startswith("(repeated) ") for row in PA6_CF20["unparsed"])
        assert "(repeated) Tensile strength (X-Y) | ISO 527, GB/T 1040 | 54.7 ± 1.1 MPa" in PA6_CF20["unparsed"]

    def test_keep_the_same_results_when_no_footnote_says_so(self) -> None:
        unsaid = [item for item in items("fiberon-pa6-cf20") if not item["text"].startswith("*All specimens")]
        reading = read_polymaker_layout(fixture("fiberon-pa6-cf20.txt"), unsaid)
        assert reading is not None
        assert by_direction(reading)[("tensile_strength", "XY")] == 109.3

    def test_label_only_heat_deflection_annealed_when_the_footnote_speaks_of_it_alone(self) -> None:
        assert list(made(PPS_GF20).items())[:2] == [
            ("Heat deflection temp. | ISO 75 1.8MPa | 125.8 °C", "annealed"),
            ("Heat deflection temp. | ISO 75 0.45MPa | 236.3 °C", "annealed"),
        ]
        assert by_direction(PPS_GF20)[("vicat_softening", None)] == 272.5
        assert PPS_GF20["unparsed"] == []

    def test_leave_a_charts_sideways_axis_title_out_of_the_table_beside_it(self) -> None:
        assert values(PET_CF17)["melt_flow_rate"] == 30.7
        assert PET_CF17["unparsed"] == []

    def test_quote_how_their_pieces_were_printed_without_the_drawings(self) -> None:
        specimen = PA6_CF20["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "H O W T O M A K E S P E C I M E N S; Printing temperature | 300 °C | Infill | 100%; "
            "Bed temperature | 50 °C | Shell | 2; Top & bottom layer | 3 | Cooling fan | OFF"
        )

    def test_pass_the_checks_against_their_own_text(self) -> None:
        for name, reading in (
            ("fiberon-pa6-cf20", PA6_CF20),
            ("fiberon-pps-gf20", PPS_GF20),
            ("fiberon-pet-cf17", PET_CF17),
        ):
            assert check(record_of(reading, "Fiberon"), fixture(f"{name}.txt"), items=items(name)) == [], name


def test_every_brand_polymaker_sells_under_is_read_as_its_own() -> None:
    for brand in ("Fiberon", "Panchroma", "PolyFlex", "PolyLite", "PolyMide", "PolySonic"):
        assert READERS[brand](fixture("polymaker-polylite-pla.txt"), []) == PLA


def cell(text: str, x: float, y: float, h: float = 10) -> Item:
    return {"text": text, "x": x, "y": y, "h": h, "page": 1}


class TestRowsUnder:
    header = cell("PROPERTY", 0, 700)
    starts: ClassVar[list[float]] = [0.0, 100.0, 200.0]

    def test_a_cell_between_two_rows_is_quoted_in_both(self) -> None:
        page = [
            cell("Strength (X-Y)", 0, 600),
            cell("Strength (Z)", 0, 584),
            cell("ISO 527", 100, 592),
            cell("40 MPa", 200, 600),
            cell("30 MPa", 200, 584),
        ]
        assert _rows_under(page, self.header, self.starts) == [
            ["Strength (X-Y)", "ISO 527", "40 MPa"],
            ["Strength (Z)", "ISO 527", "30 MPa"],
        ]

    def test_a_raised_digit_completes_a_unit_ending_in_m_and_is_left_out_elsewhere(self) -> None:
        page = [
            cell("Impact", 0, 600),
            cell("kJ/m", 200, 600),
            cell("2", 215, 604),
            cell("Density", 0, 500),
            cell("g/cm\u00b3 at 23\u00b0C", 200, 500),
            cell("3", 215, 504),
        ]
        assert _rows_under(page, self.header, self.starts) == [
            ["Impact", "kJ/m", "2"],
            ["Density", "g/cm\u00b3 at 23\u00b0C"],
        ]

    def test_text_from_the_next_section_title_down_is_not_read(self) -> None:
        page = [cell("Density", 0, 600), cell("1.2", 200, 600), cell("NEXT", 0, 500, h=14), cell("Other", 0, 480)]
        assert _rows_under(page, self.header, self.starts) == [["Density", "1.2"]]

    def test_no_label_gives_no_rows(self) -> None:
        assert _rows_under([cell("1.2", 200, 600)], self.header, self.starts) == []


class TestTheStepsOfRowsUnder:
    header = cell("PROPERTY", 0, 700)
    starts: ClassVar[list[float]] = [0.0, 100.0, 200.0]

    def test_text_is_in_the_last_column_it_starts_at_or_past_allowing_the_slack(self) -> None:
        assert _column_of(self.starts, cell("a", 0, 0)) == 0
        assert _column_of(self.starts, cell("a", 85, 0)) == 1
        assert _column_of(self.starts, cell("a", 250, 0)) == 2
        assert _column_of(self.starts, cell("a", -50, 0)) == -1

    def test_the_body_is_what_is_under_the_header_and_inside_the_value_column_down_to_a_section_title(self) -> None:
        inside = [cell("Density", 0, 600), cell("1.2", 200, 600)]
        page = [
            *inside,
            cell("chart", 600, 600),
            cell("above", 0, 800),
            cell("TITLE", 0, 500, h=14),
            cell("Below", 0, 480),
        ]
        assert _body_under(page, self.header, self.starts) == inside

    def test_the_body_runs_to_the_end_of_the_page_when_no_title_follows_and_stops_at_a_repeated_header(self) -> None:
        rows = [cell("Density", 0, 600), cell("1.2", 200, 600)]
        assert _body_under(rows, self.header, self.starts) == rows
        assert _body_under([*rows, cell("PROPERTY", 0, 500), cell("Other", 0, 480)], self.header, self.starts) == rows

    def test_each_label_is_a_row_and_a_cell_goes_to_its_nearest_row_or_both_when_between(self) -> None:
        first, second = cell("A", 0, 600), cell("B", 0, 584)
        near, between, far = cell("1", 200, 601), cell("m", 100, 592), cell("x", 200, 300)
        assert _cells_by_row([first, second, near, between, far], [first, second]) == [
            [first, near, between],
            [second, between],
        ]

    def test_a_row_is_its_label_then_each_columns_lines_and_a_raised_digit_only_after_a_unit_ending_in_m(self) -> None:
        label = cell("Impact", 0, 600)
        row = [label, cell("ISO 179", 100, 600), cell("kJ/m", 200, 600), cell("2", 215, 604), cell("3", 100, 604)]
        assert _quoted_row(row, self.starts) == ["Impact", "ISO 179", "kJ/m", "2"]

    def test_text_under_the_header_in_a_column_and_before_the_chart_is_below(self) -> None:
        inside = cell("1.2", 200, 600)
        page = [inside, cell("chart", 600, 600), cell("above", 0, 800), cell("left", -50, 600)]
        assert _below(page, self.header, self.starts) == [inside]

    def test_the_table_ends_at_a_taller_first_column_text_or_the_header_again(self) -> None:
        title, again = cell("TITLE", 0, 500, h=14), cell("PROPERTY", 0, 400)
        rows = [cell("Density", 0, 600), cell("1.2", 200, 600)]
        assert _end_of([*rows, title, again], self.header, self.starts) == title
        assert _end_of([*rows, again], self.header, self.starts) == again
        assert _end_of(rows, self.header, self.starts) is None

    def test_a_footnote_ends_the_table_and_is_not_one_of_its_rows(self) -> None:
        rows = [cell("Density", 0, 600), cell("1.2", 200, 600)]
        page = [*rows, cell("*All specimens were annealed at 100°C for 16h.", 0, 500), cell("Other", 0, 480)]
        assert _footnote_under(page, self.header, self.starts).startswith("*All specimens were annealed")
        assert _rows_under(page, self.header, self.starts) == [["Density", "1.2"]]
        # A section's title ends a table too, and is no footnote.
        assert _footnote_under([*rows, cell("TITLE", 0, 500, h=14)], self.header, self.starts) == ""
        assert _footnote_under(rows, self.header, self.starts) == ""

    def test_a_header_lacking_a_column_heads_no_results_table(self) -> None:
        method, value = cell("TESTING METHOD", 100, 701), cell("TYPICAL VALUE", 200, 700)
        rows = [cell("Density", 0, 600), cell("1.2", 200, 600)]
        assert _starts_of([self.header, method, value], self.header) == self.starts
        assert _starts_of([self.header, value], self.header) is None
        assert _tables([self.header, method, value, *rows]) == [([["Density", "1.2"]], "")]
        assert _tables([self.header, value, *rows]) == []

    def test_a_row_is_annealed_when_it_or_its_tables_footnote_says_so(self) -> None:
        strength, deflection = ["Tensile strength (X-Y)", "40 MPa"], ["Heat deflection temp.", "ISO 75 1.8MPa", "98°C"]
        every = "*All specimens were annealed at 100°C for 16h."
        only = "*The HDT test specimens were annealed by 130°C."
        assert [_is_annealed(strength, note) for note in (every, only, "*Model infill 30%", "")] == [
            True,
            False,
            False,
            False,
        ]
        assert [_is_annealed(deflection, note) for note in (every, only, "")] == [True, True, False]
        assert _is_annealed([*deflection, "(annealed)"], "")

    def test_the_title_is_the_text_between_the_heading_and_the_section_titles_in_size(self) -> None:
        heading, section = cell("TECHNICAL", 0, 900, h=40), cell("PHYSICAL", 0, 700, h=15)
        name = [cell("POLYMAKER", 0, 800, h=25), cell("HT-PLA Pro", 100, 801, h=25)]
        assert _title_of([heading, *reversed(name), section]) == "POLYMAKER HT-PLA Pro"
        assert _title_of([heading, section]) is None

    def test_only_fiberons_names_lose_the_spaces_between_their_letters(self) -> None:
        assert _product("F I B ER ON P E T G -r C F 08") == "FIBERON PETG-rCF08"
        assert _product("FIBERON™ PET-GF15") == "FIBERON PET-GF15"
        assert _product("Polymaker™ PLA Pro") == "Polymaker™ PLA Pro"

    def test_a_cell_belongs_to_its_nearest_row_to_both_when_between_and_to_none_when_far(self) -> None:
        labels = [cell("A", 0, 600), cell("B", 0, 584)]
        assert _rows_of(cell("1", 200, 601), labels) == [0]
        assert _rows_of(cell("m", 100, 592), labels) == [0, 1]
        assert _rows_of(cell("x", 200, 300), labels) == []

    def test_a_raised_digit_is_kept_only_after_text_ending_in_m(self) -> None:
        label = cell("Impact", 0, 600)
        digit, word = cell("2", 215, 604), cell("kJ", 215, 600)
        assert _keeps(digit, label, ["Impact", "kJ/m"])
        assert not _keeps(digit, label, ["Impact", "x"])
        assert _keeps(word, label, ["Impact", "x"])

    def test_a_column_adds_its_lines_to_the_row_in_order(self) -> None:
        quoted = ["Impact"]
        _quote_column(
            quoted, [cell("kJ/m", 200, 600), cell("2", 215, 604), cell("33", 200, 580)], cell("Impact", 0, 600)
        )
        assert quoted == ["Impact", "kJ/m", "2", "33"]
