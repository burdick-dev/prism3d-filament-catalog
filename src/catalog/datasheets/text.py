"""Helpers for tables that a PDF's text layer has flattened to lines."""

import re
from collections.abc import Sequence

from catalog.datasheets.record import Range, num


def sections(lines: list[str]) -> dict[str, list[str]]:
    """The lines under each "• Heading", by heading. The bullet may be a line of its own."""
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    bullet = False
    for line in lines:
        # A bullet the PDF draws apart from its heading reads as a line of its own.
        heading = re.match(r"^\s*(.+?)\s*$", line) if bullet else re.match(r"^•\s*(.+?)\s*$", line)
        bullet = line.strip() == "•"
        if bullet:
            continue
        if heading:
            current = []
            found[heading[1]] = current
        elif current is not None:
            current.append(line.strip())
    return found


def rows_of(lines: list[str], labels: list[re.Pattern[str]]) -> list[str]:
    """The table's rows: a line matching one of ``labels`` starts a row, and every other line
    continues the row above, because the PDF wraps a long cell onto its own line. Lines before the
    first label are left out."""
    rows: list[list[str]] = []
    for line in lines:
        if line == "":
            continue
        if any(label.search(line) for label in labels):
            rows.append([line])
        elif rows:
            rows[-1].append(line)
    return [" ".join(row) for row in rows]


def columns_of(lines: list[str], value: re.Pattern[str]) -> list[str]:
    """A table the PDF wrote a column at a time, as rows "label | value": the run of labels that
    ``lines`` starts with, up to the first line ``value`` matches, then as many values."""
    labels: list[str] = []
    for line in lines:
        if value.search(line):
            break
        labels.append(line)
    values = lines[len(labels) : 2 * len(labels)]
    return [f"{label} | {cell}" for label, cell in zip(labels, values, strict=False)]


_number = r"(\d+(?:\.\d+)?)"
#: A bound, a number, and a second number after a dash; the first may carry its unit, "240°C - 260°C".
_range = re.compile(rf"(<|>|≤|≥|\b[Uu]p to\b)?\s*{_number}(?:\s*°\s*C)?(?:\s*[-~]\s*{_number})?")


def group_of(pattern: re.Pattern[str], text: str) -> str | None:
    """The first group of ``pattern``'s first match in ``text``, such as a sheet's version; ``None``
    when it does not match."""
    found = pattern.search(text)
    return None if found is None else found[1]


#: What OCR writes in place of a number it is unsure of (catalog.datasheets.ocr): a table row with one
#: is read as no value, never as what is left of it, and a setting as no value when it is in its range.
UNSURE = "\ufffd"


#: An end OCR was unsure of right after a range's first: "90 °C - \ufffd" or "90 °C \ufffd" may be 90 to
#: any number.
_unsure_end = re.compile(rf"\s*(?:°\s*C)?\s*[-~]*\s*{UNSURE}")


def range_of(row: str) -> Range | None:
    """The first range in a row: "240 - 270 °C" is both ends, "< 300 mm/s" or "Up to 300 mm/s" only the highest, and
    "140 mm/s" one value for both. ``None`` when the row has no number, such as "Turn on", or OCR was
    unsure of a number in or right after the range (:data:`UNSURE`); one further on, such as noise
    from a picture beside it, leaves the range as it is."""
    match = _sure_range(row)
    if match is None:
        return None
    low = num(float(match[2]))
    high = None if match[3] is None else num(float(match[3]))
    if match[1] in ("<", "≤") or (match[1] or "").lower() == "up to":
        return {"min": None, "max": low}
    if match[1] in (">", "≥"):
        return {"min": low, "max": None}
    return {"min": low, "max": low if high is None else high}


def _sure_range(row: str) -> re.Match[str] | None:
    """The first range in a row, unless OCR was unsure of a number in it or right after it."""
    match = _range.search(row)
    if match is None or UNSURE in row[: match.end()] or _unsure_end.match(row, match.end()):
        return None
    return match


_spread = re.compile(rf"{_number}\s*(?:°C)?\s*±\s*{_number}")


def spread_of(row: str) -> Range | None:
    """A setting given around its middle, "260°C ± 10", as both ends, 250 to 270; any other as
    :func:`range_of` reads it."""
    match = _spread.search(row)
    if match is None:
        return range_of(row)
    middle, around = float(match[1]), float(match[2])
    return {"min": num(middle - around), "max": num(middle + around)}


def setting_of(text: str, label: str) -> Range | None:
    """The setting on the line of ``text`` that ``label``, a pattern, starts (:func:`spread_of`);
    ``None`` when no line does."""
    found = re.search(rf"^{label} (.+)$", text, re.MULTILINE)
    return None if found is None else spread_of(found[1])


def span_of(ranges: Sequence[Range | None]) -> Range | None:
    """One range over every one given, such as a setting's for standard and for high speed. An end
    that one of them leaves open stays open."""
    given = [each for each in ranges if each is not None]
    if not given:
        return None
    lows = [each["min"] for each in given if each["min"] is not None]
    highs = [each["max"] for each in given if each["max"] is not None]
    return {
        "min": min(lows) if len(lows) == len(given) else None,
        "max": max(highs) if len(highs) == len(given) else None,
    }


_folds = str.maketrans(
    {"＜": "<", "＞": ">", "（": "(", "）": ")", "，": ",", "；": ";", "：": ":", "–": "-", "—": "-", "‐": "-"}
)


def normalize(text: str) -> str:
    """Full-width punctuation and the sheets' spelling variants, made plain."""
    text = text.translate(_folds).replace("℃", "°C")
    # "6.3% ± 1.2%" as "6.3 ± 1.2 %", the way most rows write it.
    text = re.sub(r"(\d+(?:\.\d+)?)\s*(%|MPa|°C|kJ/m²)\s*±\s*(\d+(?:\.\d+)?)\s*\2", r"\1 ± \3 \2", text)
    text = re.sub(r"N\s*/\s*A", "N/A", text)
    text = re.sub(r"\bMPA\b", "MPa", text)
    return text.replace("\r", "")


#: A sheet's opening sentence naming its product: "Rock PLA is a unique PLA composite …", or
#: "PolyMide™ PA12-CF is a carbon fiber reinforced PA12 …". The name is a few words that start with
#: a capital or a digit, and are not a word such as "It" or "This" standing for one.
_opening = re.compile(
    r"^(?!(?:It|This|That|These|There|The|Each|All|Our)\b)(?P<name>[A-Z0-9][\w™®+.\-]*(?: [\w™®+.\-]+){0,5}) is an? "
)


def opening_title(lines: list[str]) -> str | None:
    """The product the sheet's first line of the form "<Product> is a …" names, for a sheet whose
    title is not in its text layer; none when no line opens so."""
    return next((found["name"] for line in lines if (found := _opening.match(line))), None)
