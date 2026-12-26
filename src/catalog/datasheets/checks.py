"""The checks every published value passes, in place of a person reading each record against its sheet.

They are independent of the reader that took the value: a reader's mistake, or a value Claude made
up, fails them.

1. A result's quote is in the sheet's text, word for word. A quote rebuilt from a table's layout
   lists its cells apart by " | ", and each cell must be there.
2. The quote states the result: its value, its ± and its unit are the row's result, taken apart
   from its label, standards and test conditions by catalog.datasheets.rows, and its direction is in
   the row. A number that is only a test condition, such as the 2.16 kg load of a melt flow rate, is not it.
   A result the sheet gives in a unit the records do not use, such as kg/cm2, is checked as converted
   to theirs (catalog.datasheets.rows), as the reader converted it.
3. Every value is within what that property can be for a filament, give or take
   :data:`TEMPERATURE_SLACK` for a temperature. A tensile or flexural modulus below
   :data:`RIGID_MODULUS` MPa is an elastomer's (:data:`ELASTOMERS`): a rigid plastic's that low is a
   misprint, such as 3.8 MPa for PLA's 3.8 GPa. A modulus above its material's
   :data:`UNFILLED_MODULUS` is a filled grade's, such as a carbon fibre one: for a filament that
   neither its name, its sheet's title nor its sheet's text says is filled (:data:`FILLED`), it is a
   misprint, such as 25000 MPa for an ABS.
4. A result agrees with the Open Filament Database's, where both have the same one: as one of them
   rounds to the other, or within :data:`TEMPERATURE_SLACK` for a temperature.
5. A result that depends on how its test piece was made (catalog.datasheets.vocabulary.needs_printed_specimen)
   is labelled as the sheet says they were (catalog.datasheets.specimens): printed, with the sheet's
   word or the direction it was printed in, on a sheet that does not say its pieces were injection
   moulded and whose reader does not doubt how it says they were printed; moulded or annealed, on a
   sheet that says so; or not said.
6. What the filament is made of is in a Composition row of the sheet that names that material
   (catalog.datasheets.composition): on one line of its text, or in a row its layout rebuilds.
   Prusament's "Chemical Name" row is its Composition row.
7. A print setting is the maker's for the filament, not one printer's: a sheet that says its settings
   are "(Based on Ultimaker s5 .15mm Profile)" gives one slow profile's, as Protopasta's Rev. 1 sheets
   do, such as 206 °C where its table of today's settings says 220 to 240 °C.
8. An impact strength is not one its quote says was measured below freezing
   (catalog.datasheets.vocabulary.is_below_freezing), which would be read as the one at room
   temperature.

A value that fails is held back, never published. Without the sheet's text, check 1 cannot run: the
quotes are then unchecked, which :func:`verdict` reports apart from a pass.
"""

import contextlib
import copy
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NotRequired, ReadOnly, TypedDict

from catalog.datasheets.composition import LABELS, composition
from catalog.datasheets.layout import Item, table_rows
from catalog.datasheets.record import DatasheetRecord, HeldBack, Kind, Measurement, Range, held, were_annealed
from catalog.datasheets.rows import Result, results_in
from catalog.datasheets.specimens import keep_printed, printed, says_injected, says_moulded
from catalog.datasheets.text import normalize
from catalog.datasheets.vocabulary import BELOW_FREEZING, is_below_freezing, needs_printed_specimen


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


class OfdbSpecimen(TypedDict):
    #: Such as "annealed and dried at 80 °C for 12 h".
    conditioning: NotRequired[ReadOnly[str | None]]


class OfdbResult(TypedDict):
    property: str
    direction: str | None
    value: float
    unit: str
    specimen: NotRequired[ReadOnly[OfdbSpecimen | None]]


class OfdbFilament(TypedDict):
    """The parts of an Open Filament Database filament these checks read."""

    mechanical: NotRequired[list[OfdbResult] | None]
    material: NotRequired[str | None]
    #: Read only, so that a snapshot's filament, whose name is always there, is one.
    name: NotRequired[ReadOnly[str | None]]


@dataclass(frozen=True)
class _Bound:
    unit: str
    min: float
    max: float


#: What a property can be, in the unit the records use; an Izod result may also be in :data:`_per_metre`'s.
_bounds: dict[str, _Bound] = {
    "tensile_strength": _Bound("MPa", 1, 250),
    "tensile_modulus": _Bound("MPa", 1, 25000),
    "tensile_strength_yield": _Bound("MPa", 1, 250),
    "elongation_at_yield": _Bound("%", 0.1, 1500),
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

#: What an Izod result can be per metre of notch, as ASTM D256 gives it: kJ/m2 cannot be told from it
#: without the width of the piece, so it is kept as it is. PLA's is about 16 and a tough PC's 900; the 6
#: and 8 J/m a few sheets give are below any plastic's, and more likely kJ/m2 with the wrong unit.
_per_metre = _Bound("J/m", 10, 1500)

#: The lowest modulus, in MPa, a rigid plastic's can be: PP's, the floppiest, is about 1 GPa, and
#: an elastomer's is below it, as TPU 85A's 5 MPa or PEBA 85A's 90.
RIGID_MODULUS = 100

#: The Open Filament Database's materials that are elastomers, whose modulus may be below
#: :data:`RIGID_MODULUS`.
ELASTOMERS = frozenset({"TPU", "TPE", "TPC", "TPA", "TPV", "TPS", "TPO", "PEBA", "EVA"})

#: The most, in MPa, a modulus can be for a filament of a material, by the Open Filament Database's
#: name for it, with nothing in it: half again a typical sheet's highest, as PLA's 4 GPa, PETG's
#: 2.2 or a nylon's 3.5 dry. Fibre, mineral or ceramic in it can raise its modulus to 25 GPa. A
#: material not here has no ceiling but :data:`_bounds`.
UNFILLED_MODULUS: dict[str, int] = (
    dict.fromkeys(["PLA", "PHA", "PA6", "PA11", "PA12", "PPA", "POM", "PBT", "PEI", "PEEK", "PEKK", "PPS", "TPI"], 6000)
    | dict.fromkeys(["ABS", "ASA", "HIPS", "PC", "PETG", "PET", "PCTG", "CPE", "PVB", "BVOH", "PVA", "PMMA"], 4500)
    | dict.fromkeys(["PSU", "PES", "PPSU", "PPE", "PVDF", "PVC"], 4500)
    | {"PP": 3000, "PCL": 1000}
    | dict.fromkeys(ELASTOMERS, 1500)
)

#: What says a filament has something in it that stiffens it: "PA6-CF", "LCF", "GF30", carbon or
#: glass fibre, carbon nanotubes or an ESD grade's carbon, a mineral or ceramic filler. "Glass" alone
#: is not, which a sheet's glass transition and glass bed are.
FILLED = re.compile(
    r"\b(?:L?CF|GF|CNT|ESD)\d*\b|Stat\b|fib(?:re|er)|aramid|kevlar|reinforc|\bfill(?:ed|er)\b|mineral|ceramic"
    r"|\btalc\b|carbon (?:black|nano)",
    re.IGNORECASE,
)

#: What a setting can be: wide enough for PCL's 75 °C nozzle, PEEK's 520 °C one and PEI's 160 °C bed.
_settings: dict[str, tuple[float, float]] = {
    "density": (0.7, 5),
    "nozzle": (60, 550),
    "bed": (0, 180),
    "chamber": (0, 150),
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

#: How far past a bound, or apart from the Open Filament Database's, a temperature may be: a sheet
#: rounds its temperatures, and a degree or two either way is no error.
TEMPERATURE_SLACK = 2.0

#: Why check 5 holds back a result whose sheet's statement of how its pieces were printed its reader doubts.
DOUBTED = "it depends on its test piece, and its reader doubts how the sheet says they were printed"

#: A sheet's word that its print settings are one printer's profile, as Protopasta's "(Based on
#: Ultimaker s5 .15mm Profile)".
_one_profile = re.compile(r"\(Based on [^()\n]{1,60} Profile\)")
#: Why check 7 holds back a setting.
ONE_PROFILE = "the sheet gives it for one printer's profile, not as the maker's setting for the filament"

#: The sha256 of no bytes at all.
_empty_file = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _squeeze(text: str) -> str:
    """Whitespace closed up, so a row the PDF wrapped still matches."""
    return re.sub(r"\s+", " ", text).strip()


def _unit_key(text: str) -> str:
    """A unit as plain letters, so "kJ/m²" and "kJ/m2" are one unit."""
    return re.sub(r"\s+", "", text.replace("㎡", "m2").replace("²", "2").replace("³", "3")).lower()


def _outside(value: float, low: float, high: float, unit: str | None) -> bool:
    """Whether ``value`` is outside ``low`` to ``high``, give or take :data:`TEMPERATURE_SLACK` for a temperature."""
    slack = TEMPERATURE_SLACK if unit == "°C" else 0
    return value < low - slack or value > high + slack


def _decimals(number: float) -> int:
    """How many decimals ``number`` is written with: 2 for 33.25, 0 for 33."""
    written = repr(float(number))
    return 0 if "e" in written or written.endswith(".0") else len(written.split(".")[1])


def _agrees(theirs: float, ours: float, unit: str) -> bool:
    """Whether two results are the same as one or the other rounds them: 33 and 33.4, or two
    temperatures within :data:`TEMPERATURE_SLACK`."""
    if unit == "°C" and abs(theirs - ours) <= TEMPERATURE_SLACK:
        return True
    places = min(_decimals(theirs), _decimals(ours))
    return _same(round(theirs, places), round(ours, places))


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
    """Check 2 for a result's value, ± and unit: one result its quote states must be all three; or
    for a range or a bound, its ends and unit."""
    quote, value, pm, unit = result["source_quote"], result["value"], result["plus_minus"], result["unit"]
    # A row rebuilt from a table's layout lists its cells apart by " | "; the row reads them as one.
    stated = results_in(quote.replace(" | ", " "))
    if not stated:
        return ["the quote cannot be taken apart into one result, its unit and its test conditions"]
    if value is None:
        return _extent_problems(stated, result)
    # The ± and the unit must be the very result's whose value it is.
    candidates = [found for found in stated if found.value is not None and _same(found.value, value)] or stated
    found_problems = (
        _value_problem(stated, quote, value),
        _pm_problem(candidates, pm),
        _unit_problem(candidates, unit),
    )
    return [problem for problem in found_problems if problem is not None]


def _extent_problems(stated: list[Result], result: Measurement) -> list[str]:
    """Check 2 for a range or a bound: the quote states one with the same ends, in the same unit."""
    low, high = result.get("low"), result.get("high")
    if low is None and high is None:
        return ["it has neither a value nor a range"]
    ends = [
        found for found in stated if found.value is None and _same_end(found.low, low) and _same_end(found.high, high)
    ]
    if not ends:
        return [f"the quote does not give {_js_range(low, high)}"]
    return [] if _unit_problem(ends, result["unit"]) is None else [f"the quote does not give the unit {result['unit']}"]


def _end_problems(result: Measurement) -> list[str]:
    """Check 3 for a result's value, or for each end of its range or bound, the lowest not above the
    highest."""
    value, low, high = result["value"], result.get("low"), result.get("high")
    ends = [each for each in ([value] if value is not None else [low, high]) if each is not None]
    problems = [problem for each in ends for problem in _bound_problems(result["property"], each, result["unit"])]
    if value is None and low is not None and high is not None and low > high:
        problems.append(f"its lowest, {_js(low)}, is above its highest, {_js(high)}")
    return problems


def _same_end(found: float | None, ours: float | None) -> bool:
    if found is None or ours is None:
        return found is None and ours is None
    return _same(found, ours)


def _js_range(low: float | None, high: float | None) -> str:
    """A range or bound as a message writes it: "55 to 60", "< 0.3", "> 124.8"."""
    if low is None:
        return f"< {_js(high or 0)}"
    return f"> {_js(low)}" if high is None else f"{_js(low)} to {_js(high)}"


def _value_problem(stated: list[Result], quote: str, value: float) -> str | None:
    """Why no result the quote states has ``value``, if none does."""
    if any(found.value is not None and _same(found.value, value) for found in stated):
        return None
    if any(_same(number, value) for number in numbers_in(quote)):
        return f"{_js(value)} is in the quote, but not as its result"
    return f"the quote does not hold {_js(value)}"


def _pm_problem(candidates: list[Result], pm: float | None) -> str | None:
    """Why none of ``candidates`` has the ± ``pm``, if none does."""
    if pm is None or any(found.plus_minus is not None and _same(found.plus_minus, pm) for found in candidates):
        return None
    return f"the quote does not hold ± {_js(pm)}"


def _unit_problem(candidates: list[Result], unit: str) -> str | None:
    """Why none of ``candidates`` is in ``unit``, if none is."""
    if any(_unit_key(found.unit) == _unit_key(unit) for found in candidates):
        return None
    return f"the quote does not give the unit {unit}"


def _result_problems(result: Measurement) -> list[str]:
    """Checks 2 and 3 for one result: of a range or a bound, each end, the lowest not above the highest."""
    value, pm = result["value"], result["plus_minus"]
    problems = _stated(result) + _direction_problems(result["direction"], result["source_quote"])
    problems += _end_problems(result)
    if pm is not None and (value is None or pm < 0 or pm > abs(value)):
        problems.append(f"± {_js(pm)} is larger than the value")
    return list(dict.fromkeys(problems))


def _direction_problems(direction: str | None, quote: str) -> list[str]:
    """Check 2 for a result's direction: the quote says it."""
    # A table whose column says "Horizontal" holds pieces printed flat: X-Y. 3DXTech's newer sheets
    # name their pieces "Flat" or "Edge", loaded along their layers, X-Y, or "Vertical", upright, Z;
    # Prusament's "Vertical xz" pieces stand on edge and are not Z.
    # 3D-Fuel's "ZX Axis" and ROSA3D's "ZX axis", in Polish "oś ZX", name the orientation as ISO/ASTM 52921 does: its
    # length is along Z, upright.
    # kexcelled writes "X,Y-axis".
    if direction == "XY" and not re.search(r"X\s*[-/,]?\s*Y|\bx-y\b|\b(?:Horizontal|Flat|Edge)\b", quote):
        return ["the quote does not say X-Y"]
    if direction == "Z" and not re.search(
        r"(?<![A-Za-z])Z(?![A-Za-z])|\bVertical\b(?!\s*xz)|\bZX (?:[Aa]xis|AXIS)\b|\boś ZX\b", quote
    ):
        return ["the quote does not say Z"]
    return []


def _bound_problems(property_: str, value: float, unit: str) -> list[str]:
    """Check 3 for a result: its property is known, in its unit, and the value is within what it can be."""
    bound = _bounds.get(property_)
    if bound is None:
        return [f"{property_} is not a property these checks know"]
    if unit == _per_metre.unit and property_.startswith("izod_"):
        bound = _per_metre
    if bound.unit != unit:
        return [f"{property_} should be in {bound.unit}, not {unit}"]
    if _outside(value, bound.min, bound.max, unit):
        return [f"{_js(value)} {unit} is outside {_js(bound.min)} to {_js(bound.max)}"]
    return []


def _rigid_problem(result: Measurement, ofdb: OfdbFilament | None) -> str | None:
    """Check 3 for a modulus: below :data:`RIGID_MODULUS` only for an elastomer, when the database
    says what the filament is."""
    material = (ofdb or {}).get("material")
    if not result["property"].endswith("_modulus") or material is None or material in ELASTOMERS:
        return None
    ends = [each for each in (result["value"], result.get("low"), result.get("high")) if each is not None]
    lowest = min(ends, default=None)
    if lowest is None or lowest >= RIGID_MODULUS:
        return None
    return f"{_js(lowest)} {result['unit']} is below any rigid plastic's modulus, and {material} is not an elastomer"


def _unfilled_problem(result: Measurement, ofdb: OfdbFilament | None, filled: bool) -> str | None:
    """Check 3 for a modulus: at most its material's :data:`UNFILLED_MODULUS`, when nothing says the
    filament is filled and the database says what it is."""
    material = (ofdb or {}).get("material")
    ceiling = UNFILLED_MODULUS.get(material or "")
    if filled or ceiling is None or not result["property"].endswith("_modulus"):
        return None
    highest = max(each for each in (result["value"], result.get("low"), result.get("high"), 0) if each is not None)
    if highest <= ceiling:
        return None
    return f"{_js(highest)} {result['unit']} is above any unfilled {material}'s modulus, and nothing says it is filled"


def _filled(record: DatasheetRecord, text: str | None, ofdb: OfdbFilament | None) -> bool:
    """Whether the filament's name, its sheet's title or its sheet's text says it is filled
    (:data:`FILLED`)."""
    said = ((ofdb or {}).get("name"), record["sheet"]["title"], text)
    return any(FILLED.search(each) for each in said if each)


def _setting_problems(record: DatasheetRecord) -> list[Problem]:
    """Check 3 for the settings, which come from tables without a quote."""
    problems: list[Problem] = []

    def within(field: str, value: float | None) -> None:
        bound = _settings.get(field)
        if value is None or bound is None:
            return
        if _outside(value, bound[0], bound[1], _setting_units.get(field)):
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


def _profile_problems(record: DatasheetRecord, text: str | None) -> list[Problem]:
    """Check 7: each setting of a sheet that gives them for one printer's profile. Without the text, unchecked."""
    if text is None or not _one_profile.search(text):
        return []
    ranges = (("nozzle", record["nozzle"]), ("bed", record["bed"]), ("print_speed", record["print_speed"]))
    return [
        Problem(field, None, ONE_PROFILE, "excluded_by_rule", value)
        for field, given in ranges
        if given is not None
        for value in dict.fromkeys((given["min"], given["max"]))
        if value is not None
    ]


def _disagreement(result: Measurement, ofdb: OfdbFilament | None) -> str | None:
    """Check 4: the database's result for the same property and direction, when it differs."""
    value = result["value"]
    if value is None or not _comparable(result):
        return None
    theirs = next((each for each in (ofdb or {}).get("mechanical") or [] if _same_result(each, result)), None)
    if theirs is None or _agrees(theirs["value"], value, result["unit"]):
        return None
    return f"the Open Filament Database gives {_js(theirs['value'])} {theirs['unit']}"


def _comparable(result: Measurement) -> bool:
    """Whether a result is one the database's can be compared with: exact, not approximate, and,
    for one that depends on its test piece, from printed pieces, annealed or not, as the database's are."""
    if result.get("approximate"):
        return False
    return not needs_printed_specimen(result["property"]) or result.get("made", "printed") in ("printed", "annealed")


def _same_result(theirs: OfdbResult, result: Measurement) -> bool:
    """Whether the database's result is for the property, direction and unit of ``result``, and from
    annealed pieces when it is."""
    if result.get("made") == "annealed" and not were_annealed((theirs.get("specimen") or {}).get("conditioning")):
        return False
    direction = None if theirs["direction"] == "unknown" else theirs["direction"]
    return (
        theirs["property"] == result["property"]
        and direction == result["direction"]
        and _unit_key(theirs["unit"]) == _unit_key(result["unit"])
    )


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
    record: DatasheetRecord,
    text: str | None,
    ofdb: OfdbFilament | None = None,
    doubts: Doubts | None = None,
    items: list[Item] | None = None,
) -> Verdict:
    """Every problem with ``record``, and every quote left unchecked because ``text`` is ``None``.

    A record without quotes, only settings, is unchecked as a whole: its sheet is listed instead.
    """
    unchecked: list[str] = []
    if text is None:
        unchecked = [result["source_quote"] for result in record["measurements"]]
        if record["specimen"] is not None:
            unchecked.append(record["specimen"]["source_quote"])
        if record.get("made_of") is not None:
            unchecked.append(f"made of {record.get('made_of')}")
        if not unchecked:
            unchecked.append(f"the sheet {record['sheet']['url']}")
    return Verdict(check(record, text, ofdb, doubts, items), unchecked)


#: Why a result labelled moulded or annealed fails check 5, by its label: what the sheet does not say.
_UNSAID = {
    "moulded": "it is labelled moulded, and the sheet does not say its pieces were injection moulded",
    "annealed": "it is labelled annealed, and the sheet does not say its pieces were annealed",
}


def _specimen_problems(
    result: Measurement, specimen_printed: bool, doubted: bool, moulded: bool, text: str | None = None
) -> list[Problem]:
    """Check 5 for one result that depends on its test piece: why its label of how its pieces were
    made is not the sheet's. Printed needs the sheet's word or a direction its reader does not doubt;
    moulded and annealed, the sheet's ``text`` saying so, when there is a text to check; not said,
    nothing. A result read before labels were is printed."""
    if not needs_printed_specimen(result["property"]):
        return []
    made = result.get("made", "printed")
    if made is None:
        return []
    if made != "printed":
        return _unsaid_problems(result, made, text)
    return _printed_problems(result, specimen_printed, doubted, moulded)


def _printed_problems(result: Measurement, specimen_printed: bool, doubted: bool, moulded: bool) -> list[Problem]:
    """Check 5 for a result labelled printed: the sheet's word, or a direction its reader does not doubt."""
    if printed(result, specimen_printed, doubted):
        return []
    property_, quote = result["property"], result["source_quote"]
    if result["direction"] is not None and moulded:
        return [
            Problem(property_, quote, "it is labelled printed, and the sheet says its pieces were injection moulded")
        ]
    if result["direction"] is not None:
        return [Problem(property_, quote, DOUBTED, "doubted")]
    return [Problem(property_, quote, "it is labelled printed, and neither the sheet nor its row says so")]


def _unsaid_problems(result: Measurement, made: str, text: str | None) -> list[Problem]:
    """Check 5 for a result labelled moulded or annealed: the sheet's ``text`` says its pieces were
    made so, when there is a text to check."""
    if text is None:
        return []
    said = says_injected(text) if made == "moulded" else bool(re.search(r"anneal", text, re.IGNORECASE))
    return [] if said else [Problem(result["property"], result["source_quote"], _UNSAID[made])]


def _cold_problems(result: Measurement) -> list[Problem]:
    """Check 8 for one result: its quote does not say it is an impact strength below freezing."""
    property_, quote = result["property"], result["source_quote"]
    if not is_below_freezing(property_, quote):
        return []
    return [Problem(property_, quote, BELOW_FREEZING, "excluded_by_rule")]


def _specimen_state(record: DatasheetRecord, text: str | None, doubts: Doubts | None) -> tuple[bool, bool, bool]:
    """What check 5 needs of the sheet: whether the record's specimen says its pieces were printed,
    whether the sheet's word on that is doubted, and whether the sheet says they were moulded."""
    specimen = record["specimen"]
    moulded = text is not None and says_moulded(text)
    reader_doubts = text is not None and doubts is not None and doubts(text)
    # A statement its reader doubts is no evidence of printed pieces, quoted as the specimen or not.
    specimen_printed = specimen is not None and specimen["process"] == "printed" and not reader_doubts
    return specimen_printed, moulded or reader_doubts, moulded


def check(
    record: DatasheetRecord,
    text: str | None,
    ofdb: OfdbFilament | None = None,
    doubts: Doubts | None = None,
    items: list[Item] | None = None,
) -> list[Problem]:
    """Every problem with ``record``.

    ``text`` is its sheet's text as extracted, or ``None`` when the sheet could not be fetched
    again, which skips check 1: :func:`verdict` then reports those quotes as unchecked. ``ofdb`` is
    the database's filament, if it has it. ``doubts`` is its reader's doubt of how the sheet says
    its pieces were printed, so a result the reader held back for it fails here too, however the
    record was made. ``items`` are the sheet's pieces of text with where they sit, from which check 6
    rebuilds a table's rows.
    """
    sheet = None if text is None else _squeeze(normalize(text))

    def in_sheet(quote: str) -> bool:
        return sheet is None or all(_squeeze(part) in sheet for part in re.split(r"; | \| ", quote))

    problems = _setting_problems(record) + _profile_problems(record, text)
    specimen = record["specimen"]
    specimen_printed, doubted, moulded = _specimen_state(record, text, doubts)
    filled = _filled(record, text, ofdb)
    if record["sheet"]["sha256"] == _empty_file:
        problems.append(Problem("sheet", None, "its sha256 is an empty file's, so the sheet read is not pinned"))
    for result in record["measurements"]:
        reasons = _result_problems(result)
        if not in_sheet(result["source_quote"]):
            reasons.append("the quote is not in the sheet")
        moduli = (_rigid_problem(result, ofdb), _unfilled_problem(result, ofdb, filled))
        reasons.extend(each for each in (_disagreement(result, ofdb), *moduli) if each)
        found = [Problem(result["property"], result["source_quote"], reason) for reason in reasons]
        found.extend(_specimen_problems(result, specimen_printed, doubted, moulded, text))
        found.extend(_cold_problems(result))
        problems.extend(found)
    if specimen is not None and not in_sheet(specimen["source_quote"]):
        problems.append(Problem("specimen", specimen["source_quote"], "the quote is not in the sheet"))
    problems.extend(_made_of_problems(record.get("made_of"), text, items))
    return problems


#: The header of a table of subjects and their data, such as Bambu Lab's "Other Physical and
#: Chemical Properties", whose rows the page's layout rebuilds.
_SUBJECTS = [re.compile(r"^Subjects$"), re.compile(r"^Data$")]


def compositions(text: str, items: list[Item] | None = None) -> list[str]:
    """What each Composition row of a sheet says: "Composition" and its value on one line of the
    text, and, from ``items``, each row of a subjects table whose label is "Composition", so a sheet
    that sets the value in a column apart from its label, as Bambu Lab's newer template does, is
    read by its row and never by the next line of its text ("Skin Hazards"). Prusament's "Chemical
    Name" is one too, read from the next line when its list wraps a long value there."""
    found = re.findall(r"^[^\S\n]*Composition[^\S\n]+(\S.*)$", normalize(text), re.MULTILINE)
    # Prusament's "Chemical Name", whose long value its list wraps onto the next line, unless the
    # next line is a row of its own.
    found += re.findall(
        rf"^[^\S\n]*Chemical Name(?:[^\S\n]+|[^\S\n]*\n[^\S\n]*(?!{LABELS}))(\S.*)$", normalize(text), re.MULTILINE
    )
    for row in table_rows(items or [], _SUBJECTS):
        if len(row) > 1 and row[0].strip() == "Composition":
            found.append(" ".join(row[1:]))
    # A table of two subject columns is found from each of its headers: each row once.
    return list(dict.fromkeys(found))


def _made_of_problems(made_of: str | None, text: str | None, items: list[Item] | None) -> list[Problem]:
    """Check 6: one of the sheet's Composition rows (:func:`compositions`) names ``made_of``. Without
    the text, unchecked."""
    if made_of is None or text is None:
        return []
    if any(composition(row) == made_of for row in compositions(text, items)):
        return []
    return [Problem("made_of", None, f"no Composition row in the sheet says it is made of {made_of}")]


def _dropped_with(record: DatasheetRecord, problems: list[Problem]) -> list[HeldBack]:
    """The parts of each setting the checks drop whole that did not fail themselves: the other end of
    a range, or the hours of a drying whose temperature failed. Each is held back too."""
    failed: dict[str, list[Problem]] = {}
    for problem in problems:
        if problem.quote is None and problem.field in _setting_units:
            failed.setdefault(problem.field, []).append(problem)
    return [
        _dropped(cause, field, value, failed[cause])
        for cause, field, value in _dropped_parts(record, failed)
        if value is not None and not _failed_itself(failed.get(field, []), field, value)
    ]


def _dropped_parts(record: DatasheetRecord, failed: dict[str, list[Problem]]) -> list[tuple[str, str, float | None]]:
    """Each part of a setting that failed whole, as the failed field that drops it, its own field, and its value."""
    parts: list[tuple[str, str, float | None]] = []
    for field in ("nozzle", "bed", "chamber", "fan", "print_speed"):
        if field in failed:
            ends: Range | None = record[field]
            parts += [(field, field, None if ends is None else ends[end]) for end in ("min", "max")]
    drying = record["drying"]
    if drying is not None and ("drying_temperature" in failed or "drying_hours" in failed):
        cause = "drying_temperature" if "drying_temperature" in failed else "drying_hours"
        parts += [(cause, "drying_temperature", drying["temperature"]), (cause, "drying_hours", drying["hours"])]
    return parts


def _failed_itself(problems: list[Problem], field: str, value: float) -> bool:
    """Whether ``value`` of ``field`` is one a check failed on its own."""
    return any(problem.value == value and problem.field == field for problem in problems)


def _dropped(cause: str, field: str, value: float, causes: list[Problem]) -> HeldBack:
    """A part of a setting held back with the rest of its ``cause``, for the reasons ``causes`` gave."""
    why = "; ".join(problem.reason for problem in causes)
    return {
        "property": field,
        "direction": None,
        "value": value,
        "plus_minus": None,
        "unit": _setting_units[field],
        "source_quote": None,
        "reason": f"dropped with the rest of its {cause.replace('_', ' ')} setting: {why}",
        "kind": "failed_check",
    }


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
