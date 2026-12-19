import hashlib
import io
from concurrent.futures import ThreadPoolExecutor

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


def _words(*line: tuple[str, float]) -> list[ocr._Word]:
    """One line of words, each 100 pixels wide, with how sure Tesseract is of it."""
    return [
        ocr._Word(text, sure, (100.0 * at, 0.0, 100.0 * at + 90, 30.0), at == len(line) - 1)
        for at, (text, sure) in enumerate(line)
    ]


def test_writes_a_number_it_is_unsure_of_as_unsure() -> None:
    bed = _words(("Bed", 96), ("Temperature:", 96), ("90°C", 59), ("-", 90), ("110°C", 96), ("7", 40))
    charpy = _words(("Charpy", 96), ("kJ/m?2", 30), ("10", 90), ("g/10", 30))
    # A word with a number below SURE, with its unit or not, is UNSURE; a unit's power is no number.
    assert ocr._lines(bed, bed) == [f"Bed Temperature: {UNSURE} - 110°C {UNSURE}"]
    assert ocr._lines(charpy, charpy) == ["Charpy kJ/m?2 10 g/10"]


def test_a_number_read_otherwise_at_the_finer_drawing_is_unsure() -> None:
    row = _words(("Tensile", 96), ("strength", 96), ("376", 90), ("43.0", 92), ("MPa", 96))
    again = _words(("Tensile", 96), ("strength", 96), ("37.6", 91), ("43.0", 93), ("MPa", 90))
    assert ocr._lines(row, again) == [f"Tensile strength {UNSURE} 43.0 MPa"]
    # Nothing there at all is no agreement either.
    assert ocr._lines(row, []) == [f"Tensile strength {UNSURE} {UNSURE} MPa"]


def test_a_number_split_or_joined_otherwise_at_the_finer_drawing_is_the_same_number() -> None:
    row = [ocr._Word("250°C", 90, (0.0, 0.0, 120.0, 30.0), True)]
    again = [ocr._Word("250", 90, (0.0, 0.0, 70.0, 30.0), False), ocr._Word("°C", 90, (80.0, 0.0, 120.0, 30.0), True)]
    assert ocr._lines(row, again) == ["250°C"]
    # "45" and "60" here, one "45-60" there.
    row = _words(("45", 90), ("-", 90), ("60", 90))
    assert ocr._lines(row, [ocr._Word("45-60", 90, (0.0, 0.0, 290.0, 30.0), True)]) == ["45 - 60"]
    # Nor does a number there that overlaps a neighbour's box make this one another: "2.5" is not 25.
    assert ocr._lines(_words(("25", 90)), _words(("2.5", 90))) == [UNSURE]


def test_a_row_or_setting_with_an_unsure_number_is_not_read() -> None:
    assert read_row(f"Flexural Strength ISO 178 MPa {UNSURE} - 60") is None
    assert range_of(f"{UNSURE} - 110 °C") is None
    assert range_of(f"90 °C - {UNSURE}") is None
    assert range_of(f"90°C {UNSURE}") is None
    assert range_of("90 - 110 °C") == {"min": 90, "max": 110}
    # Noise from a picture beside the setting leaves its range as it is.
    assert range_of(f"90°C - 110°C SEE {UNSURE} é") == {"min": 90, "max": 110}
