import copy
import json
from typing import Literal

import pytest

from catalog.datasheets.checks import (
    DOUBTED,
    OfdbFilament,
    OfdbResult,
    Problem,
    _agrees,
    _bound_problems,
    _direction_problems,
    _dropped,
    _dropped_parts,
    _failed_itself,
    _pm_problem,
    _rigid_problem,
    _same_result,
    _specimen_problems,
    _specimen_state,
    _unfilled_problem,
    _unit_problem,
    _value_problem,
    check,
    compositions,
    hold_back,
    verdict,
)
from catalog.datasheets.layout import Item
from catalog.datasheets.pdf import sha256, text_of
from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.record import DatasheetRecord, Made, Measurement
from catalog.datasheets.rows import Result
from catalog.datasheets.vocabulary import BELOW_FREEZING
from tests.helpers import FIXTURES, fixture, pdf, record_of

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

    def test_pass_settings_of_high_and_low_temperature_filaments_and_a_temperature_a_degree_or_two_out(self) -> None:
        record = abs_()
        # PCL's nozzle, PEEK's and PEI 1010's bed, all real; and a nozzle 2 °C past what one can be.
        for nozzle, bed in [((75, 85), (0, 50)), ((450, 520), (120, 160)), ((58, 552), (0, 182))]:
            record["nozzle"] = {"min": nozzle[0], "max": nozzle[1]}
            record["bed"] = {"min": bed[0], "max": bed[1]}
            assert reasons(record) == []
        record["nozzle"] = {"min": 200, "max": 553}
        assert reasons(record) == ["553 is outside 60 to 550"]

    def test_a_temperature_result_a_degree_or_two_out_passes_and_any_other_does_not(self) -> None:
        assert _bound_problems("heat_deflection_18", 351.5, "°C") == []
        assert _bound_problems("heat_deflection_18", 353, "°C") == ["353 °C is outside 20 to 350"]
        assert _bound_problems("tensile_strength", 251, "MPa") == ["251 MPa is outside 1 to 250"]

    def test_fail_a_result_the_open_filament_database_gives_otherwise(self) -> None:
        ofdb: OfdbFilament = {
            "mechanical": [{"property": "tensile_strength", "direction": "XY", "value": 35, "unit": "MPa"}]
        }
        assert [problem.reason for problem in check(abs_(), SHEET, ofdb)] == ["the Open Filament Database gives 35 MPa"]
        ofdb = {"mechanical": [{"property": "tensile_strength", "direction": "XY", "value": 33, "unit": "MPa"}]}
        assert check(abs_(), SHEET, ofdb) == []

    @pytest.mark.parametrize("made", ["moulded", "annealed", None])
    def test_pass_a_result_from_other_pieces_than_printed_whatever_the_database_gives(self, made: Made | None) -> None:
        record = abs_()
        tensile_xy(record)["made"] = made
        ofdb: OfdbFilament = {
            "mechanical": [{"property": "tensile_strength", "direction": "XY", "value": 35, "unit": "MPa"}]
        }
        # The database's results are from printed pieces; these were made otherwise, or not said.
        assert check(record, None, ofdb) == []

    def test_a_result_agrees_with_the_databases_as_one_rounds_the_other_or_a_temperature_within_two_degrees(
        self,
    ) -> None:
        assert _agrees(33, 33.4, "MPa")
        assert _agrees(33.25, 33.2, "MPa")
        assert not _agrees(33, 33.6, "MPa")
        assert not _agrees(33.1, 33.4, "MPa")
        assert _agrees(60, 62, "°C")
        assert _agrees(60, 58.5, "°C")
        assert not _agrees(60, 63, "°C")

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
        melt = first(record, "melt_flow_rate")
        melt.update({"value": 34.2, "plus_minus": None, "source_quote": quote})
        assert reasons(record, f"{SHEET}\n{quote}") == ["34.2 is in the quote, but not as its result"]
        # As the bound it is, it passes.
        melt.update({"value": None, "low": 34.2, "high": None})
        assert reasons(record, f"{SHEET}\n{quote}") == []

    def test_fail_a_range_or_bound_the_quote_does_not_give(self) -> None:
        record = abs_()
        quote = "Melt Index 210 °C, 2.16 kg 30-35 g/10 min"
        melt = first(record, "melt_flow_rate")
        melt.update({"value": None, "plus_minus": None, "source_quote": quote, "low": 30, "high": 35})
        assert reasons(record, f"{SHEET}\n{quote}") == []
        melt.update({"high": 36})
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not give 30 to 36"]
        melt.update({"low": None, "high": 35})
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not give < 35"]
        melt.update({"low": 30, "high": None})
        assert reasons(record, f"{SHEET}\n{quote}") == ["the quote does not give > 30"]
        melt.update({"low": None, "high": None})
        assert reasons(record, f"{SHEET}\n{quote}") == ["it has neither a value nor a range"]
        melt.update({"low": 35, "high": 30})
        assert "its lowest, 35, is above its highest, 30" in reasons(record, f"{SHEET}\n{quote}")

    def test_fail_a_range_given_a_plus_minus(self) -> None:
        record = abs_()
        quote = "Melt Index 210 °C, 2.16 kg 30-35 g/10 min"
        melt = first(record, "melt_flow_rate")
        melt.update({"value": None, "plus_minus": 1, "source_quote": quote, "low": 30, "high": 35})
        assert "± 1 is larger than the value" in reasons(record, f"{SHEET}\n{quote}")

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
            "it is labelled printed, and neither the sheet nor its row says so"
        }
        # Properties of the plastic itself need no test piece.
        assert failed.isdisjoint({"melt_flow_rate", "melting_temperature", "water_absorption"})
        held = hold_back(record, check(record, sheet))
        assert sorted(r["property"] for r in held["measurements"]) == [
            "melt_flow_rate",
            "melting_temperature",
            "water_absorption",
        ]
        # Labelled as not said, as its reader labels it, it passes.
        for result in record["measurements"]:
            result["made"] = None
        assert check(record, sheet) == []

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
            "it is labelled printed, and the sheet says its pieces were injection moulded"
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

    def test_a_result_labelled_printed_fails_on_a_sheet_that_says_its_pieces_were_moulded(self) -> None:
        (problem,) = _specimen_problems(self.result("tensile_strength", "Z"), False, True, True)
        assert problem.kind == "failed_check"
        assert problem.reason == "it is labelled printed, and the sheet says its pieces were injection moulded"

    def test_a_result_labelled_printed_fails_when_neither_the_sheet_nor_its_row_says_so(self) -> None:
        # A result read before results were labelled is labelled printed.
        (problem,) = _specimen_problems(self.result("tensile_strength", None), False, False, False)
        assert (problem.kind, problem.reason) == (
            "failed_check",
            "it is labelled printed, and neither the sheet nor its row says so",
        )

    def test_a_result_labelled_not_said_passes_and_moulded_or_annealed_only_where_the_sheet_says_so(self) -> None:
        result = self.result("tensile_strength", None)
        assert _specimen_problems({**result, "made": None}, False, False, False, "nothing") == []
        moulded: Measurement = {**result, "made": "moulded"}
        assert _specimen_problems(moulded, False, True, True, "injection moulded") == []
        assert [p.reason for p in _specimen_problems(moulded, False, False, False, "printed")] == [
            "it is labelled moulded, and the sheet does not say its pieces were injection moulded"
        ]
        annealed: Measurement = {**result, "made": "annealed"}
        assert _specimen_problems(annealed, True, False, False, "Annealed 4h @ 90°C") == []
        assert [p.reason for p in _specimen_problems(annealed, True, False, False, "printed")] == [
            "it is labelled annealed, and the sheet does not say its pieces were annealed"
        ]
        # Without the sheet's text there is nothing to check a label against.
        assert _specimen_problems(annealed, True, False, False, None) == []


STATED = [Result(45, 2, "MPa"), Result(30, None, "kJ/m²")]


class TestTheStepsOfTheChecks:
    def test_a_value_is_one_a_result_the_quote_states_or_a_number_that_is_only_in_it(self) -> None:
        assert _value_problem(STATED, "45 ± 2 MPa", 45) is None
        assert _value_problem(STATED, "45 ± 2 MPa, 7 kg", 7) == "7 is in the quote, but not as its result"
        assert _value_problem(STATED, "45 ± 2 MPa", 9) == "the quote does not hold 9"

    def test_a_plus_minus_and_a_unit_are_those_of_a_candidate_result(self) -> None:
        assert _pm_problem(STATED, None) is None
        assert _pm_problem(STATED, 2) is None
        assert _pm_problem(STATED, 3) == "the quote does not hold ± 3"
        assert _pm_problem([Result(30, None, "MPa")], 2) == "the quote does not hold ± 2"
        assert _unit_problem(STATED, "kJ/m2") is None
        assert _unit_problem(STATED, "°C") == "the quote does not give the unit °C"

    def test_a_direction_is_one_the_quote_says(self) -> None:
        assert _direction_problems(None, "") == []
        assert _direction_problems("XY", "Horizontal 45 MPa") == []
        assert _direction_problems("XY", "45 MPa") == ["the quote does not say X-Y"]
        # kexcelled heads its flat column "X,Y-axis".
        assert _direction_problems("XY", "Tensile strength | (Mpa) | 32~36 | X,Y-axis") == []
        assert _direction_problems("Z", "Z 45 MPa") == []
        assert _direction_problems("Z", "Zeta 45 MPa") == ["the quote does not say Z"]
        # 3DXTech's pieces: Flat and Edge are loaded along their layers, Vertical ones upright.
        assert _direction_problems("XY", "Tensile Strength ASTM D638 Flat MPa 41") == []
        assert _direction_problems("XY", "Flexural Modulus ASTM D790 GPa 2.8 | Edge") == []
        assert _direction_problems("Z", "Tensile Strength ASTM D638 Vertical MPa 23") == []
        # Prusament's "Vertical xz" pieces stand on edge: not Z.
        assert _direction_problems("Z", "Vertical xz 45 MPa") == ["the quote does not say Z"]
        # 3D-Fuel names its orientations as ISO/ASTM 52921 does: "ZX" stands upright.
        assert _direction_problems("Z", "Tensile Strength, psi (MPa) | ZX Axis | (24) | D638") == []
        assert _direction_problems("Z", "Tensile Strength, psi (MPa) | ZX AXIS | (24) | D638") == []
        assert _direction_problems("Z", "Tensile strength ZX axis | 24 | MPa | ASTM D638") == []
        assert _direction_problems("Z", "Wytrzymałość na rozciąganie oś ZX | 24 | MPa | ASTM D638") == []
        # YX pieces lie on their edge: not Z.
        assert _direction_problems("Z", "Tensile strength YX axis | 31 | MPa | ASTM D638") == [
            "the quote does not say Z"
        ]
        assert _direction_problems("Z", "Wytrzymałość na rozciąganie oś YX | 31 | MPa") == ["the quote does not say Z"]

    def test_a_property_is_known_in_its_unit_and_within_its_bounds(self) -> None:
        assert _bound_problems("tensile_strength", 45, "MPa") == []
        assert _bound_problems("bogus", 45, "MPa") == ["bogus is not a property these checks know"]
        assert _bound_problems("tensile_strength", 45, "%") == ["tensile_strength should be in MPa, not %"]
        assert _bound_problems("tensile_strength", 900, "MPa") == ["900 MPa is outside 1 to 250"]
        assert _bound_problems("tensile_strength", 0.5, "MPa") == ["0.5 MPa is outside 1 to 250"]

    def test_a_modulus_below_a_rigid_plastics_is_an_elastomers(self) -> None:
        def modulus(value: float | None, low: float | None = None, high: float | None = None) -> Measurement:
            return {**first(abs_(), "tensile_modulus"), "value": value, "low": low, "high": high}

        pla: OfdbFilament = {"material": "PLA"}
        assert _rigid_problem(modulus(3.8), pla) == (
            "3.8 MPa is below any rigid plastic's modulus, and PLA is not an elastomer"
        )
        assert _rigid_problem(modulus(None, 35, 45), {"material": "PP"}) == (
            "35 MPa is below any rigid plastic's modulus, and PP is not an elastomer"
        )
        assert _rigid_problem(modulus(None, None, 40), pla) is not None
        assert _rigid_problem(modulus(100), pla) is None
        assert _rigid_problem(modulus(4.4), {"material": "TPU"}) is None
        assert _rigid_problem(modulus(90), {"material": "PEBA"}) is None
        # Without the database's material, no floor; nor for any other property.
        assert _rigid_problem(modulus(3.8), None) is None
        assert _rigid_problem(modulus(3.8), {"material": None}) is None
        assert _rigid_problem({**modulus(3.8), "property": "tensile_strength"}, pla) is None

    def test_hold_back_a_rigid_plastics_misprinted_modulus(self) -> None:
        record = abs_()
        result = first(record, "tensile_modulus")
        ofdb: OfdbFilament = {"material": "ABS"}
        assert check(record, None, ofdb) == []
        result["value"] = 2.01
        floor = "2.01 MPa is below any rigid plastic's modulus, and ABS is not an elastomer"
        assert ("tensile_modulus", floor) in [(problem.field, problem.reason) for problem in check(record, None, ofdb)]
        assert floor not in [problem.reason for problem in check(record, None, {"material": "TPU"})]

    def test_a_modulus_above_an_unfilled_materials_is_a_filled_grades(self) -> None:
        def modulus(value: float | None, low: float | None = None, high: float | None = None) -> Measurement:
            return {**first(abs_(), "tensile_modulus"), "value": value, "low": low, "high": high}

        abs_ofdb: OfdbFilament = {"material": "ABS"}
        assert _unfilled_problem(modulus(25000), abs_ofdb, filled=False) == (
            "25000 MPa is above any unfilled ABS's modulus, and nothing says it is filled"
        )
        assert _unfilled_problem(modulus(None, 4200, 4600), {"material": "PC"}, filled=False) is not None
        assert _unfilled_problem(modulus(2300), {"material": "TPU"}, filled=False) is not None
        assert _unfilled_problem(modulus(4500), abs_ofdb, filled=False) is None
        assert _unfilled_problem(modulus(5100), {"material": "PLA"}, filled=False) is None
        # A filled grade's, a material with no ceiling, no material, or another property: no ceiling.
        assert _unfilled_problem(modulus(25000), abs_ofdb, filled=True) is None
        assert _unfilled_problem(modulus(25000), {"material": "PEBA-X"}, filled=False) is None
        assert _unfilled_problem(modulus(25000), None, filled=False) is None
        assert _unfilled_problem({**modulus(25000), "property": "tensile_strength"}, abs_ofdb, filled=False) is None

    def test_the_name_title_or_text_says_a_filament_is_filled(self) -> None:
        record = abs_()
        first(record, "tensile_modulus")["value"] = 9000
        ceiling = "9000 MPa is above any unfilled ABS's modulus, and nothing says it is filled"

        def reasons(text: str | None, name: str = "ABS") -> list[str]:
            return [problem.reason for problem in check(record, text, {"material": "ABS", "name": name})]

        assert ceiling in reasons(None)
        assert ceiling in reasons("Glass transition 105 °C. Print on a glass bed.")
        assert ceiling not in reasons(None, "ABS-CF")
        assert ceiling not in reasons(None, "PC Blend HT LCF")
        assert ceiling not in reasons(None, "PA12 3DXStat ESD")
        assert ceiling not in reasons("RigidX is a carbon fiber-reinforced PETG filament")
        assert ceiling not in reasons("Incorporates ceramic filler")
        record["sheet"]["title"] = "ABS GF30"
        assert ceiling not in reasons(None)

    def test_the_databases_result_is_for_the_same_property_direction_and_unit(self) -> None:
        ours = tensile_xy(abs_())

        def theirs(direction: str | None = "XY", property: str = "tensile_strength", unit: str = "MPa") -> OfdbResult:
            return {"property": property, "direction": direction, "value": 1.0, "unit": unit}

        assert _same_result(theirs(), ours)
        assert not _same_result(theirs(direction="Z"), ours)
        assert not _same_result(theirs(property="tensile_modulus"), ours)
        assert not _same_result(theirs(unit="kPa"), ours)
        # A direction the database does not know is no direction.
        assert _same_result(theirs(direction="unknown"), {**ours, "direction": None})
        # A result from annealed pieces is compared with one the database says was annealed too.
        baked: OfdbResult = {**theirs(), "specimen": {"conditioning": "annealed and dried at 80 °C for 12 h"}}
        assert _same_result(baked, {**ours, "made": "annealed"})
        assert not _same_result(theirs(), {**ours, "made": "annealed"})
        assert not _same_result({**baked, "specimen": {"conditioning": "not annealed"}}, {**ours, "made": "annealed"})

    def test_a_specimen_is_printed_unless_its_reader_doubts_the_sheet_and_doubt_comes_with_moulding(self) -> None:
        record = abs_()
        record["specimen"] = {"process": "printed", "source_quote": "printed"}
        assert _specimen_state(record, None, None) == (True, False, False)
        assert _specimen_state(record, "printed", lambda _: False) == (True, False, False)
        assert _specimen_state(record, "printed", lambda _: True) == (False, True, False)
        assert _specimen_state(record, "injection moulded", None) == (True, True, True)
        record["specimen"] = None
        assert _specimen_state(record, "printed", None) == (False, False, False)

    def test_a_part_of_a_failed_setting_is_dropped_with_it_unless_it_failed_itself(self) -> None:
        record = abs_()
        record["bed"] = {"min": 200, "max": 90}
        record["drying"] = {"temperature": 500, "hours": 4}
        failed = {
            "bed": [Problem("bed", None, "200 is outside 0 to 180", value=200)],
            "drying_temperature": [Problem("drying_temperature", None, "500 is outside 30 to 150", value=500)],
        }
        assert _dropped_parts(record, failed) == [
            ("bed", "bed", 200),
            ("bed", "bed", 90),
            ("drying_temperature", "drying_temperature", 500),
            ("drying_temperature", "drying_hours", 4),
        ]
        assert _dropped_parts(record, {}) == []
        assert _failed_itself(failed["bed"], "bed", 200)
        assert not _failed_itself(failed["bed"], "bed", 90)
        assert _dropped("bed", "bed", 90, failed["bed"]) == {
            "property": "bed",
            "direction": None,
            "value": 90,
            "plus_minus": None,
            "unit": "°C",
            "source_quote": None,
            "reason": "dropped with the rest of its bed setting: 200 is outside 0 to 180",
            "kind": "failed_check",
        }


class TestWhatItIsMadeOf:
    """Check 6: what a filament is made of is in a Composition row naming that material."""

    sheet = SHEET.replace("Odor Odorless", "Odor Odorless\nComposition Acrylonitrile - butadiene - styrene")

    def test_passes_a_material_its_composition_row_names(self) -> None:
        record = abs_()
        record["made_of"] = "ABS"
        assert check(record, self.sheet) == []

    def test_holds_back_one_no_row_names(self) -> None:
        record = abs_()
        record["made_of"] = "HIPS"
        for text in (self.sheet, SHEET):
            assert reasons(record, text) == ["no Composition row in the sheet says it is made of HIPS"]
        held = hold_back(record, check(record, SHEET))
        assert held["made_of"] is None
        made_of = [(h["value"], h["kind"]) for h in held["held_back"] if h["property"] == "made_of"]
        assert made_of == [(None, "failed_check")]

    def test_without_the_sheet_it_is_unchecked(self) -> None:
        record = abs_()
        record["made_of"] = "ABS"
        found = verdict(record, None)
        assert found.problems == []
        assert "made of ABS" in found.unchecked

    def test_reads_a_column_first_sheet_by_its_rows_never_by_the_next_line(self) -> None:
        # Bambu Lab's newer template sets "Composition" and "PETG" in columns, with "Skin Hazards"
        # on the line between them in its text: its layout pairs Composition with PETG.
        text = fixture("bambu-tds-petg-matte.txt")
        items: list[Item] = json.loads((FIXTURES / "bambu-tds-petg-matte.items.json").read_text(encoding="utf-8"))
        assert "Composition\nSkin Hazards\nPETG" in text
        assert compositions(text, items) == ["PETG"]
        record = abs_()
        record["made_of"] = "PETG"
        assert check(record, text, items=items) == check({**abs_()}, text, items=items)
        assert verdict(record, text, items=items).problems == check(abs_(), text, items=items)
        # Never the next line; and without the layout, no row names it.
        record["made_of"] = "Skin Hazards"
        assert (
            reasons_with(record, text, items)[-1] == "no Composition row in the sheet says it is made of Skin Hazards"
        )
        record["made_of"] = "PETG"
        assert reasons_with(record, text, None)[-1] == "no Composition row in the sheet says it is made of PETG"

    def test_reads_an_inline_row_from_the_text(self) -> None:
        assert compositions("Odor Odorless\nComposition Polylactic acid\nSkin Hazards No") == ["Polylactic acid"]

    def test_reads_prusaments_chemical_name_inline_or_wrapped(self) -> None:
        assert compositions("Trade Name Prusament PETG\nChemical Name Polyethylene Terephthalate\nUsage FDM") == [
            "Polyethylene Terephthalate"
        ]
        assert compositions("Chemical Name\nPolypropylene filled with Glass Fiber\nUsage FDM") == [
            "Polypropylene filled with Glass Fiber"
        ]
        # A label with no value: the next row is none of its.
        assert compositions("Chemical Name\nUsage FDM/FFF 3D printing") == []
        # Any space but a line's end between the label and its value.
        assert compositions("Chemical Name\u00a0Polypropylene\nComposition\u00a0PLA") == ["PLA", "Polypropylene"]


def reasons_with(record: DatasheetRecord, text: str, items: list[Item] | None) -> list[str]:
    return [problem.reason for problem in check(record, text, items=items)]


def test_an_impact_strength_below_freezing_is_held_back_whatever_read_it() -> None:
    record = abs_()
    quote = "Impact strength 9.2 kJ/m2 ISO 179 -30 °C"
    cold: Measurement = {
        **first(record, "impact_strength"),
        "direction": None,
        "value": 9.2,
        "plus_minus": None,
        "source_quote": quote,
    }
    record["measurements"] = [cold]
    problems = [each for each in check(record, None) if each.reason == BELOW_FREEZING]
    assert [(each.field, each.quote, each.kind) for each in problems] == [
        ("impact_strength", quote, "excluded_by_rule")
    ]
    out = hold_back(record, problems)
    assert out["measurements"] == []
    assert out["held_back"][-1]["reason"] == BELOW_FREEZING


def test_an_izod_result_may_be_per_metre_of_notch_and_no_other_may() -> None:
    assert _bound_problems("izod_impact_strength_notched", 16, "J/m") == []
    assert _bound_problems("izod_impact_strength", 5, "kJ/m2") == []
    assert _bound_problems("izod_impact_strength_notched", 6, "J/m") == ["6 J/m is outside 10 to 1500"]
    assert _bound_problems("impact_strength", 16, "J/m") == ["impact_strength should be in kJ/m2, not J/m"]
