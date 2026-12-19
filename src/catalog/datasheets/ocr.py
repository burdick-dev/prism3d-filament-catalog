"""The text of a sheet drawn as pictures of its words, read by OCR.

A sheet with no text layer has nothing a quote could be checked against, so its pages are read
with Tesseract instead, and that text is the sheet's text everywhere: its reader reads it, the
checks check quotes against it, and catalog-verify derives it again from the same bytes. The text
must come out the same each time, so everything that makes it is pinned:

- Tesseract 5.5.4, built into the tesserocr wheel uv.lock pins;
- its English model, ``tessdata/eng.traineddata``, from tessdata_fast at commit 8741641 (Apache 2.0);
- each page drawn by pdfium (pypdfium2) at :data:`DPI` in grey, read as one block of text
  (``PSM.SINGLE_BLOCK``), which keeps a table's row on one line as a text layer does.

On one platform the text is the same every time. Across platforms it can differ in the noise read
from a picture's lines (an Apple Silicon Mac and Linux x86_64 do), never yet in a table's rows: the
catalog's text is Linux x86_64's, where collect and CI run.

A misread number is the danger: "37.6" read as "376" passes a check, or "31.6" every one. So a word
with a number in it, as "43" or "250°C", is written as catalog.datasheets.text.UNSURE, which no row
or setting is read from, unless Tesseract is at least :data:`SURE` sure of it and reads the same
there when the page is drawn again at :data:`CHECK_DPI`. What is left of "55 - 60" without its "55"
is not 60. On Fiberlogy's sheets every value is read at 74 or more, and the strays read from a
picture beside a table, as the "7" of "Bed Temperature: 90°C 7", at 60 or less. Tesseract is sure
of some misreads, as AzureFilm's small type, which it reads as "376", "31.6" and "37.6" for 37.6 at
300, 600 and 450 dpi: one that two drawings agree on is far less likely to be one.

PDFium is not safe to call from two threads at once, and collect reads several sites' sheets at
once, so one sheet is read at a time.
"""

import re
import threading
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import tesserocr  # type: ignore[import-untyped]

from catalog.datasheets.text import UNSURE

#: How finely a page is drawn for Tesseract, in dots per inch.
DPI = 300
#: How finely it is drawn again, for each number to be read the same.
CHECK_DPI = 450
#: The folder of the pinned model.
TESSDATA = Path(__file__).parent / "tessdata"
#: How sure, out of 100, Tesseract must be of a number for it to stay in the text.
SURE = 60

#: A word with a number in it, as "90" or "1.75", or with its unit, as "250°C"; not a unit's power or
#: part, as the 2 of "kJ/m?2" or "m2" or the 10 of "g/10", nor the 3 of "3D".
_NUMBER = re.compile(r"(?<![A-Za-z/?^\d])\d(?!D\b)")
#: Each number in a word, as the 45 and 60 of "45-60" or the 2.5 of "2.5%".
_NUMBERS = re.compile(r"\d+(?:[.,]\d+)?")
#: One sheet at a time through PDFium and Tesseract.
_one_at_a_time = threading.Lock()
#: How Tesseract writes a unit's superscript 2, as "kJ/m?2" for "kJ/m²".
_SQUARED = re.compile(r"(?<=/m)\?2\b")


@dataclass(frozen=True)
class _Word:
    """A word as Tesseract reads it: where it is on the page, in :data:`DPI`'s pixels, how sure of it
    Tesseract is, out of 100, and whether it ends its line."""

    text: str
    confidence: float
    box: tuple[float, float, float, float]
    ends_line: bool


def ocr_text(data: bytes) -> str:
    """A PDF's text as Tesseract reads its pages, every page in order, each line's words apart by
    one space, and a number it is unsure of written as :data:`UNSURE`."""
    pages: list[str] = []
    with _one_at_a_time:
        document = pdfium.PdfDocument(data)
        try:
            with tesserocr.PyTessBaseAPI(path=f"{TESSDATA}/", lang="eng", psm=tesserocr.PSM.SINGLE_BLOCK) as api:
                for page in document:
                    pages.extend(_lines(_read(api, page, DPI), _read(api, page, CHECK_DPI)))
        finally:
            document.close()
    return _SQUARED.sub("2", "\n".join(pages))


def _read(api: tesserocr.PyTessBaseAPI, page: pdfium.PdfPage, dpi: int) -> list[_Word]:
    """The words of a page drawn at ``dpi``, each where it is in :data:`DPI`'s pixels; none for a
    blank page."""
    api.SetImage(page.render(scale=dpi / 72).to_pil().convert("L"))
    api.Recognize()
    found = _words_of(api)
    if found is None:
        return []
    level = tesserocr.RIL.WORD
    return [_word_of(word, level, DPI / dpi) for word in tesserocr.iterate_level(found, level)]


def _words_of(api: tesserocr.PyTessBaseAPI) -> tesserocr.PyResultIterator | None:
    """The page's words to go through; ``None`` for a blank page, on which Tesseract's iterator would
    still give one word, with no text."""
    found = api.GetIterator()
    return None if found is None or not api.GetUTF8Text().strip() else found


def _word_of(word: tesserocr.PyResultIterator, level: int, scale: float) -> _Word:
    """A word from Tesseract's iterator, its box scaled by ``scale``."""
    left, top, right, bottom = word.BoundingBox(level) or (0, 0, 0, 0)
    box = (left * scale, top * scale, right * scale, bottom * scale)
    ends_line = word.IsAtFinalElement(tesserocr.RIL.TEXTLINE, level)
    return _Word(word.GetUTF8Text(level) or "", word.Confidence(level), box, ends_line)


def _lines(words: list[_Word], again: list[_Word]) -> list[str]:
    """The lines of a page's words, with :data:`UNSURE` for a number Tesseract is unsure of or reads
    otherwise in ``again``, the page drawn at :data:`CHECK_DPI`."""
    lines: list[str] = []
    line: list[str] = []
    for word in words:
        if word.text:
            line.append(_as_text(word, again))
        if word.ends_line:
            lines.append(" ".join(line))
            line = []
    lines.append(" ".join(line))
    return [each for each in lines if each]


def _as_text(word: _Word, again: list[_Word]) -> str:
    """A word as the text has it: :data:`UNSURE` for a number below :data:`SURE`, or read otherwise
    where it is in ``again``."""
    if not _NUMBER.search(word.text):
        return word.text
    sure = word.confidence >= SURE and set(_NUMBERS.findall(word.text)) <= set(_NUMBERS.findall(_there(word, again)))
    return word.text if sure else UNSURE


def _there(word: _Word, again: list[_Word]) -> str:
    """What ``again`` reads where ``word`` is: its words that overlap the word's box, apart by a
    space. They may split or join words otherwise, as "45-60" for "45" and "60", or "250 °C" for
    "250°C", so only their numbers are compared."""
    left, top, right, bottom = word.box
    return " ".join(
        other.text
        for other in again
        if other.box[0] < right and left < other.box[2] and other.box[1] < bottom and top < other.box[3]
    )
