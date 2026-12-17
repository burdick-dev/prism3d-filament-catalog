import re

import pytest

from catalog.datasheets.text import columns_of, opening_title, range_of, rows_of, setting_of, span_of, spread_of


def test_wrapped_rows_keep_their_fragments_in_order_and_leave_out_the_preamble() -> None:
    lines = ["preamble", "Density", "ISO 1183", "", "1.24 g/cm³", "Melting Temperature DSC", "200 °C"]
    labels = [re.compile(r"^Density"), re.compile(r"^Melting Temperature")]

    assert rows_of(lines, labels) == ["Density ISO 1183 1.24 g/cm³", "Melting Temperature DSC 200 °C"]
    assert rows_of(["preamble", ""], labels) == []


def test_a_sheets_opening_sentence_names_its_product() -> None:
    assert opening_title(["July. 2024 Version 5.1", "Rock PLA is a unique PLA composite that combines"]) == "Rock PLA"
    assert opening_title(["™", "PolyMide™ PA12-CF is a carbon fiber reinforced PA12 (Nylon 12) filament."]) == (
        "PolyMide™ PA12-CF"
    )
    # A line that only goes on to say what something is, or names no product first, is none.
    assert opening_title(["the filament is a blend", "Printing conditions may vary"]) is None
    assert opening_title(["It is a PLA, and so on and so forth for many words is a thing"]) is None


def test_a_span_is_open_where_any_of_its_ranges_is() -> None:
    assert span_of([]) is None
    assert span_of([None, None]) is None
    assert span_of([{"min": 240, "max": 265}, None, {"min": 245, "max": 270}]) == {"min": 240, "max": 270}
    assert span_of([{"min": None, "max": 80}, {"min": 60, "max": None}]) == {"min": None, "max": None}


@pytest.mark.parametrize(
    ("row", "low", "high"),
    [("260°C ± 10", 250, 270), ("215 ± 10 °C -", 205, 225), ("220 - 250 °C", 220, 250), ("< 15%", None, 15)],
)
def test_a_setting_around_its_middle_is_both_ends(row: str, low: float | None, high: float) -> None:
    assert spread_of(row) == {"min": low, "max": high}


def test_a_setting_is_found_by_the_label_its_line_starts_with() -> None:
    text = "The bed\nHeated bed 60 ± 5 °C\nFan 20-50%"
    assert setting_of(text, "Heated bed") == {"min": 55, "max": 65}
    assert setting_of(text, "Hotend") is None


def test_a_table_written_a_column_at_a_time_pairs_each_label_with_its_value() -> None:
    lines = ["Density", "Melt Flow Rate", "0.889 g/cm cubed", "8.0 g/10 min", "Filament Specs."]
    assert columns_of(lines, re.compile(r"^\d")) == ["Density | 0.889 g/cm cubed", "Melt Flow Rate | 8.0 g/10 min"]


def test_a_range_may_give_its_first_ends_unit_and_up_to_is_its_highest() -> None:
    assert range_of("240°C - 260°C") == {"min": 240, "max": 260}
    assert range_of("Up to 300 mm/s") == {"min": None, "max": 300}
