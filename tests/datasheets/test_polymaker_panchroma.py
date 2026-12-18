from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.polymaker_panchroma import read_panchroma
from catalog.datasheets.record import Columns, Reading
from catalog.datasheets.sheet import column_for, read_fetched
from catalog.datasheets.targets import Target
from tests.datasheets.test_polymaker import items
from tests.helpers import as_printed, fixture, made, pdf, record_of

TEXT = fixture("polymaker-panchroma.txt")


def columns() -> Columns:
    read = read_panchroma(TEXT, items("polymaker-panchroma"))
    assert read is not None
    return read


SHEET = columns()


def results(reading: Reading) -> dict[tuple[str, str | None], float | None]:
    """Each result from printed pieces, or of the plastic itself, by its property and direction."""
    return {
        (result["property"], result["direction"]): result["value"]
        for result in reading["measurements"]
        if as_printed(result)
    }


def target(name: str) -> Target:
    return Target("f", "Polymaker", name, "PLA", "https://example.test/TDS_PANCHROMA_V2.pdf")


class TestPanchromasSheet:
    def test_gives_a_reading_per_finish_column(self) -> None:
        assert set(SHEET.readings) == {"basic", "cope", "matte", "satin", "silk", "others"}
        assert SHEET.readings["cope"]["title"] == "Panchroma CoPE"
        assert SHEET.readings["matte"]["version"] == "V2.1"

    def test_takes_each_columns_own_values(self) -> None:
        matte = SHEET.readings["matte"]
        assert matte["density"] == 1.37
        assert matte["print_speed"] == {"min": None, "max": 300}
        assert results(matte) == {
            ("vicat_softening", None): 62,
            ("tensile_modulus", "XY"): 1997,
            ("tensile_strength", "XY"): 23.2,
            ("tensile_strength", "Z"): 12.2,
            ("impact_strength_notched", None): 10.0,
        }
        assert SHEET.readings["basic"]["density"] == 1.32
        assert SHEET.readings["silk"]["print_speed"] == {"min": None, "max": 250}
        assert results(SHEET.readings["others"])[("tensile_strength", "Z")] == 40.5

    def test_gives_every_column_the_values_the_sheet_gives_once(self) -> None:
        for reading in SHEET.readings.values():
            assert reading["nozzle"] == {"min": 190, "max": 230}
            assert reading["bed"] == {"min": 25, "max": 60}
            assert reading["drying"] == {"temperature": 55, "hours": 6}

    def test_quotes_the_list_saying_how_its_pieces_were_printed(self) -> None:
        specimen = SHEET.readings["basic"]["specimen"]
        assert specimen is not None
        assert specimen["source_quote"] == (
            "H O W T O M A K E S P E C I M EN S; Printing temperature | 230°C | Infill | 100%; "
            "Bed temperature | 50°C | Environmental temperature | Ambient; Shell | 2 | Cooling fan | ON; "
            "Top & bottom layer | 3"
        )

    def test_every_column_passes_the_checks_against_its_own_text(self) -> None:
        for reading in SHEET.readings.values():
            assert reading["unparsed"] == []
            assert check(record_of(reading, "Polymaker"), TEXT) == []

    def test_is_polymakers_last_reader(self) -> None:
        assert isinstance(READERS["Polymaker"](TEXT, items("polymaker-panchroma")), Columns)


def test_another_sheet_is_not_panchromas() -> None:
    assert read_panchroma(fixture("polymaker-asa.txt"), items("polymaker-asa")) is None
    assert read_panchroma(TEXT, []) is None


def without(*texts: str) -> list[Item]:
    return [item for item in items("polymaker-panchroma") if item["text"] not in texts]


def changed(old: str, new: str) -> list[Item]:
    return [{**item, "text": new} if item["text"] == old else item for item in items("polymaker-panchroma")]


def test_a_sheet_without_its_version_header_or_plain_column_is_not_read() -> None:
    assert read_panchroma(TEXT, without("V2.1")) is None
    assert read_panchroma(TEXT, without("C O L OR R AN G E")) is None
    assert read_panchroma(TEXT, without("B A S I C")) is None


def test_a_row_missing_a_columns_value_is_listed_in_every_column() -> None:
    read = read_panchroma(TEXT, without("2515±71"))
    assert read is not None
    assert read.readings["matte"]["unparsed"] == [
        "Young’s modulus (X-Y, MPa) | 3071±73.2 | 1997±64 | 2246±91 | 2403±74.5 | 3427±65"
    ]
    assert ("tensile_modulus", "XY") not in results(read.readings["matte"])


def test_a_row_left_with_one_value_is_not_given_to_every_column() -> None:
    modulus = ("3071±73.2", "1997±64", "2246±91", "2403±74.5", "3427±65")
    read = read_panchroma(TEXT, without(*modulus))
    assert read is not None
    for column in read.readings.values():
        assert ("tensile_modulus", "XY") not in results(column)
        assert column["unparsed"] == ["Young’s modulus (X-Y, MPa) | 2515±71"]
    # A shared row's one value is still every column's.
    assert read.readings["matte"]["nozzle"] == {"min": 190, "max": 230}


def test_a_row_whose_values_do_not_each_sit_by_their_own_column_is_not_read() -> None:
    # CoPE's cell drawn over Basic's: Basic's heading is nearest both, and CoPE's is nearest neither.
    sheet = items("polymaker-panchroma")
    at = {item["text"]: index for index, item in enumerate(sheet)}
    sheet[at["2515±71"]] = {**sheet[at["2515±71"]], "x": sheet[at["3071±73.2"]]["x"] + 1}
    read = read_panchroma(TEXT, sheet)
    assert read is not None
    assert ("tensile_modulus", "XY") not in results(read.readings["basic"])
    assert ("tensile_modulus", "XY") not in results(read.readings["cope"])


def test_a_lone_value_beside_a_lone_column_is_not_read_unless_its_row_is_shared() -> None:
    headings = ("C OP E", "M A T T E", "S A T I N", "S I L K", "O T H E R S")
    modulus = ("3071±73.2", "1997±64", "2246±91", "2403±74.5", "3427±65")
    read = read_panchroma(TEXT, without(*headings, *modulus))
    assert read is not None
    assert list(read.readings) == ["basic"]
    assert ("tensile_modulus", "XY") not in results(read.readings["basic"])
    assert read.readings["basic"]["nozzle"] == {"min": 190, "max": 230}


def test_how_pieces_were_made_is_read_only_from_the_tables_page() -> None:
    heading = "H O W T O M A K E S P E C I M EN S"
    moved: list[Item] = [
        {**item, "page": 2} if item["text"] == heading else item for item in items("polymaker-panchroma")
    ]
    read = read_panchroma(TEXT, moved)
    assert read is not None
    assert read.readings["basic"]["specimen"] is None


def test_a_range_is_read_a_value_in_another_unit_is_listed_and_one_left_empty_is_passed_by() -> None:
    read = read_panchroma(TEXT, changed("2.9±0.1", "2.9-3.1"))
    assert read is not None
    (notched,) = [m for m in read.readings["cope"]["measurements"] if m["property"] == "impact_strength_notched"]
    assert (notched["value"], notched.get("low"), notched.get("high")) == (None, 2.9, 3.1)
    assert read.readings["cope"]["unparsed"] == []
    other = read_panchroma(TEXT, changed("2.9±0.1", "2.9-3.1 MPa"))
    assert other is not None
    assert ("impact_strength_notched", None) not in results(other.readings["cope"])
    assert other.readings["cope"]["unparsed"][0].endswith("Notched Charpy impact strength | (kJ/m²) | 2.9-3.1 MPa")
    empty = read_panchroma(TEXT, changed("66", "N/A"))
    assert empty is not None
    assert ("vicat_softening", None) not in results(empty.readings["cope"])
    assert empty.readings["cope"]["unparsed"] == []


def test_without_the_list_saying_how_pieces_were_printed_only_results_naming_a_direction_are_printed() -> None:
    for read in (
        read_panchroma(TEXT, without("H O W T O M A K E S P E C I M EN S")),
        read_panchroma(TEXT, without("Printing temperature")),
    ):
        assert read is not None
        basic = read.readings["basic"]
        assert basic["specimen"] is None
        assert results(basic) == {
            ("tensile_modulus", "XY"): 3071,
            ("tensile_strength", "XY"): 40.4,
            ("tensile_strength", "Z"): 27.2,
        }
        assert made(basic) == {
            "Vicat softening temperature (°C) | 62": None,
            "Notched Charpy impact strength | (kJ/m²) | 6.76±0.44": None,
        }
        assert basic["excluded"] == []


class TestAFilamentsColumn:
    def test_is_the_one_its_name_holds(self) -> None:
        assert column_for(target("Dual Panchroma Matte PLA"), SHEET) is SHEET.readings["matte"]
        assert column_for(target("Satin Panchroma PLA"), SHEET) is SHEET.readings["satin"]
        assert column_for(target("Panchroma Silk PLA"), SHEET) is SHEET.readings["silk"]

    def test_is_the_plain_one_when_its_name_says_nothing_beyond_the_line_and_material(self) -> None:
        assert column_for(target("Panchroma PLA"), SHEET) is SHEET.readings["basic"]
        # The line's own material says so when the database gives the filament none.
        unknown = Target("f", "Polymaker", "Panchroma PLA", None, "https://example.test/TDS_PANCHROMA_V2.pdf")
        assert column_for(unknown, SHEET) is SHEET.readings["basic"]

    def test_is_others_for_a_product_the_maker_puts_there(self) -> None:
        assert column_for(target("Panchroma Glow PLA"), SHEET) is SHEET.readings["others"]
        assert column_for(target("Neon Panchroma PLA"), SHEET) is SHEET.readings["others"]
        assert column_for(target("Panchroma UV Shift PLA"), SHEET) is SHEET.readings["others"]
        assert column_for(target("Panchroma UV PLA"), SHEET) is None

    def test_is_none_for_a_name_with_a_word_no_column_has_or_two_columns(self) -> None:
        assert column_for(target("Gradient Panchroma PLA"), SHEET) is None
        assert column_for(target("Panchroma Silk Matte PLA"), SHEET) is None
        assert column_for(target("Panchroma Glow Matte PLA"), SHEET) is None

    def test_of_the_panchroma_brand_is_found_though_its_name_leaves_the_line_out(self) -> None:
        def column(name: str, material: str = "PLA") -> Reading | None:
            return column_for(Target("f", "Panchroma", name, material, "https://example.test/a.pdf"), SHEET)

        assert column("Basic PLA") is SHEET.readings["basic"]
        assert column("Gradient Matte PLA") is SHEET.readings["matte"]
        assert column("Marble PLA") is SHEET.readings["others"]
        assert column("Dual Special PLA") is SHEET.readings["others"]
        assert column("Temp Shift PLA") is None

    def test_is_cope_only_for_a_filament_of_its_own_material(self) -> None:
        def cope(material: str | None) -> Reading | None:
            return column_for(Target("f", "Panchroma", "PET CoPE", material, "https://example.test/a.pdf"), SHEET)

        assert cope("PET") is SHEET.readings["cope"]
        assert cope(None) is SHEET.readings["cope"]
        assert cope("PLA") is None

    def test_is_none_for_another_product_line(self) -> None:
        assert column_for(target("PolyTerra Matte PLA"), SHEET) is None

    def test_is_none_for_a_filament_the_database_records_as_another_material(self) -> None:
        for name in ("Panchroma PLA", "Panchroma Matte PLA"):
            petg = Target("f", "Polymaker", name, "PETG", "https://example.test/TDS_PANCHROMA_V2.pdf")
            assert column_for(petg, SHEET) is None


def test_a_sheet_read_into_columns_gives_a_filament_its_column_or_holds_it_back() -> None:
    def reader(_text: str, _items: list[Item]) -> Columns:
        return SHEET

    data = pdf("BT /F1 9 Tf 20 100 Td (Panchroma) Tj ET")
    matte = read_fetched(target("Muted Panchroma Matte PLA"), reader, None, "2026-12-14", data)
    assert not isinstance(matte, str)
    assert (matte["name"], matte["sheet"]["title"]) == ("Muted Panchroma Matte PLA", "Panchroma Matte")
    assert read_fetched(target("Gradient Panchroma PLA"), reader, None, "2026-12-14", data) == (
        'the sheet has no column for "Gradient Panchroma PLA"; held back'
    )
