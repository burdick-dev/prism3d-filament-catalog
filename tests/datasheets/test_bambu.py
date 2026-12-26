import re

import pytest

from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.record import Measurement, Reading
from catalog.datasheets.vocabulary import needs_printed_specimen
from tests.helpers import fixture, made

SHEET = fixture("bambu-v3.txt")
READING = read_bambu(SHEET)


def reading() -> Reading:
    assert READING is not None
    return READING


def result(property: str, direction: str | None = None) -> Measurement | None:
    return next(
        (m for m in reading()["measurements"] if m["property"] == property and m["direction"] == direction), None
    )


def has(property: str, direction: str | None = None, **expected: object) -> bool:
    found = result(property, direction)
    return found is not None and all(found[key] == value for key, value in expected.items())  # type: ignore[literal-required]


def test_names_its_product_and_template() -> None:
    assert reading()["title"] == "ABS"
    assert reading()["version"] == "V3.0"


def test_gives_the_recommended_settings_not_the_specimens() -> None:
    assert reading()["nozzle"] == {"min": 240, "max": 270}
    assert reading()["bed"] == {"min": 80, "max": 100}
    assert reading()["fan"] == {"min": 0, "max": 80}
    assert reading()["print_speed"] == {"min": None, "max": 300}
    assert reading()["drying"] == {"temperature": 80, "hours": 8}
    assert reading()["min_nozzle"] == 0.2


def test_reads_a_range_written_with_an_en_dash() -> None:
    assert reading()["chamber"] == {"min": 45, "max": 60}


def test_takes_density_as_the_filaments_not_as_a_result() -> None:
    assert reading()["density"] == 1.05
    assert result("density") is None


def test_takes_the_result_not_the_numbers_in_its_test_method() -> None:
    assert has("melt_flow_rate", value=34.2, plus_minus=3.8, unit="g/10 min", standard="260 °C, 2.16 kg")
    assert has("melting_temperature", value=200, unit="°C")
    assert has("water_absorption", value=0.65, unit="%")


def test_names_heat_deflection_by_its_load_as_the_open_filament_database_does() -> None:
    assert has("heat_deflection_18", value=84, standard="ISO 75 1.8 MPa")
    assert has("heat_deflection_045", value=87, standard="ISO 75 0.45 MPa")


def test_reads_the_sheets_misspellings_and_symbols() -> None:
    assert has("vicat_softening", value=94, unit="°C")
    assert has("tensile_modulus", "Z", value=1960, plus_minus=110, unit="MPa")
    assert has("tensile_strength", "Z", value=28, plus_minus=2, unit="MPa")


def test_leaves_out_results_the_sheet_leaves_empty() -> None:
    assert result("glass_transition") is None
    assert result("crystallization_temperature") is None


def test_gives_each_mechanical_result_its_direction_and_the_tables_conditioning() -> None:
    assert has("tensile_modulus", "XY", value=2200, plus_minus=190, standard="ISO 527, GB/T 1040", conditioning="dry")
    assert has("vicat_softening", conditioning=None)


def test_splits_a_wrapped_impact_row_into_unnotched_and_notched() -> None:
    assert has("impact_strength", "XY", value=39.3, plus_minus=3.6, unit="kJ/m2")
    assert has("impact_strength_notched", "XY", value=21.5, plus_minus=2.2)


def test_keeps_the_source_row_of_every_result_for_review() -> None:
    assert has("tensile_strength", "XY", source_quote="Tensile Strength (X-Y) ISO 527, GB/T 1040 33 ± 3 MPa")


def test_reads_a_bound_as_its_lowest_and_hands_a_repeated_row_to_a_person() -> None:
    assert has("elongation_at_break", "Z", value=None, low=350, high=None, unit="%")
    assert reading()["unparsed"] == ["(repeated) Impact Strength (X-Y) ISO 179, GB/T 1043 7.4 ± 1.2 kJ/m²"]


def test_says_its_test_pieces_were_printed_in_the_sheets_own_words() -> None:
    assert reading()["specimen"] == {
        "process": "printed",
        "source_quote": "Specimen Printing Conditions; Nozzle Temperature 260 °C; Bed Temperature 80 °C",
    }
    assert reading()["excluded"] == []


def test_labels_results_that_need_printed_test_pieces_as_not_said_when_neither_the_sheet_nor_the_row_says_so() -> None:
    unsaid = read_bambu(re.sub(r"• Specimen Test[\s\S]*?(?=• Disclaimer)", "", SHEET, count=1))
    assert unsaid is not None
    assert unsaid["specimen"] is None
    assert unsaid["density"] == 1.05
    # A row naming the direction its piece was printed in is from a printed piece.
    assert ("tensile_strength", "XY") in {(m["property"], m["direction"]) for m in unsaid["measurements"]}
    assert unsaid["excluded"] == []
    assert made(unsaid) == {
        "Vicar Softening Temperature ISO 306, GB/T 1633 94 °C": None,
        "Heat Deflection Temperature ISO 75 1.8 MPa 84 °C": None,
        "Heat Deflection Temperature ISO 75 0.45 MPa 87 °C": None,
    }


def test_is_not_read_when_it_is_another_template() -> None:
    assert read_bambu("PLA pure\nTDS\nProperties\nDensity 1.24 g/cm³") is None


def test_ends_a_row_before_a_v1_sheets_specimen_note() -> None:
    row = "Breaking Elongation Rate (X-Y) ISO 527, GB/T 1040 10.5 ± 1.0 %"
    note = "All the specimens ( 80*10*4 mm ) were printed at the following settings: Nozzle Temperature = 230 °C"
    v1 = read_bambu(SHEET.replace(row, f"{row}\n{note}", 1))
    assert v1 is not None
    elongation = next(
        m for m in v1["measurements"] if m["property"] == "elongation_at_break" and m["direction"] == "XY"
    )
    assert (elongation["value"], elongation["plus_minus"]) == (10.5, 1)
    assert elongation["source_quote"] == row


def test_reads_a_heading_whose_bullet_the_pdf_put_on_a_line_of_its_own() -> None:
    apart = read_bambu(SHEET.replace("• Specimen Test", "•\nSpecimen Test", 1))
    assert apart is not None
    assert apart["specimen"] == reading()["specimen"]


def test_gives_what_the_composition_row_says_it_is_made_of() -> None:
    assert reading()["made_of"] is None
    sheet = SHEET.replace("Odor Odorless", "Odor Odorless\nComposition HIPS\nSkin Hazards No available")
    found = read_bambu(sheet)
    assert found is not None
    assert found["made_of"] == "HIPS"


@pytest.mark.parametrize(
    ("note", "label"),
    [
        ("*All the specimens were annealed and dried at 80 °C for\n12 h before testing.", "annealed"),
        ("All the specimens were dried at 70 °C for 12 h before testing.", "printed"),
        ("All the specimens were not annealed before testing.", "printed"),
        ("If you do want to anneal them, the suggested temperature is 60 to 70 °C.", "printed"),
    ],
    ids=["annealed", "dried", "not annealed", "advice"],
)
def test_labels_results_as_annealed_only_when_the_sheet_says_all_its_pieces_were(note: str, label: str) -> None:
    read = read_bambu(SHEET.replace("• Disclaimer", f"{note}\n• Disclaimer", 1))
    assert read is not None
    assert {m["made"] for m in read["measurements"] if needs_printed_specimen(m["property"])} == {label}
    # What the plastic itself is like depends on no test piece.
    assert all("made" not in m for m in read["measurements"] if not needs_printed_specimen(m["property"]))
