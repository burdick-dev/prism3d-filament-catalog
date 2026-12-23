import re

from catalog.datasheets.record import reading
from catalog.datasheets.results import NOT_EXACT, not_read, table_of, take_as_made, take_row, take_rows
from catalog.datasheets.rows import NO_UNIT, SEVERAL_UNITS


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
