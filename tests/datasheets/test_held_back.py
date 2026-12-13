"""Every value a reader or the checks hold back is kept, one per value, with why and its kind."""

import json
import re

import pytest

from catalog.datasheets.checks import Problem, check, hold_back
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.bambu_tds import read_bambu_tds
from catalog.datasheets.readers.esun import read_esun
from catalog.datasheets.readers.fiberlogy import read_fiberlogy
from catalog.datasheets.readers.overture import read_overture
from catalog.datasheets.readers.polymaker import read_polymaker
from catalog.datasheets.readers.polymaker_layout import read_polymaker_layout
from catalog.datasheets.readers.prusament import read_prusament
from catalog.datasheets.readers.snapmaker import read_snapmaker
from catalog.datasheets.readers.sunlu import read_sunlu
from catalog.datasheets.readers.threedxtech import read_threedxtech
from catalog.datasheets.record import Measurement, Reading, reading
from catalog.datasheets.results import NOT_EXACT, keep, stated, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.specimens import MOULDED, NOT_SAID, keep_printed
from tests.helpers import FIXTURES, fixture, record_of


def items(name: str) -> list[Item]:
    found: list[Item] = json.loads((FIXTURES / f"{name}.items.json").read_text(encoding="utf-8"))
    return found


def readings() -> dict[str, Reading | None]:
    return {
        "overture-abs": read_overture(fixture("overture-abs.txt")),
        "overture-matte-pla": read_overture(fixture("overture-matte-pla.txt")),
        "overture-petg": read_overture(fixture("overture-petg.txt")),
        "prusament-petg": read_prusament(fixture("prusament-petg.txt")),
        "prusament-pp-gf": read_prusament(fixture("prusament-pp-gf.txt")),
        "prusament-tpu-95a": read_prusament(fixture("prusament-tpu-95a.txt")),
        "snapmaker-abs": read_snapmaker(fixture("snapmaker-abs.txt")),
        "snapmaker-petg-hf": read_snapmaker(fixture("snapmaker-petg-hf.txt")),
        "snapmaker-tpu-90a": read_snapmaker(fixture("snapmaker-tpu-90a.txt")),
        "fiberlogy-abs": read_fiberlogy(fixture("fiberlogy-abs.txt")),
        "fiberlogy-pp": read_fiberlogy(fixture("fiberlogy-pp.txt")),
        "esun-abs": read_esun(fixture("esun-abs.txt"), items("esun-abs")),
        "esun-petg-basic": read_esun(fixture("esun-petg-basic.txt"), items("esun-petg-basic")),
        "esun-pla-metal": read_esun(fixture("esun-pla-metal.txt"), items("esun-pla-metal")),
        "polymaker-copa": read_polymaker(fixture("polymaker-copa.txt")),
        "polymaker-polylite-abs": read_polymaker(fixture("polymaker-polylite-abs.txt")),
        "polymaker-asa": read_polymaker_layout(fixture("polymaker-asa.txt"), items("polymaker-asa")),
        "polymaker-ht-pla-pro": read_polymaker_layout(
            fixture("polymaker-ht-pla-pro.txt"), items("polymaker-ht-pla-pro")
        ),
        "bambu-tds-petg-matte": read_bambu_tds(fixture("bambu-tds-petg-matte.txt"), items("bambu-tds-petg-matte")),
        "sunlu-pla-glow": read_sunlu(fixture("sunlu-pla-glow.txt")),
        "3dxtech-peek": read_threedxtech(fixture("3dxtech-peek.txt")),
    }


READINGS = readings()


@pytest.mark.parametrize("name", list(READINGS))
def test_every_row_left_out_or_not_read_is_held_back_with_why(name: str) -> None:
    read = READINGS[name]
    assert read is not None
    quotes = [held["source_quote"] or "" for held in read["held_back"]]
    for row in read["unparsed"] + read["excluded"]:
        if re.match(r"\(held back: its pieces were printed at", row):
            # The statement of how the pieces were printed, doubted: the results it would prove are
            # held back instead.
            continue
        bare = re.sub(
            r"^\((?:repeated|Vertical xz|only the notched[^)]*|not read: [^)]*|from the sheet's \([^)]*\) table)\) ",
            "",
            row,
        )
        assert any(bare in quote for quote in quotes), row
    assert all(held["reason"] for held in read["held_back"])


def test_overtures_abs_results_are_doubted_with_the_temperature_its_pieces_were_printed_at() -> None:
    read = READINGS["overture-abs"]
    assert read is not None
    assert {held["kind"] for held in read["held_back"]} == {"doubted"}
    tensile = next(
        held for held in read["held_back"] if (held["property"], held["direction"]) == ("tensile_strength", "XY")
    )
    assert tensile == {
        "property": "tensile_strength",
        "direction": "XY",
        "value": 25.1,
        "plus_minus": 0.5,
        "unit": "MPa",
        "source_quote": "Tensile strength (X-Y) ISO 527, GB/T 1040 25.1 ± 0.5 (MPa)",
        "reason": "it depends on its test piece, and its reader doubts the sheet's word that they were printed: "
        "at 205 °C, outside the 245–265 °C it recommends",
        "kind": "doubted",
    }


def test_another_products_table_is_held_back_by_a_rule_with_its_values() -> None:
    read = READINGS["overture-matte-pla"]
    assert read is not None
    density = next(held for held in read["held_back"] if held["property"] == "density")
    assert (density["value"], density["unit"], density["kind"]) == (1.31, "g/cm³", "excluded_by_rule")
    assert "(Carbon Fiber) table" in density["reason"]


def test_prusaments_vertical_results_are_held_back_quoted_with_the_tables_header() -> None:
    read = READINGS["prusament-petg"]
    assert read is not None
    vertical = [held for held in read["held_back"] if held["reason"].startswith("Vertical xz")]
    assert vertical
    assert all(held["source_quote"] and "Vertical xz" in held["source_quote"] for held in vertical)
    assert all(held["direction"] is None and held["value"] is not None for held in vertical)


def result(property: str, direction: str | None, quote: str) -> Measurement:
    return {
        "property": property,
        "direction": direction,  # type: ignore[typeddict-item]
        "value": 50,
        "plus_minus": None,
        "unit": "MPa",
        "standard": None,
        "conditioning": None,
        "source_quote": quote,
    }


def test_a_result_from_an_unprinted_piece_is_held_back_by_a_rule_and_from_a_moulded_one_with_why() -> None:
    read = reading("PLA", None)
    read["measurements"] = [result("tensile_strength", None, "Tensile 50 MPa"), result("density", None, "D")]
    keep_printed(read)
    assert [(held["kind"], held["reason"]) for held in read["held_back"]] == [("excluded_by_rule", NOT_SAID)]
    moulded = reading("PLA", None)
    moulded["measurements"] = [result("tensile_strength", "XY", "Tensile (X-Y) 50 MPa")]
    keep_printed(moulded, True)
    assert [(held["kind"], held["reason"]) for held in moulded["held_back"]] == [("excluded_by_rule", MOULDED)]


def test_a_repeated_row_and_a_row_that_is_no_exact_result_are_held_back_by_a_rule() -> None:
    read = reading("PLA", None)
    seen: set[str] = set()
    take_row(read, "Tensile strength (X-Y) ISO 527 50 MPa", seen)
    keep(read, result("tensile_strength", "XY", "Tensile strength (X-Y) 51 MPa"), seen)
    take_row(read, "Elongation at break ISO 527 > 650 %", seen)
    assert [(held["property"], held["value"], held["kind"]) for held in read["held_back"]] == [
        ("tensile_strength", 50, "excluded_by_rule"),
        ("elongation_at_break", None, "excluded_by_rule"),
    ]
    assert read["held_back"][1]["reason"] == NOT_EXACT


def test_a_row_no_term_names_is_held_back_without_a_property() -> None:
    assert stated("Something 12 MPa", "why", values=False) == [
        {
            "property": None,
            "direction": None,
            "value": None,
            "plus_minus": None,
            "unit": None,
            "source_quote": "Something 12 MPa",
            "reason": "why",
            "kind": "excluded_by_rule",
        }
    ]


def test_a_row_names_its_heat_deflections_load_and_its_direction() -> None:
    assert label_of("HDT 1.8 MPa (X-Y) > 60 °C") == ("heat_deflection_18", "XY")
    assert label_of("Heat deflection temperature about 60 °C") == ("heat_deflection", None)


def test_a_value_that_fails_a_check_is_held_back_as_a_failure_and_a_setting_with_its_value_and_unit() -> None:
    read = reading("ABS", "V3.0")
    read["nozzle"] = {"min": 190, "max": 600}
    read["measurements"] = [result("tensile_strength", "XY", "Tensile strength (X-Y) 50 MPa")]
    record = record_of(read, "Bambu Lab")
    held = hold_back(record, check(record, "nothing of the kind"))
    assert held["nozzle"] is None
    assert [(h["property"], h["value"], h["unit"], h["source_quote"], h["kind"]) for h in held["held_back"]] == [
        ("tensile_strength", 50, "MPa", "Tensile strength (X-Y) 50 MPa", "failed_check"),
        ("nozzle", 600, "°C", None, "failed_check"),
    ]
    assert held["held_back"][0]["reason"].endswith("the quote is not in the sheet")
    assert held["held_back"][1]["reason"] == "600 is outside 150 to 500"


def test_a_value_held_back_only_by_check_5_keeps_the_kind_of_its_rule() -> None:
    read = reading("ABS", "V3.0")
    read["measurements"] = [result("tensile_strength", "XY", "Tensile strength (X-Y) 50 MPa")]
    record = record_of(read, "Overture")
    quote = "Tensile strength (X-Y) 50 MPa"
    doubted = hold_back(record, [Problem("tensile_strength", quote, "doubts", "doubted")])
    assert [held["kind"] for held in doubted["held_back"]] == ["doubted"]
    both = hold_back(
        record,
        [Problem("tensile_strength", quote, "moulded", "excluded_by_rule"), Problem("tensile_strength", quote, "off")],
    )
    assert [(held["kind"], held["reason"]) for held in both["held_back"]] == [("failed_check", "moulded; off")]


def test_results_that_needed_a_specimen_quote_not_in_the_sheet_are_held_back_as_failures() -> None:
    read = reading("ABS", "V3.0", {"process": "printed", "source_quote": "Printed on a printer"})
    read["measurements"] = [result("tensile_strength", None, "Tensile strength 50 MPa")]
    record = record_of(read, "Bambu Lab")
    held = hold_back(record, check(record, "Tensile strength 50 MPa"))
    assert [(h["property"], h["kind"]) for h in held["held_back"]] == [("tensile_strength", "failed_check")]
    assert "statement that the pieces were printed is not in it" in held["held_back"][0]["reason"]


@pytest.mark.parametrize(
    ("before", "after", "reason"),
    [
        (
            "MFR [g/10 min] not applicable ISO 1133",
            "MFR [g/10 min](1) 14.7 ISO 1133",
            "a melt flow rate whose footnote does not give its test load",
        ),
        (
            "Tensile Modulus [GPa] 1.5 ± 0.1 1.6 ± 0.1 ISO 527-1",
            "Tensile Modulus [GPa] 1.5 ± 0.1 ISO 527-1",
            "its cells are not the table's columns",
        ),
        (
            "Impact Strength Charpy Notched [kJ/m2](4) 6 ± 1 3 ± 1 ISO 179-1",
            "Impact Strength Charpy notch. [kJ/m2](4) 6 ± 1 3 ± 1 ISO 179-1",
            "a notched impact result the row reader cannot name as notched",
        ),
        ("Flexural Strength [MPa] 66 ± 2 70 ± 1 ISO 178", "Flexural Strength 66 ± 2 70 ± 1 ISO 178", NOT_EXACT),
    ],
)
def test_a_prusament_row_not_read_is_held_back_with_why(before: str, after: str, reason: str) -> None:
    text = fixture("prusament-petg.txt")
    assert before in text
    read = read_prusament(text.replace(before, after))
    assert read is not None
    assert reason in [held["reason"] for held in read["held_back"]]


def test_a_prusament_melt_flow_rate_whose_footnote_cannot_be_read_is_held_back() -> None:
    text = fixture("prusament-petg.txt").replace("MFR [g/10 min] not applicable", "MFR [g/10 min](1) 14 - 15")
    read = read_prusament(text.replace("(1) 24 °C; humidity 22 %", "(1) 230 °C; 2.16 kg"))
    assert read is not None
    assert [held["reason"] for held in read["held_back"] if held["property"] == "melt_flow_rate"] == [NOT_EXACT]
