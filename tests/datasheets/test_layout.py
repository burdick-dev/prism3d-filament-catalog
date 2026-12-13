import re

from catalog.datasheets.layout import Item, items_of, table_rows
from catalog.datasheets.pdf import text_of
from tests.helpers import pdf


def at(y: float, x: float, text: str, h: float = 10) -> Item:
    return {"page": 1, "x": x, "y": y, "h": h, "text": text}


HEADER = [re.compile(r"^Subjects$"), re.compile(r"^Methods$"), re.compile(r"^Data$")]


def test_a_tables_rows_come_from_where_their_cells_sit_not_the_order_they_are_read_in() -> None:
    items = [
        at(500, 100, "Subjects", 12),
        at(500, 200, "Methods", 12),
        at(500, 300, "Data", 12),
        # Labels, then methods, then values, as a text layer reads a column at a time.
        at(480, 100, "Glass Transition"),
        at(474, 100, "Temperature"),
        at(450, 100, "Vicat"),
        at(477, 200, "DSC"),
        at(450, 200, "ISO 306"),
        at(477, 300, "71 °C"),
        at(450, 300, "75 °C"),
        # A chart's axis number on the same line, starting at no column.
        at(477, 420, "0.2"),
        # The next table's title ends this one.
        at(400, 104, "Mechanical Properties", 16),
        at(380, 100, "Density"),
    ]
    assert table_rows(items, HEADER) == [
        ["Glass Transition", "Temperature", "DSC", "71 °C"],
        ["Vicat", "ISO 306", "75 °C"],
    ]


def test_no_table_without_every_column_of_its_header() -> None:
    assert table_rows([at(500, 100, "Subjects"), at(500, 300, "Data")], HEADER) == []


def test_a_pdfs_text_is_cut_into_pieces_where_its_columns_are_and_its_words_are_spaced() -> None:
    # "Testing" and "Methods" drawn apart by a word's gap with no space between them, then "Data"
    # a column away, and a row below.
    sheet = pdf(
        "BT /F1 12 Tf 20 150 Td (Testing) Tj ET BT /F1 12 Tf 66 150 Td (Methods) Tj ET "
        "BT /F1 12 Tf 200 150 Td (Data) Tj ET BT /F1 12 Tf 20 130 Td (ISO 527) Tj ET"
    )
    assert [(item["text"], round(item["x"]), round(item["y"])) for item in items_of(sheet)] == [
        ("Testing Methods", 20, 150),
        ("Data", 200, 150),
        ("ISO 527", 20, 130),
    ]
    assert text_of(sheet).split("\n") == ["Testing Methods Data", "ISO 527"]


def test_a_ligature_is_spelled_out_as_the_pages_text_spells_it() -> None:
    # Helvetica's "fi" and "fl" ligatures, one glyph each.
    sheet = pdf(r"BT /F1 12 Tf 20 150 Td (In\256ll Heat de\257ection) Tj ET")
    assert [item["text"] for item in items_of(sheet)] == ["Infill Heat deflection"]
    assert text_of(sheet) == "Infill Heat deflection"
