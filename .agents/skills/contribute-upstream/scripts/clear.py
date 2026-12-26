"""Which of a sheet's values are clear enough to send with nobody reading the sheet.

The database's own check finds that a number is on the sheet, not that it is the right one. What a person
caught when they read the sheets of what was sent until December 2026 is a rule here: a value one of them
meets waits for a person. They ask too often rather than too seldom.
"""

import re
from collections.abc import Mapping
from typing import Any

#: A mark that sends the reader to a footnote, which may say how the pieces were made or annealed.
_footnote = re.compile(r"[*†‡¹²³]")
_anneal = re.compile(r"anneal|temper(?:ed|n)|getempert|heat[- ]treat", re.IGNORECASE)
#: What speaks of no annealed piece: a glass print bed, and Polymaker's "Annealing setting -", which is none.
_no_anneal = re.compile(r"\btempered glass|\bannealing settings?\s*[:：]?\s*[-–](?!\s*\d)", re.IGNORECASE)
#: A sheet saying how all its pieces were annealed, as Bambu Lab's do.
_all_annealed = re.compile(
    r"\bAll the specimens were (annealed(?: and dried)?) at (\d+)\s*[°˚]\s*C for (\d+)\s*h(?:ours?)? before testing\b"
)
_number = re.compile(r"\d+(?:[.,]\d+)*")
#: The numbers of a row that are no result: a standard's, a load, a temperature, a rate, a thickness, a
#: test's own direction, and the unit's.
_NOT_RESULTS = (
    r"(?:\b|(?<=[A-Z]))(?:DIN|EN|ISO|ASTM|GB\s*/?\s*T|IEC|JIS|UL|BS|NF)\s*(?:EN\s*|ISO\s*)*[A-Z]?\s*\d+(?:[-/:.]\s*\w+)*",
    r"\b[DE]\s?\d{3,4}(?:-\w+)?\b",
    r"\bTy(?:pe?|p)\.?\s*\w+",
    r"\d+(?:[.,]\d+)?\s*(?:k?J/m\s?[2²]|N/mm\s?[2²]|g/cm\s?[3³]|mm/min|mm/s|kg/cm\s?[2²]|°\s*C?/h)",
    r"(?:k?J/m|N/mm|g/cm|kg/cm)\s?\^?[2²3³]",
    r"[@(]?\s*\d+(?:[.,]\d+)?\s*(?:MPa|psi|kgf?|N|mm)\b\)?",
    r"[@(,]\s*[-+]?\d+\s*°\s*C\)?",
    r"\(\s*\d+\s*°\s*\)",
)
_not_results = re.compile("|".join(_NOT_RESULTS), re.IGNORECASE)
_condition = re.compile(r"\d\s*°|mm/min|mm/s", re.IGNORECASE)
#: A sheet saying how its pieces lay as they were printed.
_orientation = re.compile(r"orientation|print(?:ing)? direction|build direction", re.IGNORECASE)
#: One that says it for all of them, as 3DXTech's "Specimen Orientation: XY Flat".
_all_flat = re.compile(r"\bSpecimen Orientation:\s*X-?Y\b", re.IGNORECASE)
_edge = re.compile(r"\bX\s*[-‐–]?\s*Z\b|\bon[- ]edge\b", re.IGNORECASE)

#: What a sheet calls each setting. One of another's words between a label and its number means the
#: number may be the other's.
WORDS = {
    "print_temperature": r"nozzle|extru\w*|hot[- ]?end|print(?:ing)?\s+temp\w*|düse\w*|drucktemperatur",
    "bed_temperature": r"\bbed\b|build\s*plate|platform|heated\s+plate|druckbett|heizbett",
    "chamber_temperature": r"chamber|enclosure|bauraum",
    "fan_speed": r"\bfans?\b|cooling|lüfter\w*",
    "print_speed": r"(?:print(?:ing)?|travel)\s*speed|\bspeed\b|geschwindigkeit",
    "dry": r"\bdry\w*|trockn\w*",
    "density": r"densit\w*|specific\s+gravity|dichte",
}
#: How far a setting's numbers may be from its label, in characters.
MOST_APART = 120


def _values(text: str) -> list[float]:
    return [float(each.replace(",", ".")) for each in _number.findall(text) if len(re.findall(r"[.,]", each)) < 2]


def annealed_as(text: str) -> str | None:
    """How the sheet says all its pieces were annealed, as the database has it of such sheets
    ("annealed and dried at 55 °C for 8 h"); ``None`` when it does not say, or says it two ways."""
    said = {f"{how} at {heat} °C for {hours} h" for how, heat, hours in _all_annealed.findall(" ".join(text.split()))}
    return said.pop() if len(said) == 1 else None


def conditioned(entry: dict[str, Any], text: str) -> dict[str, Any]:
    """An entry with how the sheet says all its pieces were annealed, when it says so and the piece was printed."""
    specimen, how = entry.get("specimen") or {}, annealed_as(text)
    printed = specimen.get("process") == "printed"
    return {**entry, "specimen": {**specimen, "conditioning": how}} if printed and how else entry


def unclear_entry(entry: Mapping[str, Any], text: str) -> str | None:
    """Why a person should look at an entry before it is sent, or ``None``. ``text`` is the sheet's."""
    quote, standard = str(entry["source_quote"]), str(entry.get("standard") or "")
    if _footnote.search(re.sub(r"m\s?[²³]", "", quote)):
        return "its row has a footnote"
    if not (entry.get("specimen") or {}).get("conditioning") and _anneal.search(_no_anneal.sub(" ", text)):
        return "the sheet speaks of annealing: were these pieces annealed?"
    if entry["property"].startswith("impact_strength") and not standard:
        return "the sheet names no standard, so Izod or Charpy is not said"
    if _condition.search(standard):
        return "a test condition is part of the standard's name"
    if entry["direction"] == "unknown" and _orientation.search(text):
        return "the sheet says how its pieces lay, and the value has no direction"
    if _edge.search(quote):
        return "its direction may be on edge (XZ) or upright (Z)"
    if entry["unit"] not in ("°C", "°F") and not _plain(entry, quote):
        return "its row has another number"
    if entry["unit"] in ("°C", "°F") and not _plain(entry, re.sub(r"[@(]?\s*\d+[.,]\d+\s*MPa\)?", " ", quote)):
        return "its row has another number"
    return None


def laid(entry: dict[str, Any], text: str) -> dict[str, Any]:
    """An entry with the direction the sheet gives all its printed pieces, when its row gives none."""
    printed = (entry.get("specimen") or {}).get("process") == "printed"
    return (
        {**entry, "direction": "XY"}
        if printed and entry["direction"] == "unknown" and _all_flat.search(text)
        else entry
    )


def _plain(entry: Mapping[str, Any], quote: str) -> bool:
    """Whether the row's only numbers are the entry's own."""
    own = [float(entry[name]) for name in ("value", "plus_minus") if entry.get(name) is not None]
    # The result first, as a rule below may take it for a load or a temperature.
    rest = quote
    for value in own:
        found = next((each for each in reversed(list(_number.finditer(rest))) if _values(each[0]) == [value]), None)
        if found is None:
            return False
        rest = f"{rest[: found.start()]} {rest[found.end() :]}"
    return not _number.search(_not_results.sub(" ", rest))


def words_of(name: str, values: list[float], text: str) -> str | None:
    """Where the sheet gives a setting its ``values``: from its label to the last of them, when no other
    number and no other setting's label is between; ``None`` when it is nowhere so plain."""
    others = [words for each, words in WORDS.items() if each != name]
    for label in re.finditer(WORDS[name], text, re.IGNORECASE):
        after = text[label.end() : label.end() + MOST_APART]
        found = list(_number.finditer(after))[: len(values)]
        if [value for each in found for value in _values(each[0])] != values:
            continue
        between = after[: found[-1].end()]
        if not any(re.search(words, between, re.IGNORECASE) for words in others):
            tail = re.match(r"\s*(?:°\s*[CF]?|℃|%|mm/s|h\w*|g/cm\s?[3³])?", after[found[-1].end() :])
            return " ".join((label[0] + between + (tail[0] if tail else "")).split())
    return None


def settings_words(settings: Mapping[str, float], text: str) -> tuple[dict[str, str], dict[str, str]]:
    """For each setting, the sheet's words that give it, and for each other why a person should look."""
    clear: dict[str, str] = {}
    unclear: dict[str, str] = {}
    for name in settings:
        field = re.sub(r"^(?:min|max)_", "", name)
        ends = [settings[each] for each in (f"min_{field}", f"max_{field}") if each in settings]
        if field in ("dry_temperature", "dry_time"):
            both = [settings[each] for each in ("dry_temperature", "dry_time") if each in settings]
            words = words_of("dry", both, text) or words_of("dry", both[::-1], text)
        elif field not in WORDS:
            unclear[name] = "the sheet's words for it are not looked for"
            continue
        elif field != "density" and (len(ends) < 2 or ends[0] == ends[1]):
            unclear[name] = "the sheet gives one number, not a range: is it a minimum, a maximum or neither?"
            continue
        else:
            words = words_of(field, ends or [settings[name]], text)
        if words is None:
            unclear[name] = "no plain label and number for it in the sheet's text"
        else:
            clear[name] = words
    return clear, unclear


def above_most(settings: Mapping[str, float], has: Mapping[str, Any]) -> dict[str, str]:
    """Each setting above the most the database has for it, as a drying temperature above its
    ``max_dry_temperature``, which its validation refuses: one of the two is wrong."""
    return {
        name: f"the database's `max_{name}` is {most}, which is less"
        for name, value in settings.items()
        if (most := has.get(f"max_{name}")) is not None and value > most
    }
