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
from catalog.datasheets.results import DENSITY_NOT_EXACT, NOT_EXACT, keep, stated, take_row
from catalog.datasheets.rows import label_of
from catalog.datasheets.specimens import keep_printed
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


def test_a_result_from_an_unprinted_piece_is_kept_labelled_as_the_sheet_says_it_was_made() -> None:
    read = reading("PLA", None)
    read["measurements"] = [
        result("tensile_strength", None, "Tensile 50 MPa"),
        result("flexural_strength", "XY", "Flexural (X-Y) 50 MPa"),
        result("density", None, "D"),
    ]
    keep_printed(read)
    assert read["held_back"] == []
    assert [each.get("made", "missing") for each in read["measurements"]] == [None, "printed", "missing"]
    moulded = reading("PLA", None)
    moulded["measurements"] = [result("tensile_strength", "XY", "Tensile (X-Y) 50 MPa")]
    keep_printed(moulded, True)
    assert [each.get("made") for each in moulded["measurements"]] == ["moulded"]
    # A label its reader gave stays.
    annealed = reading("PLA", None)
    annealed["measurements"] = [{**result("tensile_strength", "XY", "Tensile (X-Y) 50 MPa"), "made": "annealed"}]
    keep_printed(annealed)
    assert [each.get("made") for each in annealed["measurements"]] == ["annealed"]


def test_a_repeated_row_and_a_row_that_is_no_exact_result_are_held_back_by_a_rule() -> None:
    read = reading("PLA", None)
    seen: set[str] = set()
    take_row(read, "Tensile strength (X-Y) ISO 527 50 MPa", seen)
    keep(read, result("tensile_strength", "XY", "Tensile strength (X-Y) 51 MPa"), seen)
    take_row(read, "Elongation at break ISO 527 650", seen)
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
        ("nozzle", 190, "°C", None, "failed_check"),
    ]
    assert held["held_back"][0]["reason"].endswith("the quote is not in the sheet")
    assert held["held_back"][1]["reason"] == "600 is outside 60 to 550"
    assert held["held_back"][2]["reason"] == "dropped with the rest of its nozzle setting: 600 is outside 60 to 550"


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


def test_a_prusament_melt_flow_rate_given_as_a_range_is_read_with_its_footnotes_conditions() -> None:
    text = fixture("prusament-petg.txt").replace("MFR [g/10 min] not applicable", "MFR [g/10 min](1) 14 - 15")
    read = read_prusament(text.replace("(1) 24 °C; humidity 22 %", "(1) 230 °C; 2.16 kg"))
    assert read is not None
    assert [held for held in read["held_back"] if held["property"] == "melt_flow_rate"] == []
    (melt,) = [each for each in read["measurements"] if each["property"] == "melt_flow_rate"]
    assert (melt["value"], melt.get("low"), melt.get("high"), melt["standard"]) == (
        None,
        14,
        15,
        "ISO 1133; 230 °C; 2.16 kg",
    )


def test_a_doubt_or_a_failure_is_passed_by_name_never_taken_for_moulded() -> None:
    read = reading("PLA", None)
    read["measurements"] = [result("tensile_strength", "XY", "Tensile (X-Y) 50 MPa")]
    with pytest.raises(TypeError):
        keep_printed(read, False, "doubt")  # type: ignore[call-arg]
    keep_printed(read, doubt="its reader doubts it")
    assert [(held["kind"], held["reason"]) for held in read["held_back"]] == [("doubted", "its reader doubts it")]


def test_a_row_another_table_gives_takes_no_value_when_the_pdf_split_it() -> None:
    text = fixture("overture-abs.txt").replace("Mechanical Properties\n", "Mechanical Properties (Carbon Fiber)\n", 1)
    read = read_overture(text.replace("2.6 ± 0.4 (kJ/㎡)", "4.85 ± 0. 35 (kJ/㎡)"))
    assert read is not None
    split = [held for held in read["held_back"] if "4.85" in (held["source_quote"] or "")]
    assert [(held["property"], held["value"]) for held in split] == [("impact_strength_notched", None)]
    tensile = [
        held
        for held in read["held_back"]
        if held["source_quote"] and held["source_quote"].startswith("Tensile strength (X-Y)")
    ]
    assert [held["value"] for held in tensile] == [25.1]


def test_a_prusament_table_not_said_to_be_printed_holds_back_each_column_on_its_own() -> None:
    text = fixture("prusament-petg.txt").replace("(2) Original Prusa i3 MK3 3D printer", "(2) Original Prusa i3 MK3")
    read = read_prusament(text)
    assert read is not None
    notched = [held for held in read["held_back"] if (held["source_quote"] or "").endswith("6 ± 1 3 ± 1 ISO 179-1")]
    assert [(held["property"], held["direction"], held["value"]) for held in notched] == [
        ("impact_strength_notched", "XY", 6),
        ("impact_strength_notched", None, 3),
    ]
    modulus = [held for held in read["held_back"] if held["property"] == "tensile_modulus"]
    assert [held["value"] for held in modulus] == [1500, 1600]
    assert all((held["source_quote"] or "").startswith("Property\\Print Direction") for held in notched + modulus)


def test_snapmakers_unnotched_result_beside_the_notched_one_keeps_its_value() -> None:
    read = READINGS["snapmaker-petg-hf"]
    assert read is not None
    (second,) = [held for held in read["held_back"] if held["reason"].startswith("the unnotched result")]
    assert (second["property"], second["direction"], second["value"], second["plus_minus"]) == (
        "impact_strength",
        "XY",
        20.24,
        3.95,
    )
    assert "(Notched);" in (second["source_quote"] or "")


def test_a_notched_row_that_cannot_be_read_keeps_its_notched_name() -> None:
    assert label_of("Impact Strength (notched) (X-Y): > 6 kJ/m²") == ("impact_strength_notched", "XY")


def test_the_rest_of_a_drying_setting_dropped_with_its_temperature_is_held_back() -> None:
    read = reading("ABS", "V3.0")
    read["drying"] = {"temperature": 160, "hours": 6}
    record = record_of(read, "Bambu Lab")
    held = hold_back(record, check(record, None))
    assert held["drying"] is None
    assert [(h["property"], h["value"], h["unit"]) for h in held["held_back"]] == [
        ("drying_temperature", 160, "°C"),
        ("drying_hours", 6, "h"),
    ]
    assert (
        held["held_back"][1]["reason"]
        == "dropped with the rest of its drying temperature setting: 160 is outside 30 to 150"
    )


@pytest.mark.parametrize("written", [">1.05", "~1.05", "1.04-1.06"], ids=["bound", "approximate", "range"])
def test_a_density_given_as_a_bound_an_approximate_value_or_a_range_is_held_back(written: str) -> None:
    text = fixture("fiberlogy-pp.txt").replace(
        "Specific Density ISO 1183 g/cm3 1.05", f"Specific Density ISO 1183 g/cm3 {written}"
    )
    read = read_fiberlogy(text)
    assert read is not None
    assert [(held["property"], held["reason"]) for held in read["held_back"] if held["property"] == "density"] == [
        ("density", DENSITY_NOT_EXACT)
    ]
    assert read["density"] is None


def test_a_bambu_cell_that_is_no_exact_result_is_held_back() -> None:
    found: list[Item] = [
        Item(**{**item, "text": "42.9 ± 1"}) if item["text"] == "42.9 ± 1 MPa" else item
        for item in items("bambu-tds-petg-matte")
    ]
    read = read_bambu_tds(fixture("bambu-tds-petg-matte.txt").replace("42.9 ± 1 MPa", "42.9 ± 1"), found)
    assert read is not None
    assert any(
        held["reason"] == NOT_EXACT and (held["source_quote"] or "").endswith("| 42.9 ± 1")
        for held in read["held_back"]
    )


def test_a_prusament_row_of_an_unprinted_table_whose_cells_do_not_fit_is_left_out_whole() -> None:
    text = fixture("prusament-petg.txt").replace("(2) Original Prusa i3 MK3 3D printer", "(2) Original Prusa i3 MK3")
    read = read_prusament(
        text.replace("Flexural Strength [MPa] 66 ± 2 70 ± 1 ISO 178", "Flexural Strength [MPa] 66 ± 2 ISO 178")
    )
    assert read is not None
    assert "Flexural Strength [MPa] 66 ± 2 ISO 178" in read["excluded"]
    assert [held["value"] for held in read["held_back"] if held["property"] == "flexural_strength"] == [66]
