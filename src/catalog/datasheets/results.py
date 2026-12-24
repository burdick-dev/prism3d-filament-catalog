"""How a reader keeps the results it reads, whatever maker's sheet they come from.

A reader finds its sheet's rows; these take each row through the shared row reader
(catalog.datasheets.rows) into the reading, so every maker's results are kept the same way.
"""

import re
from collections.abc import Callable, Iterable

from catalog.datasheets.record import (
    DatasheetRecord,
    Direction,
    HeldBack,
    Kind,
    Made,
    Measurement,
    Reading,
    held,
    reading,
)
from catalog.datasheets.rows import label_of, read_row, why_unread

#: Why a row is held back that a reader cannot take, though the row reader names no cause
#: (catalog.datasheets.rows.why_unread): the reader could not fit it to its table.
NOT_EXACT = "not one result, as its reader takes the table"

#: Why a density given as a range, a bound or an approximate value is held back: a filament records
#: one exact density.
DENSITY_NOT_EXACT = "a density given as a range, a bound or an approximate value, where the records keep one"


#: Why an impact strength below freezing is held back: its property does not say so, and it would be
#: read as the one at room temperature.
BELOW_FREEZING = "an impact strength below freezing, where the catalog keeps the one at room temperature"
_below_freezing = re.compile(r"(?<![\w.,])[-−]\s?\d+\s*(?:°|º|℃)")
#: Why an Izod result per metre of notch gives way to one per area.
GIVEN_PER_AREA = "the sheet gives it in kJ/m2 too, which is kept"


def keep(read: Reading, result: Measurement, seen: set[str]) -> None:
    """A result into ``read``: density as the filament's, and the first of a property and direction
    from pieces made one way, or its Izod result in kJ/m2 when it gives one in J/m before.

    ``seen`` holds the property, direction and making of every result kept so far from this sheet; a
    repeat is listed under ``unparsed``.
    """
    if result["property"] == "density":
        _keep_density(read, result)
    elif _is_below_freezing(result):
        _rule_out(read, result, BELOW_FREEZING)
    elif (key := _key(result)) in seen and not _gives_way(read, key, result):
        read["unparsed"].append(f"(repeated) {result['source_quote']}")
        read["held_back"].append(held(result, "repeated: the sheet's first result for it is kept", "excluded_by_rule"))
    else:
        seen.add(key)
        read["measurements"].append(result)


def _keep_density(read: Reading, result: Measurement) -> None:
    """The first exact density as the filament's; one that is not exact is passed over."""
    if result["value"] is None or result.get("approximate"):
        pass_over(read, result["source_quote"], DENSITY_NOT_EXACT)
    elif read["density"] is None:
        read["density"] = result["value"]


def _is_below_freezing(result: Measurement) -> bool:
    """Whether a result is an impact strength its row says was measured below freezing."""
    return "impact_strength" in result["property"] and bool(_below_freezing.search(result["source_quote"]))


def _rule_out(read: Reading, result: Measurement, reason: str) -> None:
    """A result the row reader took, left out by a rule and held back for ``reason``."""
    read["excluded"].append(result["source_quote"])
    read["held_back"].append(held(result, reason, "excluded_by_rule"))


def _gives_way(read: Reading, key: str, result: Measurement) -> bool:
    """Whether the result kept for ``key`` is in J/m and ``result`` in kJ/m2, the unit of most sheets:
    the kept one is then held back."""
    kept = next((each for each in read["measurements"] if _key(each) == key), None)
    if kept is None or (kept["unit"], result["unit"]) != ("J/m", "kJ/m2"):
        return False
    read["measurements"].remove(kept)
    _rule_out(read, kept, GIVEN_PER_AREA)
    return True


def _key(result: Measurement) -> str:
    """What two results of one sheet must not both have: their property, direction and making."""
    return f"{result['property']}:{result['direction']}:{result.get('made', '')}"


def take_as_made(read: Reading | DatasheetRecord, quote: str, made: Made | None, row: str | None = None) -> None:
    """A row of results whose pieces the sheet says were ``made`` otherwise than printed, or does not
    say how (``None``): each kept, so labelled, quoting ``quote``, and read from ``row`` (``quote`` by
    default, its cells apart by " | " read as one row). One that cannot be read is listed under
    ``unparsed``."""
    taken = read_row((quote if row is None else row).replace(" | ", " "))
    if taken == "skip":
        return
    if taken is None:
        not_read(read, quote, row)
        return
    seen = {_key(result) for result in read["measurements"]}
    for result in taken:
        keep(read, {**result, "source_quote": quote, "made": made}, seen)  # type: ignore[arg-type]


def take_row(
    read: Reading, row: str, seen: set[str], conditioning: str | None = None, direction: Direction | None = None
) -> None:
    """One row of a results table into ``read``: each result it states is kept, a row that is no
    result the catalog keeps is passed over, and one that cannot be read exactly is listed under
    ``unparsed``. ``direction``, when given, is the one the sheet says the row's pieces were printed
    in, as a footnote may say where the row does not."""
    taken = read_row(row, conditioning=conditioning)
    if taken == "skip":
        return
    if taken is None:
        not_read(read, row)
        return
    for result in taken:
        keep(read, result if direction is None else {**result, "direction": direction}, seen)


def take_rows(read: Reading, rows: Iterable[str], direction: Callable[[str], Direction | None] | None = None) -> None:
    """Every row of a results table into ``read`` (:func:`take_row`), each in the direction
    ``direction`` gives it, if any."""
    seen: set[str] = set()
    for row in rows:
        take_row(read, row, seen, direction=None if direction is None else direction(row))


def table_of(
    text: str, title: re.Pattern[str], table: re.Pattern[str], version: re.Pattern[str]
) -> tuple[Reading, list[str]] | None:
    """A sheet titled by ``title``'s first group and versioned by ``version``'s, if it matches, with
    the lines of ``table``'s first group; ``None`` when it has no such title or table."""
    named, found = title.search(text), table.search(text)
    if named is None or found is None:
        return None
    versioned = version.search(text)
    return reading(named[1], None if versioned is None else versioned[1]), found[1].splitlines()


def stated(
    quote: str, reason: str, kind: Kind = "excluded_by_rule", row: str | None = None, values: bool = True
) -> list[HeldBack]:
    """Each value ``quote`` states, held back for ``reason``: one per result the row reader takes
    from ``row`` (``quote`` by default, its cells apart by " | " read as one row), or one without a
    value when it takes none, or when ``values`` is false: a row whose numbers it would misread."""
    taken = read_row((quote if row is None else row).replace(" | ", " ")) if values else None
    if isinstance(taken, list) and taken:
        return [held({**result, "source_quote": quote}, reason, kind) for result in taken]
    property, direction = label_of((quote if row is None else row).replace(" | ", " "))
    return [
        {
            "property": property,
            "direction": direction,
            "value": None,
            "plus_minus": None,
            "unit": None,
            "source_quote": quote,
            "reason": reason,
            "kind": kind,
        }
    ]


def leave_out(
    read: Reading | DatasheetRecord,
    quote: str,
    reason: str,
    listed: str | None = None,
    row: str | None = None,
    values: bool = True,
) -> None:
    """A row left out by a rule: ``listed`` (``quote`` by default) under ``excluded``, and each value
    it states held back for ``reason`` (:func:`stated`)."""
    read["excluded"].append(quote if listed is None else listed)
    read.setdefault("held_back", []).extend(stated(quote, reason, row=row, values=values))


def pass_over(
    read: Reading | DatasheetRecord,
    quote: str,
    reason: str,
    listed: str | None = None,
    row: str | None = None,
    values: bool = True,
) -> None:
    """A row not read: ``listed`` (``quote`` by default) under ``unparsed``, and each value it states
    held back for ``reason`` (:func:`stated`)."""
    read["unparsed"].append(quote if listed is None else listed)
    read.setdefault("held_back", []).extend(stated(quote, reason, row=row, values=values))


def not_read(read: Reading | DatasheetRecord, quote: str, row: str | None = None, values: bool = True) -> None:
    """A row the row reader takes no one result from, passed over (:func:`pass_over`) for why it does
    not. ``row`` is what it was given, when that is not ``quote``."""
    reason = why_unread((quote if row is None else row).replace(" | ", " ")) or NOT_EXACT
    pass_over(read, quote, reason, row=row, values=values)
