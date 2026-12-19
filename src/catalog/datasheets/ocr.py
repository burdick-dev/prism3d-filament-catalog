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

A misread number is the danger: "4.3" read as "43" passes every check. So a word with a digit in it,
as "43" or "250°C", that Tesseract is less than :data:`SURE` sure of is written as
catalog.datasheets.text.UNSURE, which no row or setting is read from: what is left of "55 - 60"
without its "55" is not 60. On Fiberlogy's sheets every value is read at 74 or more, and the strays
read from a picture beside a table, as the "7" of "Bed Temperature: 90°C 7", at 60 or less.

PDFium is not safe to call from two threads at once, and collect reads several sites' sheets at
once, so one sheet is read at a time.
"""

import re
import threading
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]
import tesserocr  # type: ignore[import-untyped]

from catalog.datasheets.text import UNSURE

#: How finely a page is drawn for Tesseract, in dots per inch.
DPI = 300
#: The folder of the pinned model.
TESSDATA = Path(__file__).parent / "tessdata"
#: How sure, out of 100, Tesseract must be of a number for it to stay in the text.
SURE = 60

#: A word with a number in it, as "90" or "1.75", or with its unit, as "250°C"; not a unit's power,
#: as the 2 of "kJ/m?2" or "m2".
_NUMBER = re.compile(r"(?<![A-Za-z/?^])\d")
#: One sheet at a time through PDFium and Tesseract.
_one_at_a_time = threading.Lock()
#: How Tesseract writes a unit's superscript 2, as "kJ/m?2" for "kJ/m²".
_SQUARED = re.compile(r"(?<=/m)\?2\b")


def ocr_text(data: bytes) -> str:
    """A PDF's text as Tesseract reads its pages, every page in order, each line's words apart by
    one space, and a number it is unsure of written as :data:`UNSURE`."""
    pages: list[str] = []
    with _one_at_a_time:
        document = pdfium.PdfDocument(data)
        try:
            with tesserocr.PyTessBaseAPI(path=f"{TESSDATA}/", lang="eng", psm=tesserocr.PSM.SINGLE_BLOCK) as api:
                for page in document:
                    api.SetImage(page.render(scale=DPI / 72).to_pil().convert("L"))
                    api.Recognize()
                    pages.extend(_lines(api))
        finally:
            document.close()
    return _SQUARED.sub("2", "\n".join(pages))


def _lines(api: tesserocr.PyTessBaseAPI) -> list[str]:
    """The lines of a recognised page, each its words, with :data:`UNSURE` for a word with a number
    Tesseract is unsure of; none for a page with no word."""
    lines: list[str] = []
    words: list[str] = []
    level = tesserocr.RIL.WORD
    found = _words_of(api)
    if found is None:
        return lines
    for word in tesserocr.iterate_level(found, level):
        words.extend(_word_of(word, level))
        if word.IsAtFinalElement(tesserocr.RIL.TEXTLINE, level):
            lines.append(" ".join(words))
            words = []
    return [line for line in lines if line]


def _words_of(api: tesserocr.PyTessBaseAPI) -> tesserocr.PyResultIterator | None:
    """The page's words to go through; ``None`` for a blank page, on which Tesseract's iterator would
    still give one word, with no text."""
    found = api.GetIterator()
    return None if found is None or not api.GetUTF8Text().strip() else found


def _word_of(word: tesserocr.PyResultIterator, level: int) -> list[str]:
    """A word as the text has it: :data:`UNSURE` for a number Tesseract is unsure of; none for no text."""
    text = word.GetUTF8Text(level)
    if not text:
        return []
    return [UNSURE if _NUMBER.search(text) and word.Confidence(level) < SURE else text]
