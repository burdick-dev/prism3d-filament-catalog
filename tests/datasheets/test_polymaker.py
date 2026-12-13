from catalog.datasheets.checks import check
from catalog.datasheets.readers.polymaker import read_polymaker
from catalog.datasheets.record import Reading
from tests.helpers import fixture, record_of, values


def read(name: str) -> Reading:
    reading = read_polymaker(fixture(name))
    assert reading is not None
    return reading


def by_direction(reading: Reading) -> dict[tuple[str, str | None], float]:
    return {(result["property"], result["direction"]): result["value"] for result in reading["measurements"]}


PLA = read("polymaker-polylite-pla.txt")
COPA = read("polymaker-copa.txt")
ABS = read("polymaker-polylite-abs.txt")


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
        modulus = PLA["measurements"][6]
        assert modulus["source_quote"] == "Young’s modulus (X-Y) ISO 527, GB/T 1040 3426.9 ± 64.8 MPa"
        assert (modulus["plus_minus"], modulus["standard"]) == (64.8, "ISO 527, GB/T 1040")

    def test_quotes_how_its_test_pieces_were_printed(self) -> None:
        specimen = PLA["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "HOW TO MAKE SPECIMENS; Printing temperature 230 °C; Bed temperature 50 °C; Shell 2; "
            "Top & bottom layer 3; Infill 100 %; Environmental temperature Ambient temperature; Cooling fan ON"
        )

    def test_lists_a_melt_index_given_as_a_range(self) -> None:
        assert PLA["unparsed"] == ["Melt index 210°C, 2.16kg 7-11 g/10min"]
        assert PLA["excluded"] == []

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PLA, "Polymaker"), fixture("polymaker-polylite-pla.txt")) == []


class TestANylonSheetWithDryAndWetTables:
    def test_keeps_the_dry_results_and_lists_the_wet_ones_as_repeats(self) -> None:
        assert by_direction(COPA)[("tensile_strength", "XY")] == 78
        assert by_direction(COPA)[("tensile_modulus", "Z")] == 2209
        assert {result["conditioning"] for result in COPA["measurements"] if result["direction"] is not None} == {"dry"}
        assert "(repeated) Tensile strength (X-Y) ISO 527, GB/T 1040 34.3 ± 2.5 MPa" in COPA["unparsed"]
        assert values(COPA)["melt_flow_rate"] == 12

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(COPA, "Polymaker"), fixture("polymaker-copa.txt")) == []


class TestASheetThatDoesNotSayHowItsPiecesWereMade:
    def test_keeps_only_properties_of_the_plastic_itself_and_results_naming_a_direction(self) -> None:
        assert (ABS["title"], ABS["version"], ABS["specimen"]) == ("Polylite™ABS", "V5.5", None)
        assert ABS["density"] == 1.04
        # A row naming the direction its piece was printed in is from a printed piece.
        assert by_direction(ABS)[("tensile_modulus", "XY")] == 2246.6
        assert ABS["excluded"] == [
            "Vicat softening temperature ISO 306, GB/T 1633 104 °C",
            "Heat deflection temperature ISO 75 1.8MPa 98 °C",
            "Heat deflection temperature ISO 75 0.45MPa 100 °C",
        ]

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
        assert "Heat deflection temperature ISO 75 1.8MPa 58 °C" in reading["excluded"]

    def test_another_makers_sheet_is_not_polymakers(self) -> None:
        assert read_polymaker(fixture("bambu-v3.txt")) is None
        assert read_polymaker(fixture("fiberlogy-abs.txt")) is None
        unsigned = fixture("polymaker-polylite-pla.txt").replace("Polymaker", "Example")
        assert read_polymaker(unsigned) is None
