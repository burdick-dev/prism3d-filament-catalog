"""The checks every published value passes, in place of a person reading each record against its sheet.

They are independent of the reader that took the value: a reader's mistake, or a value Claude made
up, fails them.

1. A result's quote is in the sheet's text, word for word. A quote rebuilt from a table's layout
   lists its cells apart by " | ", and each cell must be there.
2. The quote holds the result: its value, its ± and its unit, and its direction when it has one.
3. Every value is within what that property can be for a filament.
4. A result agrees with the Open Filament Database's, where both have the same one.

A value that fails is held back, never published.
"""

import contextlib
import copy
import math
import re
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict

from catalog.record import DatasheetRecord, Measurement, Range
from catalog.specimens import keep_printed
from catalog.text import normalize


@dataclass(frozen=True)
class Problem:
    """One value that failed, and why. ``field`` is a setting's name, or a result's property."""

    field: str
    quote: str | None
    reason: str


class OfdbResult(TypedDict):
    property: str
    direction: str | None
    value: float
    unit: str


class OfdbFilament(TypedDict):
    """The parts of an Open Filament Database filament these checks read."""

    mechanical: NotRequired[list[OfdbResult] | None]


@dataclass(frozen=True)
class _Bound:
    unit: str
    min: float
    max: float


#: What a property can be, in the unit the records use.
_bounds: dict[str, _Bound] = {
    "tensile_strength": _Bound("MPa", 1, 250),
    "tensile_modulus": _Bound("MPa", 1, 25000),
    "tensile_strength_yield": _Bound("MPa", 1, 250),
    "elongation_at_yield": _Bound("%", 0.1, 100),
    "flexural_strength": _Bound("MPa", 1, 400),
    "flexural_modulus": _Bound("MPa", 1, 25000),
    "elongation_at_break": _Bound("%", 0.1, 1500),
    "impact_strength": _Bound("kJ/m2", 0.1, 300),
    "impact_strength_notched": _Bound("kJ/m2", 0.1, 300),
    "izod_impact_strength": _Bound("kJ/m2", 0.1, 300),
    "izod_impact_strength_notched": _Bound("kJ/m2", 0.1, 300),
    "heat_deflection_18": _Bound("°C", 20, 350),
    "heat_deflection_045": _Bound("°C", 20, 350),
    "vicat_softening": _Bound("°C", 20, 350),
    "melt_flow_rate": _Bound("g/10 min", 0.1, 200),
    "melting_temperature": _Bound("°C", 50, 450),
    "glass_transition": _Bound("°C", -100, 350),
    "crystallization_temperature": _Bound("°C", 20, 350),
    "water_absorption": _Bound("%", 0, 20),
}

#: What a setting can be.
_settings: dict[str, tuple[float, float]] = {
    "density": (0.7, 5),
    "nozzle": (150, 500),
    "bed": (0, 150),
    "chamber": (0, 100),
    "drying_temperature": (30, 150),
    "drying_hours": (0.5, 48),
    "fan": (0, 100),
    "print_speed": (1, 1000),
    "min_nozzle": (0.1, 1.2),
}

#: The sha256 of no bytes at all.
_empty_file = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _squeeze(text: str) -> str:
    """Whitespace closed up, so a row the PDF wrapped still matches."""
    return re.sub(r"\s+", " ", text).strip()


def _unit_key(text: str) -> str:
    """A unit as plain letters, so "kJ/m²" and "kJ/m2" are one unit."""
    return re.sub(r"\s+", "", text.replace("㎡", "m2").replace("²", "2").replace("³", "3")).lower()


def _js(number: float) -> str:
    """A number as JavaScript writes it in a message: 34, not 34.0."""
    return str(int(number)) if number == int(number) else repr(number)


def numbers_in(quote: str) -> list[float]:
    """Every number written in ``quote``: with a decimal point, a decimal comma, and thousands separators."""
    found: list[float] = []
    # A minus sign counts only before a number, not as a dash after one, as in "ISO 527-2".
    for match in re.finditer(r"(?:(?<![0-9A-Za-z])-)?\d+(?:[.,]\d+)*", quote.replace("−", "-")):
        written = match[0]
        # "1.2.3" is no number at all.
        with contextlib.suppress(ValueError):
            found.append(float(written.replace(",", "")))
        if re.fullmatch(r"-?\d+,\d+", written):
            found.append(float(written.replace(",", ".")))
    return [number for number in found if math.isfinite(number)]


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1, abs(a))


def _writes(quote: str, value: float, unit: str) -> bool:
    """Whether ``quote`` writes ``value``, allowing for GPa a record holds as MPa."""
    numbers = numbers_in(quote)
    if any(_same(number, value) for number in numbers):
        return True
    return unit == "MPa" and "GPa" in quote and any(_same(number * 1000, value) for number in numbers)


def _result_problems(result: Measurement) -> list[str]:
    """Checks 2 and 3 for one result."""
    problems: list[str] = []
    quote = result["source_quote"]
    value, pm, unit = result["value"], result["plus_minus"], result["unit"]
    if not _writes(quote, value, unit):
        problems.append(f"the quote does not hold {_js(value)}")
    if pm is not None and not _writes(quote, pm, unit):
        problems.append(f"the quote does not hold ± {_js(pm)}")
    unit_written = _unit_key(unit) in _unit_key(quote) or (unit == "MPa" and "GPa" in quote)
    if not unit_written:
        problems.append(f"the quote does not give the unit {unit}")
    if result["direction"] == "XY" and not re.search(r"X\s*-?\s*Y", quote):
        problems.append("the quote does not say X-Y")
    if result["direction"] == "Z" and not re.search(r"(?<![A-Za-z])Z(?![A-Za-z])", quote):
        problems.append("the quote does not say Z")
    bound = _bounds.get(result["property"])
    if bound is None:
        problems.append(f"{result['property']} is not a property these checks know")
    elif bound.unit != unit:
        problems.append(f"{result['property']} should be in {bound.unit}, not {unit}")
    elif value < bound.min or value > bound.max:
        problems.append(f"{_js(value)} {unit} is outside {_js(bound.min)} to {_js(bound.max)}")
    if pm is not None and (pm < 0 or pm > abs(value)):
        problems.append(f"± {_js(pm)} is larger than the value")
    return problems


def _setting_problems(record: DatasheetRecord) -> list[Problem]:
    """Check 3 for the settings, which come from tables without a quote."""
    problems: list[Problem] = []

    def within(field: str, value: float | None) -> None:
        bound = _settings.get(field)
        if value is None or bound is None:
            return
        if value < bound[0] or value > bound[1]:
            problems.append(Problem(field, None, f"{_js(value)} is outside {_js(bound[0])} to {_js(bound[1])}"))

    def range_(field: str, value: Range | None) -> None:
        if value is None:
            return
        within(field, value["min"])
        within(field, value["max"])
        low, high = value["min"], value["max"]
        if low is not None and high is not None and low > high:
            reason = f"its lowest, {_js(low)}, is above its highest, {_js(high)}"
            problems.append(Problem(field, None, reason))

    within("density", record["density"])
    range_("nozzle", record["nozzle"])
    range_("bed", record["bed"])
    range_("chamber", record["chamber"])
    range_("fan", record["fan"])
    range_("print_speed", record["print_speed"])
    within("min_nozzle", record["min_nozzle"])
    drying = record["drying"]
    within("drying_temperature", None if drying is None else drying["temperature"])
    within("drying_hours", None if drying is None else drying["hours"])
    return problems


def _disagreement(result: Measurement, ofdb: OfdbFilament | None) -> str | None:
    """Check 4: the database's result for the same property and direction, when it differs."""
    for theirs in (ofdb or {}).get("mechanical") or []:
        direction = None if theirs["direction"] == "unknown" else theirs["direction"]
        if (
            theirs["property"] == result["property"]
            and direction == result["direction"]
            and _unit_key(theirs["unit"]) == _unit_key(result["unit"])
        ):
            if _same(theirs["value"], result["value"]):
                return None
            return f"the Open Filament Database gives {_js(theirs['value'])} {theirs['unit']}"
    return None


def check(record: DatasheetRecord, text: str | None, ofdb: OfdbFilament | None = None) -> list[Problem]:
    """Every problem with ``record``.

    ``text`` is its sheet's text as extracted, or ``None`` when the sheet could not be fetched
    again, which skips check 1. ``ofdb`` is the database's filament, if it has it.
    """
    sheet = None if text is None else _squeeze(normalize(text))

    def in_sheet(quote: str) -> bool:
        return sheet is None or all(_squeeze(part) in sheet for part in re.split(r"; | \| ", quote))

    problems = _setting_problems(record)
    if record["sheet"]["sha256"] == _empty_file:
        problems.append(Problem("sheet", None, "its sha256 is an empty file's, so the sheet read is not pinned"))
    for result in record["measurements"]:
        reasons = _result_problems(result)
        if not in_sheet(result["source_quote"]):
            reasons.append("the quote is not in the sheet")
        other = _disagreement(result, ofdb)
        if other:
            reasons.append(other)
        problems.extend(Problem(result["property"], result["source_quote"], reason) for reason in reasons)
    specimen = record["specimen"]
    if specimen is not None and not in_sheet(specimen["source_quote"]):
        problems.append(Problem("specimen", specimen["source_quote"], "the quote is not in the sheet"))
    return problems


def hold_back(record: DatasheetRecord, problems: list[Problem]) -> DatasheetRecord:
    """``record`` with every value that failed held back.

    A result moves to ``unparsed`` with its reason, a setting becomes ``None``, and results that
    needed the specimen's quote go to ``excluded``.
    """
    if not problems:
        return record
    held = copy.deepcopy(record)
    failed: dict[tuple[str, str], list[str]] = {}
    for problem in problems:
        if problem.quote is None or problem.field == "specimen":
            continue
        failed.setdefault((problem.field, problem.quote), []).append(problem.reason)
    kept: list[Measurement] = []
    for result in held["measurements"]:
        reasons = failed.get((result["property"], result["source_quote"]))
        if reasons is None:
            kept.append(result)
        else:
            held["unparsed"].append(f"(held back: {'; '.join(reasons)}) {result['source_quote']}")
    held["measurements"] = kept
    fields: dict[str, Any] = held  # type: ignore[assignment]
    for problem in problems:
        if problem.quote is not None:
            continue
        if problem.field in ("drying_temperature", "drying_hours"):
            held["drying"] = None
        elif problem.field in fields and problem.field not in ("filament", "brand", "name", "sheet"):
            fields[problem.field] = None
    if any(problem.field == "specimen" for problem in problems):
        specimen = held["specimen"]
        quote = None if specimen is None else specimen["source_quote"]
        held["unparsed"].append(f"(held back: the quote is not in the sheet) {quote}")
        held["specimen"] = None
        keep_printed(held)
    return held
