import hashlib
import io
from concurrent.futures import ThreadPoolExecutor

import pytest
import tesserocr  # type: ignore[import-untyped]
from PIL import Image, ImageDraw, ImageFont

from catalog.datasheets import ocr
from catalog.datasheets.ocr import TESSDATA, ocr_text
from catalog.datasheets.pdf import has_words, text_of
from catalog.datasheets.rows import read_row
from catalog.datasheets.text import UNSURE, range_of

#: tessdata_fast's eng.traineddata at commit 8741641: the model the catalog's OCR text comes from.
MODEL_SHA256 = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"


def picture_pdf(*pages: list[str]) -> bytes:
    """A PDF whose pages are pictures of these lines, with no text layer."""
    font = ImageFont.load_default(size=48)
    images = []
    for lines in pages:
        image = Image.new("L", (1700, 200 + 80 * len(lines)), 255)
        draw = ImageDraw.Draw(image)
        for at, line in enumerate(lines):
            draw.text((100, 100 + 80 * at), line, fill=0, font=font)
        images.append(image)
    out = io.BytesIO()
    images[0].save(out, "PDF", resolution=200, save_all=True, append_images=images[1:])
    return out.getvalue()


def test_the_model_is_the_pinned_one() -> None:
    assert hashlib.sha256((TESSDATA / "eng.traineddata").read_bytes()).hexdigest() == MODEL_SHA256


def test_reads_a_picture_of_a_table_row_as_one_line() -> None:
    text = ocr_text(picture_pdf(["Tensile Strength ISO 527 MPa 43"]))
    assert text == "Tensile Strength ISO 527 MPa 43"


def test_reads_every_page_in_order() -> None:
    text = ocr_text(picture_pdf(["TECHNICAL DATA SHEET"], ["Flexural Modulus ISO 178 MPa 1600"]))
    assert text.splitlines() == ["TECHNICAL DATA SHEET", "Flexural Modulus ISO 178 MPa 1600"]


def test_reads_the_same_text_each_time() -> None:
    data = picture_pdf(["Heat Distortion Temperature @ 0.45 MPa ISO 75 °C 76"])
    assert ocr_text(data) == ocr_text(data)


def test_a_pdf_with_no_words_in_its_text_layer_is_read_by_ocr() -> None:
    assert text_of(picture_pdf(["Specific Density ASTM D792 g/cm3 1.23"])) == "Specific Density ASTM D792 g/cm3 1.23"


def test_a_word_is_two_letters() -> None:
    assert has_words("TRADE NAME")
    assert not has_words("* 1 ℃")
    assert not has_words("")


def test_reads_a_blank_page_as_no_text() -> None:
    assert ocr_text(picture_pdf([])) == ""


def test_reads_one_sheet_at_a_time_from_several_threads() -> None:
    data = picture_pdf(["Tensile Modulus ISO 527 MPa 2350"])
    with ThreadPoolExecutor(max_workers=4) as pool:
        texts = list(pool.map(lambda _: ocr_text(data), range(4)))
    assert texts == ["Tensile Modulus ISO 527 MPa 2350"] * 4


class _Word:
    """A word as Tesseract's iterator gives it, and whether it ends its line."""

    def __init__(self, text: str, confidence: float, ends_line: bool) -> None:
        self.text, self.confidence, self.ends_line = text, confidence, ends_line

    def GetUTF8Text(self, _level: int) -> str:
        return self.text

    def Confidence(self, _level: int) -> float:
        return self.confidence

    def IsAtFinalElement(self, _whole: int, _part: int) -> bool:
        return self.ends_line


def test_writes_a_number_it_is_unsure_of_as_unsure(monkeypatch: pytest.MonkeyPatch) -> None:
    words = [
        _Word("Bed", 96, False),
        _Word("Temperature:", 96, False),
        _Word("90°C", 59, False),
        _Word("-", 90, False),
        _Word("110°C", 96, True),
        _Word("Flexural", 40, False),
        _Word("Strength", 96, False),
        _Word("55", 50, False),
        _Word("7", 60, True),
        _Word("Charpy", 96, False),
        _Word("kJ/m?2", 30, False),
        _Word("10", 90, True),
    ]
    monkeypatch.setattr(tesserocr, "iterate_level", lambda found, _level: found)

    class Api:
        def GetIterator(self) -> list[_Word]:
            return words

        def GetUTF8Text(self) -> str:
            return " ".join(word.text for word in words)

    # A word with a number below SURE, with its unit or not, is UNSURE; a unit's power is no number.
    assert ocr._lines(Api()) == [
        f"Bed Temperature: {UNSURE} - 110°C",
        f"Flexural Strength {UNSURE} 7",
        "Charpy kJ/m?2 10",
    ]


def test_a_row_or_setting_with_an_unsure_number_is_not_read() -> None:
    assert read_row(f"Flexural Strength ISO 178 MPa {UNSURE} - 60") is None
    assert range_of(f"{UNSURE} - 110 °C") is None
    assert range_of(f"90 °C - {UNSURE}") is None
    assert range_of(f"90°C {UNSURE}") is None
    assert range_of("90 - 110 °C") == {"min": 90, "max": 110}
    # Noise from a picture beside the setting leaves its range as it is.
    assert range_of(f"90°C - 110°C SEE {UNSURE} é") == {"min": 90, "max": 110}
