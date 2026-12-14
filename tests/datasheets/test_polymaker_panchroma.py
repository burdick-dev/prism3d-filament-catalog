from catalog.datasheets.checks import check
from catalog.datasheets.layout import Item
from catalog.datasheets.readers import READERS
from catalog.datasheets.readers.polymaker_panchroma import read_panchroma
from catalog.datasheets.record import Columns, Reading
from catalog.datasheets.sheet import column_for, read_fetched
from catalog.datasheets.targets import Target
from tests.datasheets.test_polymaker import items
from tests.helpers import fixture, pdf, record_of

TEXT = fixture("polymaker-panchroma.txt")


def columns() -> Columns:
    read = read_panchroma(TEXT, items("polymaker-panchroma"))
    assert read is not None
    return read


SHEET = columns()


def results(reading: Reading) -> dict[tuple[str, str | None], float]:
    return {(result["property"], result["direction"]): result["value"] for result in reading["measurements"]}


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


class TestAFilamentsColumn:
    def test_is_the_one_its_name_holds(self) -> None:
        assert column_for(target("Dual Panchroma Matte PLA"), SHEET) is SHEET.readings["matte"]
        assert column_for(target("Satin Panchroma PLA"), SHEET) is SHEET.readings["satin"]
        assert column_for(target("Panchroma Silk PLA"), SHEET) is SHEET.readings["silk"]

    def test_is_the_plain_one_when_its_name_says_nothing_beyond_the_line_and_material(self) -> None:
        assert column_for(target("Panchroma PLA"), SHEET) is SHEET.readings["basic"]

    def test_is_none_for_a_name_with_a_word_no_column_has_or_two_columns(self) -> None:
        assert column_for(target("Panchroma Glow PLA"), SHEET) is None
        assert column_for(target("Neon Panchroma PLA"), SHEET) is None
        assert column_for(target("Panchroma Silk Matte PLA"), SHEET) is None

    def test_is_none_for_another_product_line(self) -> None:
        assert column_for(target("PolyTerra Matte PLA"), SHEET) is None


def test_a_sheet_read_into_columns_gives_a_filament_its_column_or_holds_it_back() -> None:
    def reader(_text: str, _items: list[Item]) -> Columns:
        return SHEET

    data = pdf("BT /F1 9 Tf 20 100 Td (Panchroma) Tj ET")
    matte = read_fetched(target("Muted Panchroma Matte PLA"), reader, None, "2026-12-14", data)
    assert not isinstance(matte, str)
    assert (matte["name"], matte["sheet"]["title"]) == ("Muted Panchroma Matte PLA", "Panchroma Matte")
    assert read_fetched(target("Panchroma Glow PLA"), reader, None, "2026-12-14", data) == (
        'the sheet has no column for "Panchroma Glow PLA"; held back'
    )
