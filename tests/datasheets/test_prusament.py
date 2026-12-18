from catalog.datasheets.checks import check
from catalog.datasheets.readers.prusament import read_prusament
from catalog.datasheets.record import Reading
from tests.helpers import as_printed, fixture, made, record_of, values


def read(name: str) -> Reading:
    reading = read_prusament(fixture(name))
    assert reading is not None
    return reading


PETG = read("prusament-petg.txt")
PP_GF = read("prusament-pp-gf.txt")
TPU = read("prusament-tpu-95a.txt")


class TestAPrusamentSheetWithAPrintedTable:
    def test_names_its_product_and_its_version(self) -> None:
        assert PETG["title"] == "Prusament PETG"
        assert PETG["version"] == "1.1 (16-02-2022)"

    def test_gives_the_recommended_print_settings(self) -> None:
        assert PETG["nozzle"] == {"min": 240, "max": 260}
        assert PETG["bed"] == {"min": 70, "max": 90}
        assert PETG["print_speed"] == {"min": None, "max": 200}
        assert PETG["fan"] == {"min": 50, "max": 50}
        assert PETG["chamber"] is None
        assert PETG["density"] == 1.27

    def test_keeps_the_horizontal_column_as_x_y_and_quotes_how_its_pieces_were_printed(self) -> None:
        assert values(PETG) == {
            "tensile_strength_yield": 47,
            "tensile_modulus": 1500,
            "elongation_at_yield": 5.1,
            "flexural_strength": 66,
            "flexural_modulus": 1700,
            "impact_strength_notched": 6,
        }
        assert {result["direction"] for result in PETG["measurements"] if as_printed(result)} == {"XY"}
        modulus = next(result for result in PETG["measurements"] if result["property"] == "tensile_modulus")
        assert (modulus["plus_minus"], modulus["unit"], modulus["standard"]) == (100, "MPa", "ISO 527-1")
        assert modulus["source_quote"] == (
            "Property\\Print Direction Horizontal Vertical xz Method | "
            "Tensile Modulus [GPa] 1.5 ± 0.1 1.6 ± 0.1 ISO 527-1"
        )
        specimen = PETG["specimen"]
        assert specimen is not None
        assert specimen["source_quote"].startswith(
            "Mechanical properties of 3D printed testing specimens(2); "
            "(2) Original Prusa i3 MK3 3D printer was used to print testing; specimens."
        )
        assert specimen["source_quote"].endswith("Other parameters are set as default.")

    def test_excludes_the_vertical_column_and_labels_the_first_tables_results_as_not_said(self) -> None:
        assert "(Vertical xz) Tensile Yield Strength [MPa] 47 ± 2 50 ± 1 ISO 527-1" in PETG["excluded"]
        assert len(PETG["excluded"]) == 6
        # The general table does not say how its pieces were made.
        assert made(PETG) == {
            "Heat Deflection Temperature (0.45 MPa) [°C] 68 ISO 75": None,
            "Heat Deflection Temperature (1.80 MPa) [°C] 68 ISO 75": None,
            "Tensile Yield Strength for Filament [MPa] 46 ± 1 ISO 527": None,
        }

    def test_passes_over_a_result_of_no_break_and_lists_what_it_cannot_read(self) -> None:
        assert not any("NB*" in row for row in PETG["unparsed"] + PETG["excluded"])
        assert PETG["unparsed"] == [
            "Moisture Absorption in 24 hours [%](1) 0.07 Prusa Polymers",
            "Moisture Absorption in 7 days [%](1) 0.10 Prusa Polymers",
        ]

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PETG, "Prusament"), fixture("prusament-petg.txt")) == []


class TestAMeltFlowRateWithItsConditionsInAFootnote:
    def test_quotes_the_footnote_with_its_row(self) -> None:
        flow = next(result for result in PP_GF["measurements"] if result["property"] == "melt_flow_rate")
        assert (flow["value"], flow["unit"]) == (14.7, "g/10 min")
        assert flow["source_quote"] == "MFR [g/10 min](1) 14.7 ISO 1133; (1) 230 °C; 2.16 kg"
        assert flow["standard"] == "ISO 1133; 230 °C; 2.16 kg"

    def test_reads_a_fan_off_but_for_bridges_as_off(self) -> None:
        assert PP_GF["fan"] == {"min": 0, "max": 0}

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PP_GF, "Prusament"), fixture("prusament-pp-gf.txt")) == []


class TestAPrintedTableWithOnlyAHorizontalColumn:
    def test_keeps_its_results(self) -> None:
        assert values(TPU) == {"tensile_strength": 41.4, "elongation_at_break": 563.3}
        assert not any(row.startswith("(Vertical xz)") for row in TPU["excluded"])

    def test_lists_a_modulus_at_an_elongation_as_unread_not_as_an_elongation(self) -> None:
        assert "Modulus at 100 % Elongation [MPa] 8.9 ± 0.2 ISO 37" in TPU["unparsed"]

    def test_passes_the_checks_against_its_own_text_but_for_its_filaments_elongation(self) -> None:
        # The general table's elongation of the filament itself is more than any printed piece's.
        assert [
            (problem.field, problem.reason)
            for problem in check(record_of(TPU, "Prusament"), fixture("prusament-tpu-95a.txt"))
        ] == [("elongation_at_break", "7264 % is outside 0.1 to 1500")]


def test_a_sheet_without_a_printed_table_keeps_no_result_that_needs_a_test_piece() -> None:
    text = fixture("prusament-petg.txt")
    reading = read_prusament(text[: text.index("Mechanical properties of 3D printed")])
    assert reading is not None
    assert reading["specimen"] is None
    assert values(reading) == {}
    assert reading["density"] == 1.27


def test_a_printed_table_whose_footnote_is_missing_is_excluded() -> None:
    text = fixture("prusament-petg.txt").replace("(2) Original Prusa i3 MK3 3D printer", "(2) Original Prusa i3 MK3")
    reading = read_prusament(text)
    assert reading is not None
    assert reading["specimen"] is None
    assert values(reading) == {}
    assert "Tensile Modulus [GPa] 1.5 ± 0.1 1.6 ± 0.1 ISO 527-1" in reading["excluded"]


def test_another_makers_sheet_is_not_prusaments() -> None:
    assert read_prusament(fixture("fiberlogy-abs.txt")) is None
    assert read_prusament(fixture("bambu-v3.txt")) is None


def test_gives_what_the_chemical_name_says_it_is_made_of() -> None:
    assert (PETG["made_of"], PP_GF["made_of"], TPU["made_of"]) == ("PETG", "PP", "TPU")
    # A long name the list wraps onto the next line.
    wrapped = fixture("prusament-petg.txt").replace(
        "Chemical Name Polyethylene Terephthalate Glycol Copolymer",
        "Chemical Name\nPolyethylene Terephthalate Glycol Copolymer filled with tungsten\npowder (75 % in mass)",
    )
    found = read_prusament(wrapped)
    assert found is not None
    assert found["made_of"] == "PETG"
    assert check(record_of(found, "Prusament"), wrapped) == []
