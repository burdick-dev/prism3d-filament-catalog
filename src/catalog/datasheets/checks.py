"""The checks every published value passes, in place of a person reading each record against its sheet.

They are independent of the reader that took the value: a reader's mistake, or a value Claude made
up, fails them.

1. A result's quote is in the sheet's text, word for word. A quote rebuilt from a table's layout
   lists its cells apart by " | ", and each cell must be there.
2. The quote states the result: its value, its ± and its unit are the row's result, taken apart
   from its label, standards and test conditions by catalog.datasheets.rows, and its direction is in
   the row. A number that is only a test condition, such as the 2.16 kg load of a melt flow rate, is not it.
3. Every value is within what that property can be for a filament.
4. A result agrees with the Open Filament Database's, where both have the same one.
5. A result that depends on how its test piece was made has the sheet's word that the pieces were
   printed (catalog.datasheets.vocabulary.needs_printed_specimen), or names the direction it was
   printed in, on a sheet that does not say its pieces were injection moulded and whose reader does
   not doubt how it says they were printed (catalog.datasheets.specimens).

A value that fails is held back, never published. Without the sheet's text, check 1 cannot run: the
quotes are then unchecked, which :func:`verdict` reports apart from a pass.
"""

import contextlib
import copy
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict

from catalog.datasheets.record import DatasheetRecord, HeldBack, Kind, Measurement, Range, held
from catalog.datasheets.rows import results_in
from catalog.datasheets.specimens import MOULDED, keep_printed, printed, says_moulded
from catalog.datasheets.text import normalize
from catalog.datasheets.vocabulary import needs_printed_specimen


@dataclass(frozen=True)
class Problem:
    """One value that failed, and why. ``field`` is a setting's name, or a result's property."""

    field: str
    quote: str | None
    reason: str
    #: What holding it back is published as: check 5 holds back by a rule, or by its reader's doubt.
    kind: Kind = "failed_check"
    #: A setting's value that failed, when one did.
    value: float | None = None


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

#: Each setting's unit, for its errata.
_setting_units: dict[str, str] = {
    "density": "g/cm³",
    "nozzle": "°C",
    "bed": "°C",
    "chamber": "°C",
    "drying_temperature": "°C",
    "drying_hours": "h",
    "fan": "%",
    "print_speed": "mm/s",
    "min_nozzle": "mm",
}

#: Why check 5 holds back a result whose sheet's statement of how its pieces were printed its reader doubts.
DOUBTED = "it depends on its test piece, and its reader doubts how the sheet says they were printed"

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


def _stated(result: Measurement) -> list[str]:
    """Check 2 for a result's value, ± and unit: one result its quote states must be all three."""
    quote, value, pm, unit = result["source_quote"], result["value"], result["plus_minus"], result["unit"]
    # A row rebuilt from a table's layout lists its cells apart by " | "; the row reads them as one.
    stated = results_in(quote.replace(" | ", " "))
    if not stated:
        return ["the quote cannot be taken apart into one result, its unit and its test conditions"]
    problems: list[str] = []
    # The ± and the unit must be the very result's whose value it is.
    same_value = [found for found in stated if _same(found.value, value)]
    if not same_value:
        if any(_same(number, value) for number in numbers_in(quote)):
            problems.append(f"{_js(value)} is in the quote, but not as its result")
        else:
            problems.append(f"the quote does not hold {_js(value)}")
    candidates = same_value or stated
    if pm is not None and not any(found.plus_minus is not None and _same(found.plus_minus, pm) for found in candidates):
        problems.append(f"the quote does not hold ± {_js(pm)}")
    if not any(_unit_key(found.unit) == _unit_key(unit) for found in candidates):
        problems.append(f"the quote does not give the unit {unit}")
    return problems


def _result_problems(result: Measurement) -> list[str]:
    """Checks 2 and 3 for one result."""
    quote = result["source_quote"]
    value, pm, unit = result["value"], result["plus_minus"], result["unit"]
    problems = _stated(result)
    # A table whose column says "Horizontal" holds pieces printed flat: X-Y.
    if result["direction"] == "XY" and not re.search(r"X\s*-?\s*Y|\bHorizontal\b", quote):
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
            reason = f"{_js(value)} is outside {_js(bound[0])} to {_js(bound[1])}"
            problems.append(Problem(field, None, reason, value=value))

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


@dataclass(frozen=True)
class Verdict:
    """What the checks found: the values that failed, and the quotes no sheet was there to check.

    A record passes only when both are empty: an unchecked quote is not a pass.
    """

    problems: list[Problem]
    unchecked: list[str]


#: Whether a reader doubts, from a sheet's text alone, how the sheet says its pieces were printed
#: (catalog.datasheets.readers.DOUBTS).
Doubts = Callable[[str], bool]


def verdict(
    record: DatasheetRecord, text: str | None, ofdb: OfdbFilament | None = None, doubts: Doubts | None = None
) -> Verdict:
    """Every problem with ``record``, and every quote left unchecked because ``text`` is ``None``.

    A record without quotes, only settings, is unchecked as a whole: its sheet is listed instead.
    """
    unchecked: list[str] = []
    if text is None:
        unchecked = [result["source_quote"] for result in record["measurements"]]
        if record["specimen"] is not None:
            unchecked.append(record["specimen"]["source_quote"])
        if not unchecked:
            unchecked.append(f"the sheet {record['sheet']['url']}")
    return Verdict(check(record, text, ofdb, doubts), unchecked)


def _specimen_problems(result: Measurement, specimen_printed: bool, doubted: bool, moulded: bool) -> list[Problem]:
    """Check 5 for one result: why it is held back, when it depends on its test piece and the sheet
    does not give the sheet's word that the pieces were printed."""
    if not needs_printed_specimen(result["property"]) or printed(result, specimen_printed, doubted):
        return []
    property_, quote = result["property"], result["source_quote"]
    if result["direction"] is not None and moulded:
        return [Problem(property_, quote, MOULDED, "excluded_by_rule")]
    if result["direction"] is not None:
        return [Problem(property_, quote, DOUBTED, "doubted")]
    reason = "it depends on its test piece, and the record does not say the pieces were printed"
    return [Problem(property_, quote, reason, "excluded_by_rule")]


def check(
    record: DatasheetRecord, text: str | None, ofdb: OfdbFilament | None = None, doubts: Doubts | None = None
) -> list[Problem]:
    """Every problem with ``record``.

    ``text`` is its sheet's text as extracted, or ``None`` when the sheet could not be fetched
    again, which skips check 1: :func:`verdict` then reports those quotes as unchecked. ``ofdb`` is
    the database's filament, if it has it. ``doubts`` is its reader's doubt of how the sheet says
    its pieces were printed, so a result the reader held back for it fails here too, however the
    record was made.
    """
    sheet = None if text is None else _squeeze(normalize(text))

    def in_sheet(quote: str) -> bool:
        return sheet is None or all(_squeeze(part) in sheet for part in re.split(r"; | \| ", quote))

    problems = _setting_problems(record)
    specimen = record["specimen"]
    moulded = text is not None and says_moulded(text)
    reader_doubts = text is not None and doubts is not None and doubts(text)
    # A statement its reader doubts is no evidence of printed pieces, quoted as the specimen or not.
    specimen_printed = specimen is not None and specimen["process"] == "printed" and not reader_doubts
    doubted = moulded or reader_doubts
    if record["sheet"]["sha256"] == _empty_file:
        problems.append(Problem("sheet", None, "its sha256 is an empty file's, so the sheet read is not pinned"))
    for result in record["measurements"]:
        reasons = _result_problems(result)
        if not in_sheet(result["source_quote"]):
            reasons.append("the quote is not in the sheet")
        other = _disagreement(result, ofdb)
        if other:
            reasons.append(other)
        found = [Problem(result["property"], result["source_quote"], reason) for reason in reasons]
        found.extend(_specimen_problems(result, specimen_printed, doubted, moulded))
        problems.extend(found)
    if specimen is not None and not in_sheet(specimen["source_quote"]):
        problems.append(Problem("specimen", specimen["source_quote"], "the quote is not in the sheet"))
    return problems


def _dropped_with(record: DatasheetRecord, problems: list[Problem]) -> list[HeldBack]:
    """The parts of each setting the checks drop whole that did not fail themselves: the other end of
    a range, or the hours of a drying whose temperature failed. Each is held back too."""
    failed: dict[str, list[Problem]] = {}
    for problem in problems:
        if problem.quote is None and problem.field in _setting_units:
            failed.setdefault(problem.field, []).append(problem)
    parts: list[tuple[str, str, float | None]] = []
    for field in ("nozzle", "bed", "chamber", "fan", "print_speed"):
        if field in failed:
            ends: Range | None = record[field]
            parts += [(field, field, None if ends is None else ends[end]) for end in ("min", "max")]
    drying = record["drying"]
    if drying is not None and ("drying_temperature" in failed or "drying_hours" in failed):
        cause = "drying_temperature" if "drying_temperature" in failed else "drying_hours"
        parts += [(cause, "drying_temperature", drying["temperature"]), (cause, "drying_hours", drying["hours"])]
    found: list[HeldBack] = []
    for cause, field, value in parts:
        if value is None or any(problem.value == value and problem.field == field for problem in failed.get(field, [])):
            continue
        why = "; ".join(problem.reason for problem in failed[cause])
        found.append(
            {
                "property": field,
                "direction": None,
                "value": value,
                "plus_minus": None,
                "unit": _setting_units[field],
                "source_quote": None,
                "reason": f"dropped with the rest of its {cause.replace('_', ' ')} setting: {why}",
                "kind": "failed_check",
            }
        )
    return found


def _hold_back_results(out: DatasheetRecord, problems: list[Problem], held_back: list[HeldBack]) -> None:
    """Moves each result a check failed from ``measurements`` to ``unparsed`` and ``held_back``."""
    failed: dict[tuple[str, str], list[Problem]] = {}
    for problem in problems:
        if problem.quote is None or problem.field == "specimen":
            continue
        failed.setdefault((problem.field, problem.quote), []).append(problem)
    kept: list[Measurement] = []
    for result in out["measurements"]:
        found = failed.get((result["property"], result["source_quote"]))
        if found is None:
            kept.append(result)
            continue
        reasons = "; ".join(problem.reason for problem in found)
        out["unparsed"].append(f"(held back: {reasons}) {result['source_quote']}")
        # A value that failed a check of its own is a failure, whatever rule also held it back.
        kinds = [problem.kind for problem in found]
        held_back.append(held(result, reasons, "failed_check" if "failed_check" in kinds else kinds[0]))
    out["measurements"] = kept


def _hold_back_settings(out: DatasheetRecord, problems: list[Problem], held_back: list[HeldBack]) -> None:
    """Clears each setting a check failed, and lists it under ``held_back``."""
    fields: dict[str, Any] = out  # type: ignore[assignment]
    for problem in problems:
        if problem.quote is not None or problem.field in ("filament", "brand", "name", "sheet"):
            continue
        held_back.append(
            {
                "property": problem.field,
                "direction": None,
                "value": problem.value,
                "plus_minus": None,
                "unit": _setting_units.get(problem.field),
                "source_quote": None,
                "reason": problem.reason,
                "kind": problem.kind,
            }
        )
        if problem.field in ("drying_temperature", "drying_hours"):
            out["drying"] = None
        elif problem.field in fields:
            fields[problem.field] = None


def _hold_back_specimen(out: DatasheetRecord) -> None:
    """Drops a specimen whose quote is not in the sheet, and the results that needed it."""
    specimen = out["specimen"]
    quote = None if specimen is None else specimen["source_quote"]
    out["unparsed"].append(f"(held back: the quote is not in the sheet) {quote}")
    out["specimen"] = None
    keep_printed(
        out,
        failed="it depends on its test piece, and the sheet's statement that the pieces were printed is not in it",
    )


def hold_back(record: DatasheetRecord, problems: list[Problem]) -> DatasheetRecord:
    """``record`` with every value that failed held back, and listed under ``held_back`` with why.

    A result moves to ``unparsed`` with its reason, a setting becomes ``None``, and results that
    needed the specimen's quote go to ``excluded``.
    """
    if not problems:
        return record
    out = copy.deepcopy(record)
    held_back: list[HeldBack] = out.setdefault("held_back", [])
    _hold_back_results(out, problems, held_back)
    _hold_back_settings(out, problems, held_back)
    held_back.extend(_dropped_with(record, problems))
    if any(problem.field == "specimen" for problem in problems):
        _hold_back_specimen(out)
    return out
