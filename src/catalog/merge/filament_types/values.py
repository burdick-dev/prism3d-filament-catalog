"""Each type's default and usual range for every setting and plastic property (issue #49).

A default fills a filament's gap; the usual range marks a maker's value as unusual for its type.
Each comes, in this order, from:

1. the hand-written table (values.toml) for the type, which wins where it has the property;
2. the catalog's own filaments of the type: the median of their values, and the middle 95% of
   them as the usual range;
3. the same two for the type's base material, labelled with the base's type.

A trait type, such as PLA-CF, overrides its base's value only with the table's or with one at least
``OVERRIDE_FROM`` of its own filaments state, and never by taking away what the base has: a value
the base has is not overridden by "not needed" or none, nor a needed enclosure by ``not_needed``.
Otherwise the base's value stands, and the trait type's own only fills a gap the base leaves.

A table entry without a usual range takes the catalog's, worked out as in 2 and 3. A range the
table gives for a single value, such as a density of 1.21–1.43 g/cm³, widens the catalog's usual
range to cover it, and its default is the catalog's median, when the catalog has one. The table can
say a setting is not needed (PLA needs no heated chamber), which gives a row with no values.
Strength and other test results are never defaulted.

Whether a type needs an enclosure is a level, not a number: ``required``, ``recommended`` or
``not_needed``. It comes in the same order, the catalog's being the level most of the type's
filaments that state one give.
"""

import statistics
import tomllib
from collections import Counter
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
        return next((m.value for m in filament.datasheet if m.property == property and m.value is not None), None)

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
    #: The default of a property that is a level rather than a number, such as ``recommended`` for
    #: ``enclosure``; ``None`` for the rest.
    level: str | None = None


#: The property whose default is a level: whether a filament needs an enclosed printer.
ENCLOSURE = "enclosure"
#: Its levels, the strictest first: a tie among the catalog's filaments takes the strictest.
LEVELS = ["required", "recommended", "not_needed"]
_KNOWN_LEVELS = frozenset(LEVELS)

#: How many of a trait type's filaments must state a value before it overrides its base's.
OVERRIDE_FROM = 3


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


def _stated(property: Property, filaments: Iterable[Filament]) -> list[tuple[float | None, float | None]]:
    """The ends each filament that states ``property`` gives for it."""
    stated = (property.ends(filament) for filament in filaments)
    return [(low, high) for low, high in stated if low is not None or high is not None]


def _lows_and_highs(stated: list[tuple[float | None, float | None]]) -> tuple[list[float], list[float]]:
    return [low for low, _ in stated if low is not None], [high for _, high in stated if high is not None]


def _median(values: list[float], places: int) -> float | None:
    return round(statistics.median(values), places) if values else None


def _in_order(low: float | None, high: float | None) -> tuple[float | None, float | None]:
    """``low`` and ``high``, the lower first: ends from different filaments can cross."""
    if low is not None and high is not None and low > high:
        return high, low
    return low, high


def _defaults(stated: list[tuple[float | None, float | None]], places: int) -> tuple[float | None, float | None]:
    """The median of each end, of the filaments that state both ends when any do, so a default
    range is one some filament gives the shape of; in order."""
    whole = [ends for ends in stated if None not in ends]
    lows, highs = _lows_and_highs(whole or stated)
    return _in_order(_median(lows, places), _median(highs, places))


def _usual_of(stated: list[tuple[float | None, float | None]], places: int) -> tuple[float, float]:
    """The middle 95% of every end stated: from the lows' 2.5% to the highs' 97.5%."""
    lows, highs = _lows_and_highs(stated)
    low = round(_quantile(lows or highs, _TAIL), places)
    high = round(_quantile(highs or lows, 1 - _TAIL), places)
    return min(low, high), max(low, high)


def _work_out(property: Property, filaments: Iterable[Filament]) -> _Worked | None:
    """The type's defaults and usual range, from its filaments that state ``property``; ``None``
    when none does."""
    stated = _stated(property, filaments)
    if not stated:
        return None
    return _Worked(*_defaults(stated, property.places), *_usual_of(stated, property.places), len(stated))


@cache
def table() -> dict[str, dict[str, dict[str, Any]]]:
    """values.toml: each type id, to each property's entry."""
    return tomllib.loads(resources.files("catalog.merge.filament_types").joinpath("values.toml").read_text("utf-8"))


def _default(entry: dict[str, Any]) -> tuple[float | None, float | None]:
    """A table entry's default: none, one value twice, or a range's ends."""
    if entry.get("none"):
        return None, None
    if "value" in entry:
        return float(entry["value"]), float(entry["value"])
    return _number(entry.get("low")), _number(entry.get("high"))


def _usual(entry: dict[str, Any], worked: _Worked | None) -> tuple[float | None, float | None]:
    """A table entry's usual range: its own, else the catalog's, and none for a setting not needed."""
    usual = entry.get("usual")
    if usual is not None:
        return float(usual[0]), float(usual[1])
    if worked is None or entry.get("none"):
        return None, None
    return worked.usual_low, worked.usual_high


def _covering(
    usual: tuple[float | None, float | None], default: tuple[float | None, float | None]
) -> tuple[float | None, float | None]:
    """``usual`` widened to cover ``default``, so a type's own default is never unusual for it: the
    table's PEI drying at 150 °C, where makers' sheets give 120-148 °C."""
    low, high = usual
    if low is None or high is None:
        return usual
    ends = [end for end in default if end is not None]
    return min([low, *ends]), max([high, *ends])


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


def _a_range(entry: dict[str, Any]) -> bool:
    """Whether a table entry gives a range rather than one value or none."""
    return not entry.get("none") and "value" not in entry


def type_values(
    types: Sequence[Type], placed: Sequence[tuple[Type, Filament]], listed: dict[str, dict[str, dict[str, Any]]]
) -> list[TypeValue]:
    """Every type's value for each property it has one for, by type, then ``PROPERTIES``; then
    each type's enclosure."""
    members: dict[str, list[Filament]] = {}
    for type, filament in placed:
        members.setdefault(type.id, []).append(filament)
    by_id = {type.id: type for type in types}
    found = [
        _Lookup(type, _base_of(type, by_id), property, members, listed).value()
        for type in types
        for property in PROPERTIES
    ]
    enclosures = [_enclosure(type, _base_of(type, by_id), members, listed) for type in types]
    return [value for value in [*found, *enclosures] if value is not None]


def _base_of(type: Type, by_id: dict[str, Type]) -> Type | None:
    """The type of ``type``'s base, for a type with a trait."""
    return by_id.get(type_id(type.base, None)) if type.trait else None


def _resolve(own: TypeValue | None, base: TypeValue | None) -> TypeValue | None:
    """A trait type's value, ``own``, against its base's: ``own`` wins when it is well founded and
    takes nothing away from the base's; otherwise the base's stands, and ``own`` fills a gap."""
    return own if _overrides(own, base) else base


def _overrides(own: TypeValue | None, base: TypeValue | None) -> bool:
    """Whether a trait type's value replaces its base's: there is one, and the base has none or it
    replaces the base's."""
    return own is not None and (base is None or _replaces(own, base))


def _replaces(own: TypeValue, base: TypeValue) -> bool:
    """Whether a trait type's value replaces its base's: well founded, and taking nothing away."""
    return _well_founded(own) and (_empty(base) or not _empty(own))


def _well_founded(value: TypeValue) -> bool:
    """Whether a value is the table's, or one at least ``OVERRIDE_FROM`` filaments state."""
    return value.source == TABLE or value.url is not None or (value.count or 0) >= OVERRIDE_FROM


def _empty(value: TypeValue) -> bool:
    """Whether a value says nothing is needed: no default, or an enclosure not needed."""
    return value.low is None and value.high is None and value.level in (None, "not_needed")


def _enclosure(
    type: Type, base: Type | None, members: dict[str, list[Filament]], listed: dict[str, dict[str, dict[str, Any]]]
) -> TypeValue | None:
    """A type's enclosure level: the table's for the type, else its filaments'; for a trait type,
    against its base's."""
    own = _level_of(type, type, members, listed)
    return own if base is None else _resolve(own, _level_of(type, base, members, listed))


def _level_of(
    type: Type, candidate: Type, members: dict[str, list[Filament]], listed: dict[str, dict[str, dict[str, Any]]]
) -> TypeValue | None:
    """``candidate``'s enclosure level, as ``type``'s value."""
    origin = _table_level(candidate, listed) or _catalog_level(candidate, members)
    if origin is None:
        return None
    level, found = origin
    return TypeValue(
        type.id, ENCLOSURE, None, None, None, None, found.from_type, found.source, found.url, found.count, level
    )


def _table_level(candidate: Type, listed: dict[str, dict[str, dict[str, Any]]]) -> tuple[str, _Origin] | None:
    """The table's enclosure level for ``candidate``, if it gives one."""
    entry = listed.get(candidate.id, {}).get(ENCLOSURE)
    return None if entry is None else (entry["value"], _Origin(candidate.id, TABLE, entry["source"], None))


def _catalog_level(candidate: Type, members: dict[str, list[Filament]]) -> tuple[str, _Origin] | None:
    """The level most of ``candidate``'s filaments that state one give, the strictest on a tie."""
    stated = Counter(f.enclosure for f in members.get(candidate.id, []) if f.enclosure in _KNOWN_LEVELS)
    if not stated:
        return None
    level = max(stated, key=lambda level: (stated[level], -LEVELS.index(level)))
    return level, _Origin(candidate.id, CATALOG, None, stated.total())


@dataclass(frozen=True)
class _Origin:
    """Where a type's value came from: the type it was taken for, and its source, url and count."""

    from_type: str
    source: str
    url: str | None
    count: int | None


@dataclass(frozen=True)
class _Lookup:
    """One type's value for one property: from this type, then from its base."""

    type: Type
    base: Type | None
    property: Property
    members: dict[str, list[Filament]]
    listed: dict[str, dict[str, dict[str, Any]]]

    def value(self) -> TypeValue | None:
        own = self._for(self.type)
        return own if self.base is None else _resolve(own, self._for(self.base))

    def _worked(self, candidate: Type) -> _Worked | None:
        return _work_out(self.property, self.members.get(candidate.id, []))

    def _for(self, candidate: Type) -> TypeValue | None:
        entry = self.listed.get(candidate.id, {}).get(self.property.name)
        if entry is not None:
            return self._from_table(candidate, entry)
        worked = self._worked(candidate)
        if worked is None:
            return None
        usual = (worked.usual_low, worked.usual_high)
        return self._row((worked.low, worked.high), usual, _Origin(candidate.id, CATALOG, None, worked.count))

    def _nearest_worked(self, candidate: Type) -> tuple[_Worked | None, Type]:
        """The catalog's values for ``candidate``, or, for this type with none, for its base."""
        worked = self._worked(candidate)
        if worked is None and candidate is self.type and self.base is not None:
            return self._worked(self.base), self.base
        return worked, candidate

    def _from_table(self, candidate: Type, entry: dict[str, Any]) -> TypeValue:
        worked, worked_for = self._nearest_worked(candidate)
        if self.property.single and worked is not None and _a_range(entry):
            return self._widened(entry, worked, worked_for)
        default = _default(entry)
        usual = _covering(_usual(entry, worked), default)
        return self._row(default, usual, _Origin(candidate.id, TABLE, entry["source"], None))

    def _widened(self, entry: dict[str, Any], worked: _Worked, worked_for: Type) -> TypeValue:
        """A range the table gives for one value widens the catalog's usual range, and the catalog's
        median is the default: a reference's narrow range, such as ABS's density, never marks more
        makers' values unusual than the catalog alone would."""
        usual = entry.get("usual") or [entry.get("low"), entry.get("high")]
        widened = (min(float(usual[0]), worked.usual_low), max(float(usual[1]), worked.usual_high))
        origin = _Origin(worked_for.id, CATALOG, entry["source"], worked.count)
        return self._row((worked.low, worked.high), widened, origin)

    def _row(
        self, default: tuple[float | None, float | None], usual: tuple[float | None, float | None], origin: _Origin
    ) -> TypeValue:
        return TypeValue(
            self.type.id,
            self.property.name,
            *default,
            *usual,
            origin.from_type,
            origin.source,
            origin.url,
            origin.count,
        )
