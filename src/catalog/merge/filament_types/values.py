"""Each type's default and usual range for every setting and plastic property (issue #49).

A default fills a filament's gap; the usual range marks a maker's value as unusual for its type.
Each comes, in this order, from:

1. the hand-written table (values.toml) for the type, which wins where it has the property;
2. the catalog's own filaments of the type: the median of their values, and the middle 95% of
   them as the usual range;
3. the same two for the type's base material, labelled with the base's type.

A table entry without a usual range takes the catalog's, worked out as in 2 and 3. A range the
table gives for a single value, such as a density of 1.21–1.43 g/cm³, is that value's usual range,
and its default is the catalog's median, when the catalog has one. The table can
say a setting is not needed (PLA needs no heated chamber), which gives a row with no values.
Strength and other test results are never defaulted.
"""

import statistics
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

from catalog.merge.filament_types import Type, type_id
from catalog.merge.model import Filament, Range

#: ``table`` for the hand-written table, ``catalog`` for values worked out from catalog filaments.
TABLE = "table"
CATALOG = "catalog"

#: The share of a type's values on each side left out of its usual range.
_TAIL = 0.025


@dataclass(frozen=True)
class Property:
    #: As type_values names it, such as ``nozzle``.
    name: str
    #: A filament's lowest and highest for it; the same twice for a single value.
    ends: Callable[[Filament], tuple[float | None, float | None]]
    #: Decimal places a default is rounded to.
    places: int
    #: Whether it is one value, such as density, rather than a range, such as the nozzle's.
    single: bool = False


def _range(get: Callable[[Filament], Range | None]) -> Callable[[Filament], tuple[float | None, float | None]]:
    def ends(filament: Filament) -> tuple[float | None, float | None]:
        range = get(filament)
        return (None, None) if range is None else (range.min, range.max)

    return ends


def _single(get: Callable[[Filament], float | None]) -> Callable[[Filament], tuple[float | None, float | None]]:
    def ends(filament: Filament) -> tuple[float | None, float | None]:
        value = get(filament)
        return value, value

    return ends


def _result(property: str) -> Callable[[Filament], float | None]:
    def value(filament: Filament) -> float | None:
        return next((m.value for m in filament.datasheet if m.property == property), None)

    return value


#: Every property a type has a default for, in the order type_values lists them.
PROPERTIES: list[Property] = [
    Property("nozzle", _range(lambda f: f.nozzle), 0),
    Property("bed", _range(lambda f: f.bed), 0),
    Property("chamber", _range(lambda f: f.chamber), 0),
    Property("print_speed", _range(lambda f: f.print_speed), 0),
    Property("drying_temp", _single(lambda f: f.drying.temperature if f.drying else None), 0, single=True),
    Property("drying_hours", _single(lambda f: f.drying.hours if f.drying else None), 1, single=True),
    Property("density", _single(lambda f: f.density), 2, single=True),
    Property("glass_transition", _single(_result("glass_transition")), 0, single=True),
    Property("melting_temperature", _single(_result("melting_temperature")), 0, single=True),
]


@dataclass(frozen=True)
class TypeValue:
    """A type's default for one property, and its usual range."""

    type_id: str
    property: str
    #: The default: a range's ends, or the same value twice. Both ``None`` when the table says the
    #: setting is not needed.
    low: float | None
    high: float | None
    #: Values outside this range are unusual for the type; ``None`` when nothing gives one.
    usual_low: float | None
    usual_high: float | None
    #: The type the default was taken for: this type, or its base's when this type has none.
    from_type: str
    #: ``table`` or ``catalog``.
    source: str
    #: The table's source: for the value, or, for a single value the table gives as a range, for the
    #: usual range; ``None`` when the table gave neither.
    url: str | None
    #: How many catalog filaments the default was worked out from; ``None`` for the table's.
    count: int | None


@dataclass(frozen=True)
class _Worked:
    low: float | None
    high: float | None
    usual_low: float
    usual_high: float
    count: int


def _quantile(values: Sequence[float], share: float) -> float:
    """The value ``share`` of the way through ``values``, sorted, between neighbours."""
    ordered = sorted(values)
    at = share * (len(ordered) - 1)
    below = int(at)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (at - below)


def _work_out(property: Property, filaments: Iterable[Filament]) -> _Worked | None:
    """The median of each end over the filaments that state it, and the middle 95% of the lows and
    highs as the usual range; ``None`` when none states the property."""
    lows: list[float] = []
    highs: list[float] = []
    count = 0
    for filament in filaments:
        low, high = property.ends(filament)
        if low is None and high is None:
            continue
        count += 1
        if low is not None:
            lows.append(low)
        if high is not None:
            highs.append(high)
    if count == 0:
        return None
    both = lows + highs
    return _Worked(
        None if not lows else round(statistics.median(lows), property.places),
        None if not highs else round(statistics.median(highs), property.places),
        round(_quantile(lows or both, _TAIL), property.places),
        round(_quantile(highs or both, 1 - _TAIL), property.places),
        count,
    )


@cache
def table() -> dict[str, dict[str, dict[str, Any]]]:
    """values.toml: each type id, to each property's entry."""
    return tomllib.loads(resources.files("catalog.merge.filament_types").joinpath("values.toml").read_text("utf-8"))


def _from_table(type: Type, property: Property, entry: dict[str, Any], worked: _Worked | None) -> TypeValue:
    if entry.get("none"):
        low = high = None
    elif "value" in entry:
        low = high = float(entry["value"])
    else:
        low, high = _number(entry.get("low")), _number(entry.get("high"))
    usual = entry.get("usual")
    usual_low: float | None
    usual_high: float | None
    if usual is not None:
        usual_low, usual_high = float(usual[0]), float(usual[1])
    elif worked is not None and not entry.get("none"):
        usual_low, usual_high = worked.usual_low, worked.usual_high
    else:
        usual_low = usual_high = None
    return TypeValue(type.id, property.name, low, high, usual_low, usual_high, type.id, TABLE, entry["source"], None)


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


def type_values(
    types: Sequence[Type], placed: Sequence[tuple[Type, Filament]], listed: dict[str, dict[str, dict[str, Any]]]
) -> list[TypeValue]:
    """Every type's value for each property it has one for, by type, then ``PROPERTIES``."""
    members: dict[str, list[Filament]] = {}
    for type, filament in placed:
        members.setdefault(type.id, []).append(filament)
    by_id = {type.id: type for type in types}
    found: list[TypeValue] = []
    for type in types:
        base = by_id.get(type_id(type.base, None)) if type.trait is not None else None
        for property in PROPERTIES:
            value = _value(type, base, property, members, listed)
            if value is not None:
                found.append(value)
    return found


def _value(
    type: Type,
    base: Type | None,
    property: Property,
    members: dict[str, list[Filament]],
    listed: dict[str, dict[str, dict[str, Any]]],
) -> TypeValue | None:
    # Each candidate in turn: this type, then its base's.
    for candidate in [type] if base is None else [type, base]:
        worked = _work_out(property, members.get(candidate.id, []))
        entry = listed.get(candidate.id, {}).get(property.name)
        if entry is not None:
            worked_for = candidate
            if worked is None and candidate is type and base is not None:
                worked, worked_for = _work_out(property, members.get(base.id, [])), base
            if property.single and worked is not None and _a_range(entry):
                # A range the table gives for one value is its usual range; the catalog's median the default.
                usual = entry.get("usual") or [entry.get("low"), entry.get("high")]
                return TypeValue(
                    type.id, property.name, worked.low, worked.high, _number(usual[0]), _number(usual[1]),
                    worked_for.id, CATALOG, entry["source"], worked.count,
                )  # fmt: skip
            value = _from_table(candidate, property, entry, worked)
            return value if candidate is type else _as_of(type, value)
        if worked is not None:
            return TypeValue(
                type.id, property.name, worked.low, worked.high, worked.usual_low, worked.usual_high,
                candidate.id, CATALOG, None, worked.count,
            )  # fmt: skip
    return None


def _a_range(entry: dict[str, Any]) -> bool:
    """Whether a table entry gives a range rather than one value or none."""
    return not entry.get("none") and "value" not in entry


def _as_of(type: Type, value: TypeValue) -> TypeValue:
    """``value``, taken for ``type`` from its base."""
    return TypeValue(
        type.id, value.property, value.low, value.high, value.usual_low, value.usual_high,
        value.from_type, value.source, value.url, value.count,
    )  # fmt: skip
