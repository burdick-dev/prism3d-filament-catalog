import copy
from typing import Literal

import pytest

from catalog.datasheets.checks import DOUBTED, OfdbFilament, _specimen_problems, check, hold_back, verdict
from catalog.datasheets.pdf import sha256, text_of
from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.record import DatasheetRecord, Measurement
from catalog.datasheets.specimens import MOULDED
from tests.helpers import fixture, pdf, record_of

SHEET = fixture("bambu-v3.txt")


def abs_() -> DatasheetRecord:
    """The ABS sheet as the scraper records it."""
    return record_of(read_bambu(SHEET), "Bambu Lab", filament="bambu-abs", name="ABS")


def tensile_xy(record: DatasheetRecord) -> Measurement:
    return next(r for r in record["measurements"] if r["property"] == "tensile_strength" and r["direction"] == "XY")


def first(record: DatasheetRecord, property: str) -> Measurement:
    return next(r for r in record["measurements"] if r["property"] == property)


def reasons(record: DatasheetRecord, text: str | None = SHEET) -> list[str]:
    return [problem.reason for problem in check(record, text)]


class TestTheChecks:
    def test_pass_every_value_a_reader_took_from_a_real_sheet(self) -> None:
        assert check(abs_(), SHEET) == []

    def test_fail_a_quote_that_is_not_in_the_sheet(self) -> None:
        record = abs_()
        tensile_xy(record).update(
            {"value": 99, "plus_minus": None, "source_quote": "Tensile Strength (X-Y) ISO 527 99 MPa"}
        )
        assert reasons(record) == ["the quote is not in the sheet"]
        assert reasons(record, None) == []

    def test_fail_a_value_a_pm_a_unit_or_a_direction_its_quote_does_not_hold(self) -> None:
        record = abs_()
        result = tensile_xy(record)
        assert result["source_quote"] == "Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa"
        result.update({"value": 34, "plus_minus": 4, "unit": "°C", "direction": "Z"})
        assert reasons(record) == [
            "the quote does not hold 34",
            "the quote does not hold ± 4",
            "the quote does not give the unit °C",
            "the quote does not say Z",
            "tensile_strength should be in MPa, not °C",
        ]

    def test_take_a_horizontal_column_as_saying_x_y(self) -> None:
        record = abs_()
        header = "Property Horizontal Vertical xz Method"
        row = "Tensile Strength 33 ± 3 MPa ISO 527"
        tensile_xy(record).update({"source_quote": f"{header} | {row}"})
        assert reasons(record, f"{SHEET}\n{header}\n{row}") == []
        tensile_xy(record).update({"source_quote": row})
        assert reasons(record, f"{SHEET}\n{row}") == ["the quote does not say X-Y"]

    def test_read_a_value_written_in_gpa_as_the_mpa_the_record_holds(self) -> None:
        record = abs_()
        quote = "Young's Modulus (X-Y) ISO 527 2.01 GPa"
        tensile_xy(record).update(
            {"property": "tensile_modulus", "value": 2010, "plus_minus": None, "source_quote": quote}
        )
        assert reasons(record, f"{SHEET}\n{quote}") == []

    def test_read_a_value_below_zero_as_below_zero(self) -> None:
        record = abs_()
        quote = "Glass Transition Temperature Tg ISO 11357 °C -31"
        melt = first(record, "melting_temperature")
        melt.update({"property": "glass_transition", "value": -31, "standard": "ISO 11357", "source_quote": quote})
        assert reasons(record, f"{SHEET}\n{quote}") == []
        melt.update({"value": 31})
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not hold 31"]

    def test_fail_a_value_outside_what_the_property_can_be(self) -> None:
        record = abs_()
        quote = "Melt Index 210 °C, 2.16 kg 210 g/10 min"
        first(record, "melt_flow_rate").update({"value": 210, "plus_minus": None, "source_quote": quote})
        assert reasons(record, f"{SHEET}\n{quote}") == ["210 g/10 min is outside 0.1 to 200"]

    def test_fail_a_pm_larger_than_its_value(self) -> None:
        record = abs_()
        quote = "Young's Modulus (Z) ISO 527, GB/T 1040 1230 ± 1430 MPa"
        tensile_xy(record).update(
            {"property": "tensile_modulus", "direction": "Z", "value": 1230, "plus_minus": 1430, "source_quote": quote}
        )
        assert reasons(record, f"{SHEET}\n{quote}") == ["± 1430 is larger than the value"]

    def test_fail_a_setting_outside_what_it_can_be_or_a_range_upside_down(self) -> None:
        record = abs_()
        record["nozzle"] = {"min": 270, "max": 240}
        record["density"] = 10.5
        assert reasons(record) == ["10.5 is outside 0.7 to 5", "its lowest, 270, is above its highest, 240"]

    def test_fail_a_result_the_open_filament_database_gives_otherwise(self) -> None:
        ofdb: OfdbFilament = {
            "mechanical": [{"property": "tensile_strength", "direction": "XY", "value": 35, "unit": "MPa"}]
        }
        assert [problem.reason for problem in check(abs_(), SHEET, ofdb)] == ["the Open Filament Database gives 35 MPa"]
        ofdb = {"mechanical": [{"property": "tensile_strength", "direction": "XY", "value": 33, "unit": "MPa"}]}
        assert check(abs_(), SHEET, ofdb) == []

    @pytest.mark.parametrize("load", ["2.16", "2,16"], ids=["decimal-point", "decimal-comma"])
    def test_fail_a_number_the_quote_gives_as_a_test_condition_not_as_its_result(self, load: str) -> None:
        record = abs_()
        quote = f"Melt Index 210 °C, {load} kg 34.2 g/10 min"
        melt = first(record, "melt_flow_rate")
        melt.update({"value": 2.16, "plus_minus": None, "source_quote": quote})
        # 2.16 and g/10 min are each in the quote, but 2.16 is the test's load in kg, not the result.
        assert reasons(record, f"{SHEET}\n{quote}") == ["2.16 is in the quote, but not as its result"]
        melt.update({"value": 35})
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not hold 35"]
        melt.update({"value": 34.2})
        assert reasons(record, f"{SHEET}\n{quote}") == []

    def test_fail_an_inequality_presented_as_an_exact_measurement(self) -> None:
        record = abs_()
        quote = "Melt Index 210 °C, 2.16 kg > 34.2 g/10 min"
        first(record, "melt_flow_rate").update({"value": 34.2, "plus_minus": None, "source_quote": quote})
        assert reasons(record, f"{SHEET}\n{quote}") == [
            "the quote cannot be taken apart into one result, its unit and its test conditions"
        ]

    def test_fail_an_xy_result_whose_quote_does_not_name_the_direction(self) -> None:
        record = abs_()
        quote = "Tensile Strength ISO 527 33 ± 3 MPa"
        tensile_xy(record)["source_quote"] = quote
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not say X-Y"]

    def test_fail_a_result_with_an_unknown_property_name(self) -> None:
        record = abs_()
        tensile_xy(record)["property"] = "tensile_strenght"
        assert reasons(record) == ["tensile_strenght is not a property these checks know"]

    def test_fail_a_pm_or_unit_that_belongs_to_another_of_the_rows_results(self) -> None:
        record = abs_()
        quote = "Impact Strength (X-Y) ISO 179, GB/T 1043 55.4 ± 3.7 kJ/m²; 17.6 ± 2.2 kJ/m² (notched)"
        result = tensile_xy(record)
        result.update({"property": "impact_strength", "value": 55.4, "plus_minus": 2.2, "unit": "kJ/m2"})
        result["source_quote"] = quote
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not hold ± 2.2"]

    def test_fail_a_result_that_depends_on_its_test_piece_when_neither_the_record_nor_its_row_says_printed(
        self,
    ) -> None:
        record = abs_()
        record["specimen"] = None
        for result in record["measurements"]:
            result["direction"] = None
            result["source_quote"] = result["source_quote"].replace(" (X-Y)", "").replace(" (Z)", "")
        sheet = SHEET.replace(" (X-Y)", "").replace(" (Z)", "")
        failed = {problem.field for problem in check(record, sheet)}
        assert "tensile_strength" in failed
        assert {problem.reason for problem in check(record, sheet)} == {
            "it depends on its test piece, and the record does not say the pieces were printed"
        }
        # Properties of the plastic itself need no test piece.
        assert failed.isdisjoint({"melt_flow_rate", "melting_temperature", "water_absorption"})
        held = hold_back(record, check(record, sheet))
        assert sorted(r["property"] for r in held["measurements"]) == [
            "melt_flow_rate",
            "melting_temperature",
            "water_absorption",
        ]

    def test_pass_a_result_whose_row_names_the_direction_it_was_printed_in(self) -> None:
        record = abs_()
        record["specimen"] = None
        failed = {problem.quote for problem in check(record, SHEET)}
        assert tensile_xy(record)["source_quote"] not in failed
        # Heat deflection and Vicat name no direction.
        assert failed == {
            r["source_quote"] for r in record["measurements"] if r["property"].startswith(("heat", "vicat"))
        }

    def test_fail_a_direction_on_a_sheet_that_says_its_pieces_were_injection_moulded(self) -> None:
        record = abs_()
        record["specimen"] = None
        moulded = f"{SHEET}\nThe above data are obtained based on the injection molding spline test."
        reasons = {problem.quote: problem.reason for problem in check(record, moulded)}
        assert reasons[tensile_xy(record)["source_quote"]] == (
            "it depends on its test piece, and the sheet says the pieces were injection moulded"
        )
        # Properties of the plastic itself need no test piece.
        assert first(record, "melt_flow_rate")["source_quote"] not in reasons

    def test_report_quotes_as_unchecked_not_passed_without_the_sheet(self) -> None:
        record = abs_()
        found = verdict(record, None)
        assert found.problems == []
        specimen = record["specimen"]
        assert specimen is not None
        assert found.unchecked == [r["source_quote"] for r in record["measurements"]] + [specimen["source_quote"]]
        assert verdict(record, SHEET).unchecked == []

    def test_fail_a_sheet_whose_sha256_is_an_empty_files(self) -> None:
        record = abs_()
        record["sheet"]["sha256"] = sha256(b"")
        assert reasons(record) == ["its sha256 is an empty file's, so the sheet read is not pinned"]


class TestHoldingBack:
    def test_keeps_a_record_that_passes_unchanged(self) -> None:
        record = abs_()
        assert hold_back(record, check(record, SHEET)) == record

    def test_moves_a_failed_result_to_unparsed_with_why_and_keeps_the_rest(self) -> None:
        record = abs_()
        tensile_xy(record)["value"] = 34
        held = hold_back(record, check(record, SHEET))
        assert not any(r["property"] == "tensile_strength" and r["direction"] == "XY" for r in held["measurements"])
        assert len(held["measurements"]) == len(record["measurements"]) - 1
        assert (
            "(held back: the quote does not hold 34) Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa"
            in held["unparsed"]
        )
        assert tensile_xy(record)["value"] == 34

    def test_clears_a_failed_setting(self) -> None:
        record = abs_()
        record["fan"] = {"min": 0, "max": 180}
        assert hold_back(record, check(record, SHEET))["fan"] is None

    @pytest.mark.parametrize(
        ("temperature", "hours", "field"),
        [(160, 6, "drying_temperature"), (60, 72, "drying_hours")],
    )
    def test_clears_the_drying_instruction_when_either_value_fails(
        self, temperature: float, hours: float, field: str
    ) -> None:
        record = abs_()
        record["drying"] = {"temperature": temperature, "hours": hours}
        problems = check(record, SHEET)
        assert [problem.field for problem in problems] == [field]
        assert hold_back(record, problems)["drying"] is None

    def test_excludes_results_that_needed_printed_pieces_and_name_no_direction_when_the_specimens_quote_fails(
        self,
    ) -> None:
        record = abs_()
        specimen = record["specimen"]
        assert specimen is not None
        specimen["source_quote"] = "Specimen Printing Conditions; Injection molded"
        undirected = next(
            r for r in record["measurements"] if r["direction"] is None and r["property"] == "heat_deflection_18"
        )
        held = hold_back(record, check(record, SHEET))
        assert held["specimen"] is None
        assert undirected["source_quote"] in held["excluded"]
        assert tensile_xy(record) in held["measurements"]

    def test_leaves_the_record_it_was_given_alone(self) -> None:
        record = abs_()
        tensile_xy(record)["value"] = 34
        before = copy.deepcopy(record)
        hold_back(record, check(record, SHEET))
        assert record == before


def test_a_sheets_sha256_is_of_its_bytes_even_after_its_text_is_read() -> None:
    data = pdf("BT /F1 12 Tf 20 100 Td (Hello) Tj ET")
    before = sha256(data)
    assert "Hello" in text_of(data)
    assert sha256(data) == before


class TestCheckFiveForOneResult:
    def result(self, property: str, direction: Literal["XY", "Z"] | None) -> Measurement:
        return {**first(abs_(), "tensile_strength"), "property": property, "direction": direction}

    def kinds(self, result: Measurement, *, specimen_printed: bool, doubted: bool, moulded: bool) -> list[str]:
        return [p.kind for p in _specimen_problems(result, specimen_printed, doubted, moulded)]

    def test_a_property_that_does_not_depend_on_its_test_piece_has_nothing_to_say(self) -> None:
        result = self.result("melting_temperature", None)
        assert self.kinds(result, specimen_printed=False, doubted=True, moulded=True) == []

    def test_a_sheet_that_says_its_pieces_were_printed_passes_a_result_naming_no_direction(self) -> None:
        result = self.result("tensile_strength", None)
        assert self.kinds(result, specimen_printed=True, doubted=False, moulded=False) == []

    def test_a_direction_stands_for_printed_pieces_unless_the_sheet_doubts_them(self) -> None:
        result = self.result("tensile_strength", "XY")
        assert self.kinds(result, specimen_printed=False, doubted=False, moulded=False) == []
        (doubted,) = _specimen_problems(result, False, True, False)
        assert (doubted.kind, doubted.reason) == ("doubted", DOUBTED)

    def test_a_sheet_that_says_its_pieces_were_moulded_excludes_a_result_naming_a_direction(self) -> None:
        (problem,) = _specimen_problems(self.result("tensile_strength", "Z"), False, True, True)
        assert (problem.kind, problem.reason) == ("excluded_by_rule", MOULDED)

    def test_a_result_naming_no_direction_on_a_sheet_that_does_not_say_is_excluded(self) -> None:
        (problem,) = _specimen_problems(self.result("tensile_strength", None), False, False, False)
        assert problem.kind == "excluded_by_rule"
        assert "does not say the pieces were printed" in problem.reason
