"""One row of any maker's results table into measurements, whatever order its columns come in.

A row is taken apart piece by piece: its label, direction, test standards, test conditions, unit,
and what is left, which must be exactly one result (or, where the maker says so, one per column).
Anything else is left out rather than guessed.
"""

import math
import re
from dataclasses import dataclass
from typing import Literal

from catalog.datasheets.record import Direction, Measurement, num
from catalog.datasheets.text import UNSURE, normalize
from catalog.datasheets.vocabulary import Named, term_of


@dataclass(frozen=True)
class Piece:
    """A piece of a row that is not its result, by where it sits."""

    start: int
    end: int
    text: str


_number = r"-?\d+(?:\.\d+)?"
_standards = re.compile(
    # The standard's year may follow its colon after a space, as in "ISO 306: 2022"; its parts may
    # be listed, as American Filament's "ISO 527 -1/- 2" and "ISO 75-1/-2"; and its method may carry
    # a number, as "ISO 306/A50".
    r"\b(?:ISO|ASTM|GB\s*/\s*T|DIN|EN|IEC|UL)[\s-]*[A-Z]?[\s-]*\d+"
    r"(?:\s?-\d+/-\s?\d+|[.\-/:]\d+|:\s+(?:19|20)\d\d\b)*"
    r"(?:/\d*[A-Z]\d*\b|(?<=\d)[A-Z]\b|-[A-Z]\b)?|\b(?:DSC|TGA)\b"
    # An ASTM method by its number alone, as Spectrum writes "D 792" and "E 2092", and Filamentive
    # "D12386" for D1238.
    r"|\b[DE]\s?\d{3,5}\b"
)
_conditions = [
    # FormFutura writes "260° C/5Kg".
    re.compile(rf"{_number}\s*°C\s*[,/]\s*{_number}\s*[Kk]g"),
    re.compile(rf"{_number}\s*°C\s*,\s*{_number}\s*%\s*RH"),
    # Arianeplast writes "(5 mm/Min)".
    re.compile(rf"{_number}\s*(?:mm|°C)\s*/\s*(?:[Mm]in|h)\b"),
    # How long a piece was soaked, as Arianeplast's "après 24 Heures".
    re.compile(rf"{_number}\s*Heures\b"),
    # How long and how warm a piece was soaked, as Spectrum's "Water absorption, 23°C/24h".
    re.compile(rf"{_number}\s*°C\s*/\s*{_number}\s*h\b"),
    # A load, as "2.16 kg"; not a unit per area, as "630 kg/cm2" or "2,09 J/cm2", or per metre, as "16 J/m".
    re.compile(rf"{_number}\s*(?:kg|J|N)\b(?!\s*f?\s*/\s*[cm]?m)"),
    # Not across the gap a piece already taken out leaves, as in "at 0.45 MPa ISO75 55.8 °C".
    re.compile(rf"(?:@|\bat)\s{{0,2}}{_number}\s*°C"),
    # A test piece's size, as in "sample 80x10x4 mm", or its thickness, as Spectrum's "Flexural
    # Modulus, 3.2mm (15mm/min)".
    re.compile(rf"(?<=,)\s*{_number}\s*mm\b(?!\s*/)"),
    # The same first in its bracket, as FormFutura's "Notched Izod impact strength (3.2mm, 23°C)".
    re.compile(rf"(?<=\(){_number}\s*mm(?=\s*,)"),
    re.compile(rf"{_number}\s*x\s*{_number}\s*x\s*{_number}\s*mm\b"),
    # A load restated in imperial units, as in "0.45 MPa (66psi)" or NinjaTek's "@ 66psi/ 0.45 MPa".
    re.compile(rf"\(\s*{_number}\s*psi\s*\)|{_number}\s*psi\b"),
    # NinjaTek's test temperature, as in "(notched Izod, 23C)".
    re.compile(rf",\s*{_number}\s*C\)"),
    # Siraya Tech writes a test's temperature as "Notched 72F", and a standard's own method as "ISO 62 Method 1".
    re.compile(rf"\b{_number}\s*°?F\b"),
    re.compile(r"\bMethod\s*\d\b"),
    # The strain a secant modulus is taken at, as in Mitsubishi's "Flexural Modulus - 1% Secant".
    re.compile(rf"{_number}\s*%\s*Secant\b"),
    # How long a piece was soaked, as in "Water Absorption (24h)" or FiberThree's "(after 24h)".
    re.compile(rf"\(\s*(?:after\s+)?{_number}\s*h\s*\)"),
    # NinjaTek's "Moisture Absorption - 24 hours". Not Prusament's "in 24 hours", a moisture uptake it
    # leaves unread.
    re.compile(rf"(?<=-\s){_number}\s*hours\b"),
    # FiberThree's test piece, ISO 527's "Typ 1A", and the angle its lines were printed at, "(+ 45°/-45°)".
    re.compile(r"\bTyp\s*\d[A-Z]\b"),
    re.compile(r"\(\s*\+?\s*\d+°(?:\s*/\s*-\d+°)?\s*\)"),
]
_temperature = re.compile(r"-?\d+(?:\.\d+)?\s*°C")
#: Units as makers write them, and as the records write them; a unit the records do not use is
#: converted to one they do (:data:`_conversions`).
_units: list[tuple[re.Pattern[str], str]] = [
    # FormFutura and Spectrum write "kg/cm2", 3D Fuel "Kgf/cm2", 3DJAKE "kg / cm²": kilograms-force.
    # Not Nebula's "5Kg /cm", the load of a Vicat test, which has no power.
    (re.compile(r"kg\s*f?\s*/\s*cm\s*\^?\s*[2²]", re.IGNORECASE), "kgf/cm2"),
    # FiberThree's "MPa (N/mm²)": the same unit twice.
    (re.compile(r"(?<![kK])N\s*/\s*mm\s*\^?\s*[2²]"), "MPa"),
    # An impact strength in foot-pounds per square inch, as FormFutura's "2.57 ft.lb/in2". Not 3D
    # Fuel's "ft-lb/in", per inch of a notch, beside which it gives J/m.
    (re.compile(r"ft\s*[.\-·]?\s*lbf?\s*/\s*in\s*\^?\s*[2²]", re.IGNORECASE), "ft·lbf/in2"),
    (re.compile(r"(?<![kK])J\s*/\s*cm\s*\^?\s*[2²]"), "J/cm2"),
    # Nebula writes its units in capitals, as in "G / CM3", and Filamentive "gr/10 min".
    (re.compile(r"gr?\s*/\s*10\s*min", re.IGNORECASE), "g/10 min"),
    (re.compile(r"g\s*/\s*(?:cm\s*\^?\s*[3³]?|cc)(?![a-z])", re.IGNORECASE), "g/cm³"),
    (re.compile(r"[kK][jJ]\s*/\s*(?:[mM]\s*\^?\s*[2²]|㎡)"), "kJ/m2"),
    # An Izod result per metre of notch (ASTM D256), which only the width of its piece would turn into
    # kJ/m2, so it is kept as it is. Not the "J/m" of a "kJ/m" whose power is set apart, though a
    # value may follow its unit, as in "J/m 26". MatterHackers
    # writes "142 Jm-1".
    (re.compile(r"(?<![kK])J\s*/\s*m\b(?!\s*\^?\s*(?:²|2(?![.,]?\d)))|(?<![kK])Jm-1(?!\d)"), "J/m"),
    # eSUN writes "Mpa" as often as "MPa", and Spectrum "Gpa".
    (re.compile(r"G[Pp]a"), "GPa"),
    (re.compile(r"M[Pp]a"), "MPa"),
    (re.compile(r"°C"), "°C"),
    (re.compile(r"%"), "%"),
]
#: Each unit the records do not use, as the one they do and what to multiply by. A conversion that
#: is not by a power of ten keeps the digits the sheet gave, and at least three (:func:`_converted`).
_conversions: dict[str, tuple[str, float]] = {
    "GPa": ("MPa", 1000),
    "kgf/cm2": ("MPa", 0.0980665),
    "ft·lbf/in2": ("kJ/m2", 2.101522),
    "J/cm2": ("kJ/m2", 10),
}
#: A range, as "55-60", "2~4" or "20 to 24": one result, from its lowest to its highest.
_span = re.compile(rf"(?<![\d.])(?P<low>{_number})\s*(?:-|~|\bto\b)\s*(?P<high>{_number})(?![\d.])")
#: Which end of a range a bound gives: "< 0.3" its highest, "> 124.8" its lowest.
_ends = {"<": "high", "≤": "high", "up to": "high", ">": "low", "≥": "low", "from": "low"}
#: A bound written after its value, as FormFutura's "35% (Min)".
_limit = re.compile(r"\(\s*(min|max)\.?\s*\)", re.IGNORECASE)
_result = re.compile(
    rf"(?P<bound>(?:[<>≤≥~]|\b(?:from|up to)\b)\s*)?(?P<value>{_number})(?:\s*(?:±|\+/-)\s*(?P<pm>\d+(?:\.\d+)?))?"
)
#: "(X-Y)", "X-Z", or "(XY axis)" as eSUN writes it.
#: A direction in brackets, alone or before the unit, as Panchroma's "(Z, MPa)", or written out.
_directions = re.compile(r"\((?:X-?Y|X-?Z|Z-?X|Z)(?:\s*axis)?\)|(?<=\()Z(?=\s*,)|\b(?:X-Y|X/Y|X-Z|Z-X)\b")


@dataclass(frozen=True)
class Result:
    """One result a row states, in the unit records hold it in: what is left of the row once its
    label, direction, standards, test conditions and unit are taken out. A range or a bound has no
    ``value``, but its ``low`` or ``high`` or both."""

    value: float | None
    plus_minus: float | None
    unit: str
    low: float | None = None
    high: float | None = None
    approximate: bool = False


@dataclass(frozen=True)
class _Stated:
    """One result as the row writes it, before its unit is converted."""

    value: str | None
    pm: str | None = None
    low: str | None = None
    high: str | None = None
    approximate: bool = False


@dataclass(frozen=True)
class _Apart:
    """A row taken apart."""

    row: str
    property: str
    direction: Direction | None
    method: list[Piece]
    unit: str
    values: list[_Stated]


#: What is left of a row that gives no result: "N/A", or a lone slash or dash.
_no_result = re.compile(r"\bN/A\b|(^|\s)[/-](\s|$)")


def _take_apart(source: str) -> _Apart | Literal["skip"] | None:
    """The row's pieces; ``"skip"`` and ``None`` as :func:`read_row` gives them."""
    row = plain(source)
    named = term_of(row)
    if named is None or named.term.property is None:
        return "skip"
    rest = _blank(row, named.start, named.end)
    direction = _direction_of(rest)
    rest = _directions.sub(lambda found: " " * len(found[0]), rest)
    loaded = _with_load(row, rest, named.term.property)
    if loaded is None:
        return None
    property, method, rest = loaded
    # A thermal result's own number is a temperature, so a temperature is no test condition of it.
    patterns = [_standards, *_conditions, *([] if named.term.kind == "thermal" else [_temperature])]
    rest, found_method = _without_method(rest, patterns)
    rest, found = _without_units(rest)
    values = _results_left(rest, found)
    if values is None or values == "skip":
        return values
    return _Apart(row, property, direction, method + found_method, found[0], values)


def _results_left(rest: str, units: list[str]) -> list[_Stated] | Literal["skip"] | None:
    """The results in what is left of a row, given in its one unit: ``"skip"`` for an empty one, "N/A"
    or a dash; ``None`` for a row in no unit or several."""
    if not _result.search(rest):
        return "skip" if _no_result.search(rest) else None
    return _stated_in(rest) if len(units) == 1 else None


def _with_load(row: str, rest: str, property: str) -> tuple[str, list[Piece], str] | None:
    """A heat deflection's property by its load, the load's pieces, and ``rest`` without them; any
    other property as it is. ``None`` for a heat deflection at no load the catalog keeps."""
    if property != "heat_deflection":
        return property, [], rest
    # The load can sit in the label itself, as in "HDT/B".
    load = _load_of(row)
    if load is None:
        return None
    property, pieces = load
    for piece in pieces:
        rest = _blank(rest, piece.start, piece.end)
    return property, pieces, rest


def _stated_in(rest: str) -> list[_Stated] | None:
    """The results left in a row once all else is taken out: each value with its ±; or one range,
    one bound, or one approximate value; ``None`` for any other mix."""
    spans = list(_span.finditer(rest))
    if spans:
        alone = len(spans) == 1 and not _result.search(_blank(rest, spans[0].start(), spans[0].end()))
        return [_Stated(None, low=spans[0]["low"], high=spans[0]["high"])] if alone else None
    values = list(_result.finditer(rest))
    limit = _limit.search(rest)
    if limit is None and not any(value["bound"] for value in values):
        return [_Stated(value["value"], value["pm"]) for value in values]
    if len(values) != 1:
        return None
    one = _one_bound(values[0], limit)
    return None if one is None else [one]


def _one_bound(value: re.Match[str], limit: re.Match[str] | None) -> _Stated | None:
    """A value written with a bound, "< 0.3", or a limit after it, "35 (Min)": the one end it gives,
    or an approximate value for "~"; ``None`` for one that has a ± or both a bound and a limit."""
    bound = (value["bound"] or "").strip().lower()
    if bound == "~":
        return _Stated(value["value"], value["pm"], approximate=True)
    end = None if value["pm"] is not None else _end_of(bound, limit)
    if end == "low":
        return _Stated(None, low=value["value"])
    return None if end is None else _Stated(None, high=value["value"])


def _end_of(bound: str, limit: re.Match[str] | None) -> str | None:
    """Which end a bound sign, "<", or a limit, "(Min)", gives: ``None`` for both, or neither."""
    if bound:
        return None if limit is not None else _ends.get(bound)
    if limit is None:
        return None
    return "low" if limit[1].lower() == "min" else "high"


def _without_method(rest: str, patterns: list[re.Pattern[str]]) -> tuple[str, list[Piece]]:
    """``rest`` with each standard and test condition ``patterns`` find blanked out, and those pieces."""
    method: list[Piece] = []
    for pattern in patterns:
        for piece in _pieces(rest, pattern):
            method.append(piece)
            rest = _blank(rest, piece.start, piece.end)
    return rest, method


def _without_units(rest: str) -> tuple[str, list[str]]:
    """``rest`` with each unit blanked out, and the distinct units found, in the order found."""
    found: list[str] = []
    for pattern, unit_name in _units:
        for piece in _pieces(rest, pattern):
            if unit_name not in found:
                found.append(unit_name)
            rest = _blank(rest, piece.start, piece.end)
    return rest, found


def results_in(source: str) -> list[Result]:
    """Every exact result ``source`` states, apart from its test conditions: none when the row cannot
    be taken apart exactly. "Melt Index 210 °C, 2.16 kg 34.2 g/10 min" states 34.2 g/10 min alone."""
    apart = _take_apart(source)
    return _results(apart) if isinstance(apart, _Apart) else []


def _results(apart: _Apart) -> list[Result]:
    unit, scale = _conversions.get(apart.unit, (apart.unit, 1))

    def converted(written: str | None) -> float | None:
        return None if written is None else _converted(written, scale)

    return [
        Result(
            converted(each.value),
            converted(each.pm),
            unit,
            converted(each.low),
            converted(each.high),
            each.approximate,
        )
        for each in apart.values
    ]


def _converted(written: str, scale: float) -> float:
    """A number as the sheet writes it, times ``scale``: exactly for a power of ten, as 1.6 GPa is
    1600 MPa; otherwise to as many significant digits as the sheet gave, and at least three, as
    630 kg/cm2 is 61.8 MPa."""
    value = float(written) * scale
    if value == 0 or math.log10(scale).is_integer():
        return _round(value)
    digits = max(3, len(written.lstrip("-").replace(".", "").lstrip("0").rstrip("0" if "." not in written else "")))
    return _round(round(value, digits - 1 - math.floor(math.log10(abs(value)))))


def read_row(
    source: str, conditioning: str | None = None, columns: list[Direction] | None = None
) -> list[Measurement] | Literal["skip"] | None:
    """The measurements in a row.

    ``"skip"`` for a row that is not a result the catalog keeps, or one the maker left empty;
    ``None`` for one that cannot be taken exactly, so it is left out. ``conditioning`` is how the
    table's specimens were kept, such as ``dry``, when its heading says; ``columns`` the direction of
    each value column, for a table with one column per direction.
    """
    if UNSURE in source:
        # A number OCR was unsure of: what is left of the row is not its result.
        return None
    apart = _take_apart(source)
    if not isinstance(apart, _Apart):
        return apart
    row, property, values = apart.row, apart.property, apart.values
    directions = _directions_of(
        len(values), apart.direction, columns, bool(re.search(r"\bnotched\b", row, re.IGNORECASE))
    )
    if directions is None:
        return None
    each, notched = directions
    taken: list[Measurement] = []
    for at, result in enumerate(_results(apart)):
        # Of an unnotched-then-notched pair, the second is notched.
        name = (f"{property}_notched" if at == 1 else property) if notched else _notched_name(property, row)
        measurement: Measurement = {
            "property": name,
            "direction": each[at] if at < len(each) else None,
            "value": result.value,
            "plus_minus": result.plus_minus,
            "unit": result.unit,
            "standard": _method_of(row, apart.method),
            "conditioning": conditioning,
            "source_quote": source,
        }
        _extend(measurement, result)
        taken.append(measurement)
    return taken


#: Why :func:`read_row` takes no result from a row, as an erratum gives it (:func:`why_unread`).
OCR_UNSURE = "text recognition was unsure of a digit in its row"
NO_BREAK = "the test piece did not break, so the sheet gives no number"
SPLIT_NUMBER = "its number has a gap in it, as the sheet's text gives it"
UNREAD_UNIT = "its unit is one the row reader does not take, such as kg·cm/cm, psi or cm³/10 min"
NO_NUMBER = "its row has no number besides its test conditions"
NO_LOAD = "a heat deflection whose row does not give a load the catalog keeps, 0.45 or 1.8 MPa"
SEVERAL_LOADS = "a heat deflection whose row gives more than one load"
NO_UNIT = "its row gives no unit"
SEVERAL_UNITS = "its row gives more than one unit"
UNCLEAR_BOUND = "its number is a bound written twice, or one with a ±"
SEVERAL_NUMBERS = "its row has more than one number, and does not say which is the result"

_no_break = re.compile(r"\b(?:no|not|non)\s+break|\bNB\b", re.IGNORECASE)
#: "0. 3 5", "3 .9", "± 5 2.4", and "2 800 MPa", its thousands apart.
_split_number = re.compile(r"\d\s+\.\s*\d|\d\.\s+\d|±\s*\d+\s+\d|(?<![\d.])\d{1,3}\s\d{3}(?=\s*MPa)")
#: Units :data:`_units` lacks. Not a "kJ/m 2" whose power is set apart.
_unread_units = re.compile(
    r"kgf?\s*[·∙*.]?\s*cm\s*/\s*cm|cm\s*[3³]\s*/\s*10|\bk?psi\b|\bppm\b|\bg\s*/\s*min\b|\bkJ\s*/\s*m\b(?!\s*\^?\s*[2²])",
    re.IGNORECASE,
)


def why_unread(source: str) -> str | None:
    """Why :func:`read_row` takes no result from ``source``: the first cause that holds, from what no
    reader could mend to what one may; ``None`` for a row it takes or passes over."""
    if UNSURE in source:
        return OCR_UNSURE
    if read_row(source) is not None:
        return None
    row = plain(source)
    if _no_break.search(row):
        return NO_BREAK
    named = term_of(row)
    return None if named is None else _why_no_result(row, named)


def _why_no_result(row: str, named: Named) -> str:
    """Why a row that names a property gives no one result: from its numbers as written, then from what
    is left of them once its loads and method are taken out."""
    # A load can sit in the label itself, as in "HDT/B", so they are looked for in the whole row.
    loads = _pieces(row, _loads) if named.term.property == "heat_deflection" else None
    rest = _without_label(row, named, loads or [])
    if _split_number.search(rest):
        return SPLIT_NUMBER
    if loads is None and _unread_units.search(rest):
        return UNREAD_UNIT
    rest, _ = _without_method(rest, _conditions if named.term.kind == "thermal" else [*_conditions, _temperature])
    return _why_no_value(rest, None if loads is None else _why_no_load(row, loads))


def _without_label(row: str, named: Named, loads: list[Piece]) -> str:
    """``row`` with its label, directions, ``loads`` and standards blanked out."""
    rest = _directions.sub(lambda found: " " * len(found[0]), _blank(row, named.start, named.end))
    for load in loads:
        rest = _blank(rest, load.start, load.end)
    return _without_method(rest, [_standards])[0]


def _why_no_load(row: str, loads: list[Piece]) -> str | None:
    """Why a heat deflection has no load of the catalog's: the row gives more than one, or none of
    them; ``None`` when it has one."""
    if _load_of(row) is not None:
        return None
    return SEVERAL_LOADS if len({_load_name(load.text) for load in loads}) > 1 else NO_LOAD


def _why_no_value(rest: str, no_load: str | None) -> str:
    """Why what is left of a row, its method taken out, is no one result: it has no number, or else
    ``no_load``, its units, or its numbers."""
    rest, units = _without_units(rest)
    if not _result.search(rest):
        return NO_NUMBER
    if no_load is not None:
        return no_load
    if len(units) != 1:
        return SEVERAL_UNITS if units else NO_UNIT
    values = list(_result.finditer(rest))
    bound = values[0]["bound"] or _limit.search(rest)
    return UNCLEAR_BOUND if len(values) == 1 and bound else SEVERAL_NUMBERS


def _extend(measurement: Measurement, result: Result) -> None:
    """What a result that is not one exact value adds to its measurement: the ends of its range or
    bound, or that it is approximate."""
    if result.value is None:
        measurement["low"], measurement["high"] = result.low, result.high
    elif result.approximate:
        measurement["approximate"] = True


def label_of(source: str) -> tuple[str | None, Direction | None]:
    """The property a row names and the direction it states, for a row that cannot be read whole:
    ``heat_deflection`` without its load when the row names none, ``None`` when no term names it."""
    row = plain(source)
    named = term_of(row)
    if named is None or named.term.property is None:
        return None, _direction_of(row)
    property = named.term.property
    if property == "heat_deflection":
        load = _load_of(row)
        property = property if load is None else load[0]
    return _notched_name(property, row), _direction_of(_blank(row, named.start, named.end))


def plain(row: str) -> str:
    """The row without what trips the pieces up: footnote marks, odd spellings, decimal commas."""
    row = normalize(row).replace("㎡", "m²")
    row = re.sub(r"[　-鿿]+", " ", row)
    row = re.sub(r"[’`´]", "'", row)
    row = re.sub(r"[˚º]\s*C|°\s+C|℃|\boC\b|(?<=\()C(?=\))", "°C", row)
    # Voxel PLA writes degrees as a bare "C": "(240C/2.16KG)", and "72 C" at the row's end.
    row = re.sub(r"(?<=\d)C(?=/\d)|(?<=\d) C$", lambda found: found[0].replace("C", "°C"), row)
    row = re.sub(r"(?<=\d)KG\b", "kg", row)
    # "Elongation at breakX-Y": a direction run into the label.
    row = re.sub(r"(?<=[a-z])(?=X-[YZ]\b)", " ", row)
    # Inslogic writes "(X - Y, 23 °C)".
    row = re.sub(r"\bX\s+-\s+Y\b", "X-Y", row)
    # FiberThree writes "x-y (0°)", and its thousands the German way, "MPa (N/mm²) 12.200".
    row = re.sub(r"\bx-y\b", "X-Y", row)
    row = re.sub(r"(?<=MPa \(N/mm²\) )(\d{1,2})\.(\d{3})(?!\d)", r"\1\2", row)
    row = re.sub(r"(\d)\*+", r"\1", row)
    # AURAPOL's piece thickness in brackets, alone or before what the row measures, "(3.2mm)" and
    # "(3.2 mm/yield)", so "Tensile strenght (yield)" is its yield strength.
    row = re.sub(r"\(\s*\d+(?:[.,]\d+)?\s*mm\s*/\s*(?=yield|break)", "(", row)
    row = re.sub(r"\(\s*\d+(?:[.,]\d+)?\s*mm\s*\)", " ", row)
    # How a piece was made, whose "3" is no result; and MN/m², which is MPa by another name.
    row = re.sub(r"\b3D[\s-]print(?:ed|ing)\b", " ", row)
    row = re.sub(r"(?<![a-z])MN\s*/\s*m\s*[2²]", " MPa", row, flags=re.IGNORECASE)
    row = re.sub(r"\(\d\)", " ", row)
    row = re.sub(r"(\d),(\d{1,2})(?!\d)", r"\1.\2", row)
    # A modulus in kilograms-force is in the tens of thousands, which FormFutura writes "24.000" and
    # Spectrum "25 000".
    row = re.sub(r"(?<![\d.])(\d{1,3})[. ](\d{3})(?=\s*kg\s*f?\s*/\s*cm)", r"\1\2", row, flags=re.IGNORECASE)
    return _thousands.sub(_comma, row)


#: A number with three digits after its comma, and its unit: thousands, "2,650 MPa", or, as 3DJAKE
#: writes its decimals, "39,928 MPa".
_thousands = re.compile(
    r"(?P<whole>\d+),(?P<rest>\d{3})(?!\d)(?P<unit>\s*(?:MPa|%|[kK][jJ]\s*/\s*m|g\s*/\s*(?:cc|cm|10\s*min)))?"
)
#: A row of a strength, or of a strain at yield: neither is ever in the thousands.
_never_thousands = re.compile(r"\bstrength\b|(?:strain|elongation)\b.*\byield\b", re.IGNORECASE)
#: More than any plastic's result in a unit, by the unit's first letters. Only a modulus in MPa and an
#: elastomer's elongation are ever in the thousands.
_most = {"mpa": 100_000, "%": 1500, "kj/m": 1000, "g/cc": 1000, "g/cm": 1000, "g/10": 1000}


def _comma(found: re.Match[str]) -> str:
    """The number with its comma as the point it must be where no thousands are written so, "0,455",
    or they would be more than any plastic's result; else with no comma."""
    whole, rest, unit = found["whole"], found["rest"], found["unit"] or ""
    key = re.sub(r"\s", "", unit).lower()[:4]
    most = 1000 if key and _never_thousands.search(found.string) else _most.get(key, math.inf)
    point = whole == "0" or int(whole + rest) >= most
    return f"{whole}{'.' if point else ''}{rest}{unit}"


def _blank(row: str, start: int, end: int) -> str:
    return row[:start] + " " * (end - start) + row[end:]


def _pieces(row: str, pattern: re.Pattern[str]) -> list[Piece]:
    return [Piece(match.start(), match.end(), match[0]) for match in pattern.finditer(row)]


def _direction_of(row: str) -> Direction | None:
    # kexcelled heads its columns "X,Y-axis", flat, and "Z,X-axis", upright.
    if re.search(r"\(X-?Y(?:\s*axis)?\)|\bX[-/]Y\b|\bX,\s?Y-axis\b", row):
        return "XY"
    # Makers write the upright specimen as Z, X-Z or Z-X: loaded across its layers. A bare "Z" is one
    # where it ends the label, before the value: "Tensile Stress at Break Z | 35 MPa".
    if re.search(r"\((?:Z|X-?Z|Z-?X)(?:\s*axis)?\)|\(Z\s*,|\b(?:X-Z|Z-X)\b|\bZ,\s?X-axis\b|(?<!\S)Z(?=[\s|]+\d)", row):
        return "Z"
    return None


_loads = re.compile(
    # The loads in pounds per square inch too: 66 psi is method B's 0.45 MPa, 264 psi method A's 1.8 MPa,
    # but not the end of another number, such as 10.66 or 10,66 psi; and in kilograms-force per square
    # centimetre, 4.6 and 18.6 (or 18.56).
    r"(\d+(?:\.\d+)?)\s*MPa|(?<![\d.,])(?:66|264)\s*psi\b|HDT\s*/?\s*[AB]\b|method\s*[AB]\b"
    # The same loads in kilograms-force per square centimetre, as AURAPOL's "ASTM D648 (4.6 kg)".
    r"|(?<![\d.,])(?:4\.6|18\.5?6)\s*kgf?\b(?:\s*/\s*cm\s*[2²]?)?",
    re.IGNORECASE,
)


def _load_of(row: str) -> tuple[str, list[Piece]] | None:
    """Heat deflection at 0.45 MPa or 1.8 MPa, as the Open Filament Database names them, and where the
    row says so: once, or twice alike, as "Method A" beside "1.80 MPa"."""
    loads = _pieces(row, _loads)
    named = {_load_name(load.text) for load in loads}
    name = named.pop() if len(named) == 1 else None
    return None if name is None else (name, loads)


def _load_name(load: str) -> str | None:
    """The property one load makes a heat deflection, or ``None`` for a load of neither method."""
    if re.search(r"^0\.4[56]|^66\s*psi|^4\.6\s*kg|[/\s]B$", load, re.IGNORECASE):
        return "heat_deflection_045"
    return "heat_deflection_18" if re.search(r"^1\.8|^264\s*psi|^18\.5?6\s*kg|[/\s]A$", load, re.IGNORECASE) else None


def _directions_of(
    count: int, direction: Direction | None, columns: list[Direction] | None, notched: bool
) -> tuple[list[Direction | None], bool] | None:
    """Each value's direction and whether the second is notched: one value takes the row's
    direction; two values are a table's columns, or an impact row giving unnotched then notched."""
    if count == 1:
        return [direction], False
    if columns is not None and len(columns) == count and direction is None:
        return list(columns), False
    if count == 2 and notched:
        return [direction, direction], True
    return None


def _notched_name(property: str, row: str) -> str:
    impact = property in ("impact_strength", "izod_impact_strength")
    # "Unnotched" may be written "Un-notched", and kexcelled writes "Notch impact strength";
    # Filamentworld "Kerbschlagzähigkeit" and Arianeplast "Entaillé", but not "Non entaillé". ISO
    # 180/A (or /1A) is Izod's notched test, by its method alone.
    notched = bool(
        re.search(r"(?<!un)(?<!un-)notch(ed)?\b|kerbschlag|(?<!non )entaill", row, re.IGNORECASE)
        and not re.search(r"un-?notched", row, re.IGNORECASE)
    ) or bool(re.search(r"ISO\s*180\s*/\s*1?A\b", row))
    return f"{property}_notched" if impact and notched else property


def _method_of(row: str, method: list[Piece]) -> str | None:
    """The test method as the row writes it: neighbouring pieces kept together, others joined."""
    if not method:
        return None
    parts: list[str] = []
    open: Piece | None = None
    for piece in sorted(method, key=lambda piece: piece.start):
        if open is not None and re.fullmatch(r"[\s,;()]*", row[open.end : piece.start]):
            open = Piece(open.start, piece.end, row[open.start : piece.end])
        else:
            if open is not None:
                parts.append(open.text)
            open = piece
    if open is not None:
        parts.append(open.text)
    trimmed = (re.sub(r"^[\s,;)]+", "", re.sub(r"[\s,;(]+$", "", part)) for part in parts)
    # A bracket the row closes after a method it does not open before it, as "(DSC), 10°C/min".
    return ", ".join(_closed(part) if "(" in part else part.replace(")", "") for part in trimmed)


def _closed(part: str) -> str:
    """A method with the bracket closed that a value between its pieces left open: "3.2mm (50mm/min)"."""
    return part + ")" * (part.count("(") - part.count(")"))


def _round(value: float) -> float:
    return num(round(value * 1e6) / 1e6)
