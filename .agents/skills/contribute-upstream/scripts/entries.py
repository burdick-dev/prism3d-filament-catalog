"""What a data sheet record gives the Open Filament Database: its settings, and its results as entries of
the database's ``mechanical`` array, each with a quote that is on the sheet as the database reads it.

"Copy, never compute" is the database's rule: a value goes in the unit the sheet prints, or not at all.
What it takes and how it finds a quote are its own: its schema and its check are given, not copied here.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

#: The record's settings with two ends, and what the database calls them.
RANGES = {
    "nozzle": "print_temperature",
    "bed": "bed_temperature",
    "chamber": "chamber_temperature",
    "fan": "fan_speed",
    "print_speed": "print_speed",
}
#: What the database calls our properties, where its name is another. It has one property for an impact
#: strength, Izod or Charpy: the standard says which.
SAME_AS = {
    "tensile_strength_yield": "yield_strength",
    "izod_impact_strength": "impact_strength",
    "izod_impact_strength_notched": "impact_strength_notched",
}
STRESS = frozenset({"MPa", "GPa", "psi", "ksi"})
IMPACT = frozenset({"kJ/m2", "J/m", "ft-lb/in"})
HEAT = frozenset({"°C", "°F"})
#: The units the database takes for each property (docs/manual.md, "Mechanical data").
UNITS = {
    **dict.fromkeys(("tensile_modulus", "tensile_strength", "yield_strength"), STRESS),
    **dict.fromkeys(("flexural_modulus", "flexural_strength"), STRESS),
    **dict.fromkeys(("impact_strength", "impact_strength_notched"), IMPACT),
    **dict.fromkeys(("heat_deflection_045", "heat_deflection_18", "vicat_softening"), HEAT),
    "elongation_at_break": frozenset({"%"}),
}
_body = re.compile(r"\b(?:ISO|ASTM|GB/?T|DIN|EN|IEC|JIS|UL|BS|NF|D\d{3}|E\d{3})")
#: A load after a standard's number, as in "ISO 75 1.8MPa": a condition, no part of its name.
_load = re.compile(r"\s*\(?\s*\d+(?:[.,]\d+)?\s*(?:MPa|psi|kg)\)?$", re.IGNORECASE)
#: How many lines of the sheet a row may be spread over.
MOST_LINES = 3
#: How much longer than our quote the sheet's row may be: longer, it holds other rows too.
MOST_LONGER = 1.3


@dataclass(frozen=True)
class Sheet:
    """A sheet as the database reads it."""

    url: str
    retrieved: str
    text: str
    #: The database's own normalizing of a quote and of a page.
    normalize: Callable[[str], str]
    #: The text normalized without its spaces, and where each character of that is in the text.
    _tight: str = field(init=False)
    _at: list[int] = field(init=False)

    def __post_init__(self) -> None:
        tight = [(each, at) for at, one in enumerate(self.text) for each in self.normalize(one) if not each.isspace()]
        object.__setattr__(self, "_tight", "".join(each for each, _ in tight))
        object.__setattr__(self, "_at", [at for _, at in tight])

    def find(self, words: str) -> Iterator[tuple[int, int]]:
        """Where ``words`` are in the text, however either is spaced."""
        wanted = re.sub(r"\s", "", self.normalize(words))
        at = self._tight.find(wanted) if wanted else -1
        while at >= 0:
            yield self._at[at], self._at[at + len(wanted) - 1] + 1
            at = self._tight.find(wanted, at + 1)

    def printed(self, words: str) -> str | None:
        """``words`` as the text writes them, or ``None`` when it does not have them."""
        return next((_line(self.text[start:end]) for start, end in self.find(words)), None)


#: Why a result is left out whose row the database's review would not find.
NO_QUOTE = "no quote of its row passes the database's check: add it by hand with one that does, or not at all"
#: The database's check of one entry: what is wrong with it, or nothing.
Check = Callable[[dict[str, Any]], list[str]]


def _line(text: str) -> str:
    return " ".join(text.split())


def settings_of(record: Mapping[str, Any]) -> dict[str, float]:
    """A record's settings under the database's names."""
    given: dict[str, float | None] = {"density": record.get("density"), "min_nozzle_diameter": record.get("min_nozzle")}
    for ours, theirs in RANGES.items():
        ends = record.get(ours) or {}
        given |= {f"min_{theirs}": ends.get("min"), f"max_{theirs}": ends.get("max")}
    drying = record.get("drying") or {}
    given |= {"dry_temperature": drying.get("temperature"), "dry_time": drying.get("hours")}
    return {name: value for name, value in given.items() if value is not None}


def standard_of(standard: str | None) -> str | None:
    """The standards a result names, without the test conditions our reader keeps beside them."""
    parts = [(part, _body.search(part)) for part in re.split(r",(?![^()]*\))", standard or "")]
    return ", ".join(_load.sub("", part[found.start() :].strip()) for part, found in parts if found) or None


def as_written(result: Mapping[str, Any]) -> dict[str, Any]:
    """A result in the unit its sheet prints: our reader keeps in MPa what a sheet gives in GPa."""
    written = dict(result)
    if result["unit"] == "MPa" and re.search(r"\bGPa\b", result["source_quote"], re.IGNORECASE):
        written["unit"] = "GPa"
        for name in ("value", "plus_minus"):
            if result.get(name) is not None:
                written[name] = round(result[name] / 1000, 6)
    return written


def _why_not(result: Mapping[str, Any], name: str) -> str | None:
    """Why a result is none the database takes, or ``None``."""
    if name not in UNITS:
        return "the database has no property for it"
    if result.get("value") is None or result.get("approximate"):
        return "a range, a bound or an approximate value"
    if result["unit"] not in UNITS[name]:
        return f"the database does not take it in {result['unit']}"
    return None


def quotes(sheet: Sheet, quote: str) -> Iterator[str]:
    """What may be the row on the sheet our ``quote`` is of, closest first: its cells in a row; from
    its label to the end of that line, or of one of the next, when that holds little beyond the row; or each
    where it is, as a table's header and a row of it are apart, with the "…" the database splits a quote at."""
    cells = quote.split("|")
    if (row := sheet.printed("".join(cells))) is not None:
        yield row
    labels = [start for start, _ in sheet.find(cells[0])]
    for lines in range(1, MOST_LINES + 1):
        for start in labels:
            row = _line(" ".join(sheet.text[start:].split("\n")[:lines]))
            if len(row) <= MOST_LONGER * len(quote):
                yield row
    apart = [sheet.printed(cell) for cell in cells]
    if len(cells) > 1 and all(apart):
        yield " … ".join(cell for cell in apart if cell)


def entry_of(result: Mapping[str, Any], sheet: Sheet, check: Check) -> dict[str, Any] | str:
    """A result as the database's entry, or why it is not sent."""
    name = SAME_AS.get(result["property"], result["property"])
    result = as_written(result)
    if (why := _why_not(result, name)) is not None:
        return why
    made = result.get("made")
    standard = sheet.printed(standard_of(result.get("standard")) or "")
    entry = {
        "property": name,
        # A moulded piece has no print direction.
        "direction": "unknown" if made == "moulded" else result["direction"] or "unknown",
        "value": result["value"],
        "plus_minus": result.get("plus_minus"),
        "unit": result["unit"],
        "standard": standard,
        "condition": result["conditioning"] if result.get("conditioning") in ("dry", "conditioned") else None,
        "specimen": _specimen(made),
        "source_type": "primary",
        "source_url": sheet.url,
        "source_quote": "",
        "retrieved": sheet.retrieved,
    }
    entry = {key: value for key, value in entry.items() if value is not None}
    for quote in quotes(sheet, result["source_quote"]):
        entry["source_quote"] = quote
        if not check(entry):
            return entry
    return NO_QUOTE


def _specimen(made: str | None) -> dict[str, str] | None:
    """How the pieces were made: annealed ones were printed first, and how they were annealed is in the
    sheet's own words, for whoever prepares the change to add as ``conditioning``."""
    process = "printed" if made == "annealed" else made
    return {"process": process} if process in ("printed", "moulded") else None


def entries_of(
    record: Mapping[str, Any], sheet: Sheet, check: Check
) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]]]:
    """A record's results as entries, and those left out: the property, why, and the sheet's row."""
    entries: dict[tuple[Any, ...], dict[str, Any]] = {}
    left: list[tuple[str, str, str]] = []
    # A result that does not say how its pieces were made has the sheet's word for all of them.
    pieces = {"made": (record.get("specimen") or {}).get("process")}
    for result in record["measurements"]:
        entry = entry_of({**pieces, **result}, sheet, check)
        if isinstance(entry, str):
            left.append((result["property"], entry, result["source_quote"]))
            continue
        key = tuple(
            str(entry.get(name)) for name in ("property", "direction", "condition", "standard", "unit", "specimen")
        )
        if key in entries:
            left.append((result["property"], "a repeat of a row already taken", result["source_quote"]))
        else:
            entries[key] = entry
    return list(entries.values()), left
