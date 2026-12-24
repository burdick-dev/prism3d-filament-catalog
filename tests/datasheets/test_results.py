import re

import pytest

from catalog.datasheets.record import reading
from catalog.datasheets.results import (
    GIVEN_PER_AREA,
    NOT_EXACT,
    not_read,
    table_of,
    take_as_made,
    take_row,
    take_rows,
)
from catalog.datasheets.rows import NO_UNIT, SEVERAL_UNITS
from catalog.datasheets.vocabulary import BELOW_FREEZING, is_below_freezing


def test_a_row_is_kept_passed_over_or_listed_as_not_exact() -> None:
    read = reading("PLA", None)
    seen: set[str] = set()
    take_row(read, "Density 1.24 g/cm3 ISO 1183", seen)
    take_row(read, "Colour Black", seen)
    take_row(read, "Tensile Strength 40 - 50 MPa ISO 527", seen)
    take_row(read, "Tensile Strength ISO 527 33 MPa 4 %", seen)
    assert read["density"] == 1.24
    assert [(each["property"], each.get("low"), each.get("high")) for each in read["measurements"]] == [
        ("tensile_strength", 40, 50)
    ]
    assert read["unparsed"] == ["Tensile Strength ISO 527 33 MPa 4 %"]
    assert {each["reason"] for each in read["held_back"]} == {SEVERAL_UNITS}


def test_a_row_taken_as_made_is_labelled_skipped_or_listed() -> None:
    read = reading("PLA", None)
    take_as_made(read, "Tensile Strength 40 MPa ISO 527", "moulded")
    take_as_made(read, "Tensile Strength at 100% | 1600 psi", None)
    take_as_made(read, "Tensile Strength ISO 527 33 MPa 4 %", "annealed")
    assert [(each["property"], each["value"], each.get("made")) for each in read["measurements"]] == [
        ("tensile_strength", 40, "moulded")
    ]
    assert read["unparsed"] == ["Tensile Strength ISO 527 33 MPa 4 %"]


def test_an_izod_result_per_metre_gives_way_to_one_per_area_in_either_order() -> None:
    per_metre = "Izod notched impact strength, 23°C 115 J/m ASTM D256"
    per_area = "Izod notched impact strength, 23 °C 13 kJ/m2 ISO 180-1A"
    for rows in ([per_metre, per_area], [per_area, per_metre]):
        read = reading("PEI", None)
        take_rows(read, rows)
        assert [(each["value"], each["unit"]) for each in read["measurements"]] == [(13, "kJ/m2")]
        assert [each["value"] for each in read["held_back"]] == [115]
    read = reading("PEI", None)
    take_rows(read, [per_metre, per_area])
    assert read["held_back"][0]["reason"] == GIVEN_PER_AREA


def test_an_impact_strength_below_freezing_is_held_back_even_alone() -> None:
    read = reading("PETG", None)
    cold = [
        "Izod Impact Strength, Notched @ -40°C 40 J/m D 256",
        "Charpy impact strength 130 kJ/m2 ISO 179-1eU −30 °C, unnotched",
    ]
    take_rows(read, [*cold, "Charpy impact strength notched 17 kJ/m2 ISO 179-1eA 23 °C"])
    assert [each["value"] for each in read["measurements"]] == [17]
    assert {each["source_quote"]: each["reason"] for each in read["held_back"]} == dict.fromkeys(cold, BELOW_FREEZING)


@pytest.mark.parametrize(
    ("test", "cold"),
    [
        ("@ -40°C", True),
        ("−30 °C", True),
        ("-0.5 °C", True),
        ("−0,5 °C", True),
        ("-30℃", True),
        ("ISO 179-1/1eA:2010, - 30°C", True),
        ("23 °C", False),
        ("20-30 °C", False),
        ("20 - 30 °C", False),
        ("23 +/-2 °C", False),
        ("Izod - 23 °C", False),
        # The angle its lines were printed at.
        ("(+ 45°/-45°)", False),
        ("-45° 23 °C", False),
    ],
)
def test_only_a_temperature_below_zero_is_below_freezing(test: str, cold: bool) -> None:
    quote = f"Impact strength 9.2 kJ/m2 {test}"
    assert is_below_freezing("impact_strength", quote) is cold
    assert not is_below_freezing("glass_transition", quote)


def test_a_direction_given_for_a_row_is_its_results() -> None:
    read = reading("PLA", None)
    rows = ["Tensile Strength 40 MPa ISO 527", "Impact Strength (Z direction) 3.1 kJ/m2 ISO 179"]
    take_rows(read, rows, lambda row: "Z" if "Z direction" in row else None)
    assert [(each["property"], each["direction"]) for each in read["measurements"]] == [
        ("tensile_strength", None),
        ("impact_strength", "Z"),
    ]


def test_a_table_is_its_title_version_and_rows_or_none() -> None:
    title, table, version = (
        re.compile(r"^Sheet (.+)$", re.M),
        re.compile(r"^Rows\n(.+)", re.S | re.M),
        re.compile(r"v(\d)"),
    )
    found = table_of("Sheet PLA v2\nRows\nDensity 1.24 g/cm3\nMelt 6 g/10 min", title, table, version)
    assert found is not None
    read, rows = found
    assert (read["title"], read["version"], rows) == ("PLA v2", "2", ["Density 1.24 g/cm3", "Melt 6 g/10 min"])
    assert table_of("Sheet PLA", title, table, version) is None


def test_a_row_not_read_says_why_of_the_text_it_was_read_from() -> None:
    read = reading("PLA", None)
    quote = "X-Y | Z | Tensile Strength 40 41 MPa"
    not_read(read, quote, "Tensile Strength 40")
    not_read(read, quote, "Colour Black")
    assert [(each["source_quote"], each["reason"]) for each in read["held_back"]] == [
        (quote, NO_UNIT),
        (quote, NOT_EXACT),
    ]
    # What each is of is the row's to say too, and the sheet's own words are what is listed.
    assert [each["property"] for each in read["held_back"]] == ["tensile_strength", None]
    assert read["unparsed"] == [quote, quote]
