import copy
import json

from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.bambu_tds import read_bambu_tds
from catalog.datasheets.record import Measurement, Reading
from tests.helpers import FIXTURES, fixture, record_of

TEXT = fixture("bambu-tds-petg-matte.txt")
ITEMS: list[Item] = json.loads((FIXTURES / "bambu-tds-petg-matte.items.json").read_text(encoding="utf-8"))
READING = read_bambu_tds(TEXT, ITEMS)


def reading() -> Reading:
    assert READING is not None
    return READING


def result(property: str, direction: str | None = None) -> Measurement | None:
    return next(
        (m for m in reading()["measurements"] if m["property"] == property and m["direction"] == direction), None
    )


def brief(found: Measurement | None) -> tuple[object, ...] | None:
    return None if found is None else (found["value"], found["plus_minus"], found["unit"])


def test_names_its_product_and_version() -> None:
    assert reading()["title"] == "PETG Matte"
    assert reading()["version"] == "V1.0"


def test_gives_the_recommended_settings() -> None:
    assert reading()["nozzle"] == {"min": 230, "max": 260}
    assert reading()["bed"] == {"min": 65, "max": 75}
    assert reading()["chamber"] == {"min": 35, "max": 50}
    assert reading()["drying"] == {"temperature": 65, "hours": 8}
    assert reading()["density"] == 1.37


def test_rebuilds_rows_its_text_layer_reads_column_by_column() -> None:
    # "Bending Modulus (Z)" to "Impact Strength (Z)" are five labels, then five methods, then five values.
    assert brief(result("flexural_modulus", "Z")) == (1750, 46, "MPa")
    assert brief(result("flexural_strength", "XY"))[:2] == (65, 2.5)  # type: ignore[index]
    impact = result("impact_strength", "Z")
    assert brief(impact) == (10, 1.5, "kJ/m2")
    assert impact is not None
    assert impact["source_quote"] == "Impact Strength (Z) | ISO 179, GB/T 1043 | 10.0 ± 1.5 kJ/m²"


def test_joins_a_wrapped_label_and_leaves_out_the_chart_beside_the_table() -> None:
    # The deformation chart's "0.2" shares the glass transition row's line.
    glass = result("glass_transition")
    assert brief(glass) == (71, None, "°C")
    assert glass is not None
    assert glass["source_quote"] == "Glass Transition | Temperature | DSC, 10 °C/min | 71 °C"
    assert brief(result("water_absorption")) == (0.29, None, "%")
    assert brief(result("heat_deflection_045"))[0] == 72.3  # type: ignore[index]
    assert result("crystallization_temperature") is None
    assert len(reading()["measurements"]) == 19
    assert reading()["unparsed"] == []


def test_quotes_the_note_saying_its_test_pieces_were_printed() -> None:
    specimen = reading()["specimen"]
    assert specimen is not None
    assert specimen["source_quote"].startswith("Note The consumables used for testing are PETG")
    assert "printing speed at 221 mm/s, and the ll rate at 100%" in specimen["source_quote"]
    assert reading()["excluded"] == []


def test_passes_the_checks_against_its_own_text() -> None:
    record = record_of(reading(), "Bambu Lab")
    assert check(record, TEXT) == []
    moved = copy.deepcopy(record)
    impact = next(m for m in moved["measurements"] if m["property"] == "impact_strength" and m["direction"] == "Z")
    impact["source_quote"] = "Impact Strength (Z) | ISO 179, GB/T 1043 | 11.0 ± 1.5 kJ/m²"
    assert "the quote is not in the sheet" in [problem.reason for problem in check(moved, TEXT)]


def test_is_not_the_older_template_nor_another_makers() -> None:
    assert read_bambu_tds(fixture("bambu-v3.txt"), []) is None
