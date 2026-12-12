"""One fetched sheet read into a record, or why it was held back."""

import pytest

from catalog.datasheets.layout import Item
from catalog.datasheets.readers.fiberlogy import read_fiberlogy
from catalog.datasheets.record import Reading
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target
from tests.helpers import pdf

TARGET = Target("fiberlogy-r-abs", "Fiberlogy", "R ABS", "ABS", "https://example.test/FIBERLOGY_RABS_TDS.pdf")


def never(_text: str, _items: list[Item]) -> Reading | None:
    pytest.fail("a sheet with no text was handed to its reader")


class TestASheetWhoseTextIsAnImage:
    # Fiberlogy's sheets updated in May and June 2025 draw every word as a picture: the PDF's only text
    # is a stray "℃", drawn as "* 1" here.
    IMAGE = pdf("0 0 1 rg 10 10 380 180 re f BT /F1 9 Tf 20 20 Td (* 1) Tj ET")

    def test_is_held_back_as_having_no_text_layer_and_not_read(self) -> None:
        assert read_fetched(TARGET, never, None, "2026-12-12", self.IMAGE) == (
            "no text layer (its text is an image); held back"
        )

    def test_is_also_not_fiberlogys_template_to_its_reader(self) -> None:
        assert read_fiberlogy("℃") is None


def test_a_sheet_with_text_is_handed_to_its_reader() -> None:
    sheet = pdf("BT /F1 9 Tf 20 100 Td (TRADE NAME: Fiberlogy R ABS) Tj ET")
    texts: list[str] = []

    def reader(text: str, _items: list[Item]) -> Reading | None:
        texts.append(text)
        return None

    assert read_fetched(TARGET, reader, None, "2026-12-12", sheet) == "not a template this reader knows; held back"
    assert texts == ["TRADE NAME: Fiberlogy R ABS"]
