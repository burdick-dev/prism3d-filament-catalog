import hashlib
import io

from PIL import Image, ImageDraw, ImageFont

from catalog.datasheets.ocr import TESSDATA, ocr_text
from catalog.datasheets.pdf import has_words, text_of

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
