import re

from catalog.datasheets.checks import check, verdict
from catalog.datasheets.readers import DOUBTS
from catalog.datasheets.readers.overture import doubts, read_overture
from catalog.datasheets.record import Reading
from tests.helpers import fixture, made, record_of, values


def in_range(text: str) -> str:
    """ABS's sheet with its pieces printed within its own nozzle range, so its results are kept."""
    return text.replace("nozzle temperature = 205 °C", "nozzle temperature = 250 °C")


def read(name: str) -> Reading:
    reading = read_overture(fixture(name))
    assert reading is not None
    return reading


def xy(reading: Reading) -> dict[str, float | None]:
    """Each result measured across the layers' plane, or with no direction."""
    return {result["property"]: result["value"] for result in reading["measurements"] if result["direction"] != "Z"}


ABS = read("overture-abs.txt")
MATTE = read("overture-matte-pla.txt")
PETG = read("overture-petg.txt")


class TestAVersion51Sheet:
    def test_names_its_product_and_the_version_its_footer_gives(self) -> None:
        assert ABS["title"] == "OVERTURE ABS"
        assert ABS["version"] == "5.1 August 2024"

    def test_gives_the_recommended_printing_conditions(self) -> None:
        assert ABS["nozzle"] == {"min": 245, "max": 265}
        assert ABS["bed"] == {"min": 80, "max": 100}
        assert ABS["print_speed"] == {"min": 30, "max": 70}
        # "Turned off" is no number.
        assert ABS["fan"] is None
        assert ABS["density"] == 1.15

    def test_holds_back_results_whose_pieces_were_printed_outside_its_own_nozzle_range(self) -> None:
        # The pieces were printed at 205 °C, PLA's temperature, though ABS is printed at 245–265 °C.
        assert ABS["specimen"] is None
        assert ABS["unparsed"] == [
            "(held back: its pieces were printed at 205 °C, outside the nozzle range it recommends) "
            "Tested with 3D printed specimen of 100% infill; "
            "All testing specimens were printed under the following conditions:; "
            "nozzle temperature = 205 °C, printing speed = 60 mm/s, build plate temperature = 40 °C, infill = 100%"
        ]
        # Only what no test piece changes is kept.
        assert xy(ABS) == {"melt_flow_rate": 13.8}
        assert len(ABS["excluded"]) == 8

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(ABS, "Overture"), fixture("overture-abs.txt")) == []


class TestASheetWithAnotherProductsTables:
    def test_keeps_its_own_tables_and_lists_the_other_products_rows(self) -> None:
        assert MATTE["density"] == 1.3
        assert xy(MATTE)["tensile_strength"] == 20.9
        assert len(MATTE["measurements"]) == 10
        assert (
            "(from the sheet's (Carbon Fiber) table) Density ISO 1183, GB/T 1033 1.31 (g/cm3 at 21.5˚C)"
            in (MATTE["unparsed"])
        )
        assert len(MATTE["unparsed"]) == 11

    def test_quotes_the_first_statement_of_how_pieces_were_printed(self) -> None:
        specimen = MATTE["specimen"]
        assert specimen is not None
        assert "nozzle temperature = 220 °C" in specimen["source_quote"]

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(MATTE, "Overture"), fixture("overture-matte-pla.txt")) == []


class TestAVersion52Sheet:
    def test_gives_its_settings_with_drying(self) -> None:
        assert PETG["version"] == "5.2 Dec 2025"
        assert PETG["nozzle"] == {"min": 230, "max": 260}
        assert PETG["bed"] == {"min": 65, "max": 70}
        assert PETG["print_speed"] == {"min": None, "max": 300}
        assert PETG["drying"] == {"temperature": 60, "hours": 5}

    def test_keeps_x_y_and_z_apart(self) -> None:
        moduli = {
            result["direction"]: result["value"]
            for result in PETG["measurements"]
            if result["property"] == "flexural_modulus"
        }
        assert moduli == {"XY": 2277.3, "Z": 1958.72}

    def test_lists_a_row_whose_digits_the_pdf_split(self) -> None:
        assert "Young’s modulus (Z) ISO 527, GB/T 1040 2200.1 ± 5 2.4 (MPa)" in PETG["unparsed"]
        assert "Charpy impact strength (X-Y) ISO 179, GB/T 1043 20.2 ± 3. 4 (kJ/㎡ )" in PETG["unparsed"]
        assert len(PETG["unparsed"]) == 5
        assert len(PETG["measurements"]) == 10

    def test_passes_the_checks_against_its_own_text(self) -> None:
        assert check(record_of(PETG, "Overture"), fixture("overture-petg.txt")) == []


def test_reads_a_dry_table_as_dry_and_lists_a_wet_ones_rows() -> None:
    text = in_range(fixture("overture-abs.txt")).replace(
        "Mechanical Properties\n", "Mechanical Properties (Dry State)\n", 1
    )
    dry = read_overture(text)
    assert dry is not None
    assert {result["conditioning"] for result in dry["measurements"] if result["property"] == "tensile_strength"} == {
        "dry"
    }
    wet = read_overture(text.replace("(Dry State)", "(Wet Status)"))
    assert wet is not None
    assert "tensile_strength" not in values(wet)
    assert (
        "(from the sheet's (Wet Status) table) Tensile strength (Z) ISO 527, GB/T 1040 21.3 ± 0.6 (MPa)"
        in (wet["unparsed"])
    )
    assert {held["reason"] for held in wet["held_back"]} == {
        "from the sheet's (Wet Status) table: the dry results are read"
    }


def test_pieces_printed_a_few_degrees_past_the_range_keep_their_results() -> None:
    text = fixture("overture-abs.txt").replace("nozzle temperature = 205 °C", "nozzle temperature = 270 °C")
    reading = read_overture(text)
    assert reading is not None
    assert reading["specimen"] is not None
    assert "tensile_strength" in values(reading)
    too_hot = read_overture(text.replace("= 270 °C", "= 271 °C"))
    assert too_hot is not None
    assert too_hot["specimen"] is None


def test_pieces_printed_exactly_the_margin_from_a_decimal_bound_keep_their_results() -> None:
    text = (
        fixture("overture-abs.txt")
        .replace("nozzle temperature = 205 °C", "nozzle temperature = 251.1 °C")
        .replace("Nozzle temperature 245 - 265", "Nozzle temperature 256.1 - 265")
    )
    reading = read_overture(text)
    assert reading is not None
    assert reading["nozzle"] == {"min": 256.1, "max": 265}
    assert reading["specimen"] is not None


def test_a_row_split_from_its_value_is_not_joined() -> None:
    text = in_range(fixture("overture-abs.txt")).replace(
        "Tensile strength (Z) ISO 527, GB/T 1040 21.3 ± 0.6 (MPa)",
        "Tensile strength (Z\n) ISO 527, GB/T 1040 21.3 ± 0.6 (MPa)",
    )
    reading = read_overture(text)
    assert reading is not None
    assert ("tensile_strength", "Z") not in {
        (result["property"], result["direction"]) for result in reading["measurements"]
    }
    assert reading["unparsed"] == ["Tensile strength (Z"]


def test_a_sheet_carrying_a_second_undrawn_statement_of_its_pieces_is_not_read() -> None:
    # TPU 2.0's text layer holds an older sheet's rows, and its own statement apart from its heading.
    text = fixture("overture-abs.txt") + (
        "\nnozzle temperature = 240 °C, printing speed = 30 mm/s, build plate temperature = 35 °C, infill = 100%"
    )
    assert read_overture(text) is None


def test_a_result_needs_the_sheets_statement_that_its_pieces_were_printed_or_its_direction() -> None:
    text = re.sub(r"All testing specimens were printed.*\nnozzle temperature = .*\n", "", fixture("overture-abs.txt"))
    assert text != fixture("overture-abs.txt")
    reading = read_overture(text)
    assert reading is not None
    assert reading["specimen"] is None
    # Without the statement to doubt, a row naming the direction its piece was printed in is kept.
    assert ("XY", 25.1) in {
        (r["direction"], r["value"]) for r in reading["measurements"] if r["property"] == "tensile_strength"
    }
    # One naming no direction is labelled as the sheet not saying how its piece was made.
    assert made(reading) == {"Vicat Softening temperature* ISO 306 GB/T 1633 103.4 (˚C)": None}
    assert reading["excluded"] == []


def test_a_sheet_without_its_title_line_is_named_by_its_opening_sentence() -> None:
    # Rock PLA's sheet has no "OVERTURE … TECHNICAL DATA SHEET" line.
    rock = read("overture-rock-pla.txt")
    assert rock["title"] == "Rock PLA"
    assert rock["version"] == "5.1 August 2024"
    assert rock["density"] == 1.37
    assert rock["nozzle"] == {"min": 190, "max": 230}
    assert {(r["property"], r["direction"]): r["value"] for r in rock["measurements"]}[
        ("tensile_strength", "Z")
    ] == 16.6
    assert rock["unparsed"] == []
    assert check(record_of(rock, "Overture"), fixture("overture-rock-pla.txt")) == []


def test_another_makers_sheet_is_not_overtures() -> None:
    assert read_overture(fixture("fiberlogy-abs.txt")) is None
    assert read_overture(fixture("bambu-v3.txt")) is None


def test_a_row_whose_value_the_pdf_split_into_two_numbers_is_listed() -> None:
    row = "Notched Charpy impact strength (X-Y) ISO 179, GB/T 1043 4.85 ± 0. 35 (kJ/㎡)"
    text = fixture("overture-abs.txt").replace(
        "Notched Charpy impact strength (X-Y) ISO 179, GB/T 1043 2.6 ± 0.4 (kJ/㎡)", row
    )
    assert row in text
    reading = read_overture(text)
    assert reading is not None
    assert not {"impact_strength", "impact_strength_notched"} & set(values(reading))
    assert row in reading["unparsed"]


class TestTheReadersDoubt:
    def test_is_taken_from_the_sheets_text_alone(self) -> None:
        assert doubts(fixture("overture-abs.txt"))
        assert not doubts(in_range(fixture("overture-abs.txt")))
        # A statement with no temperature to doubt, or no statement at all.
        assert not doubts(
            fixture("overture-abs.txt").replace("nozzle temperature = 205 °C", "nozzle temperature = hot")
        )
        assert not doubts(re.sub(r"All testing specimens were printed.*\n", "", fixture("overture-abs.txt")))

    def test_holds_back_a_directed_result_in_the_checks_however_the_record_was_made(self) -> None:
        # A record that kept ABS's directed results, as one made without the reader's doubt would.
        text = fixture("overture-abs.txt")
        reading = read_overture(re.sub(r"All testing specimens were printed.*\nnozzle temperature = .*\n", "", text))
        record = record_of(reading, "Overture")
        tensile = next(r for r in record["measurements"] if r["property"] == "tensile_strength")
        assert tensile["direction"] == "XY"
        assert check(record, text) == []
        reasons = {
            problem.quote: problem.reason for problem in verdict(record, text, None, DOUBTS["Overture"]).problems
        }
        assert reasons[tensile["source_quote"]] == (
            "it depends on its test piece, and its reader doubts how the sheet says they were printed"
        )
        assert check(record, in_range(text), None, DOUBTS["Overture"]) == []

    def test_holds_back_a_result_whose_record_quotes_the_doubted_statement_as_its_specimen(self) -> None:
        text = fixture("overture-abs.txt")
        printed = read_overture(in_range(text))
        assert printed is not None
        record = record_of(printed, "Overture")
        assert record["specimen"] is not None
        record["specimen"]["source_quote"] = record["specimen"]["source_quote"].replace("250 °C", "205 °C")
        failed = {problem.quote for problem in check(record, text, None, DOUBTS["Overture"])}
        assert next(r for r in record["measurements"] if r["property"] == "tensile_strength")["source_quote"] in failed
        assert check(record, text) == []
