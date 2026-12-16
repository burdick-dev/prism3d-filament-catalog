"""Checks that each page values.toml names still says what its entry quotes.

    catalog-quotes [--report FILE]

Every entry of the table (catalog.merge.filament_types.values) quotes the page it names as its
``source``. Each page is fetched once and each quote looked for in its text: a quote can be a few
parts, apart by " | ", such as a table's row and its column, each found on the page by itself.
The comparison closes up whitespace and ignores case, and reads "º" and "℃" as "°" and "°C", so a
page that only respaces its text still passes.

Exits 1 when a quote is not on its page, the entry's value to check against a new source; 2 when
nothing failed but a page could not be fetched, which is not a pass. ``--report`` writes what was
found as Markdown, for the issue the scheduled workflow keeps.
"""

import argparse
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from catalog.datasheets.checks import numbers_in
from catalog.datasheets.page import html_text, is_page
from catalog.datasheets.pdf import fetch_sheet, text_of
from catalog.datasheets.text import normalize
from catalog.merge.filament_types.values import table

#: How a quote's parts are written apart.
PARTS = " | "


@dataclass(frozen=True)
class Entry:
    """One property's entry for one type."""

    type_id: str
    property: str
    entry: dict[str, Any]

    def name(self) -> str:
        return f"{self.type_id}.{self.property}"


@dataclass(frozen=True)
class Finding:
    """An entry whose quote was not found: its page's text lacks it, or the page could not be had."""

    entry: Entry
    reason: str
    fetched: bool


def entries(listed: dict[str, dict[str, dict[str, Any]]]) -> list[Entry]:
    """Every entry of the table, in its order."""
    return [Entry(type_id, name, entry) for type_id, entry_of in listed.items() for name, entry in entry_of.items()]


def numbers_of(entry: dict[str, Any]) -> list[float]:
    """The numbers an entry gives, which its quote must state: its default's and its usual range's."""
    given = [entry.get("value"), entry.get("low"), entry.get("high"), *entry.get("usual", [])]
    return [float(number) for number in given if isinstance(number, int | float) and not isinstance(number, bool)]


#: Numbers a quote may spell out, as "at least four hours".
_words = {
    word: str(n)
    for n, word in enumerate(
        ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]
    )
}


def stated(quote: str) -> list[float]:
    """The numbers a quote states: as written, spelled out, a "215±10" range's ends, and a density in
    kg/m³ in g/cm³ too."""
    # A minus sign set apart from its number, as "about − 60 °C"; a hyphen between two is a range.
    quote = quote.replace("− ", "−")
    quote = re.sub(r"\b(" + "|".join(_words) + r")\b", lambda found: _words[found[1].lower()], quote, flags=re.I)
    found = numbers_in(quote)
    for middle, spread in re.findall(r"(\d+(?:\.\d+)?)\s*±\s*(\d+(?:\.\d+)?)", quote):
        found += [float(middle) - float(spread), float(middle) + float(spread)]
    if re.search(r"kg\s*/\s*m\s*(?:3|³)", quote):
        found += [number / 1000 for number in found]
    return found


def unquoted(entry: dict[str, Any]) -> list[float]:
    """The numbers an entry gives that its quote does not state."""
    found = stated(entry.get("quote", ""))
    return [number for number in numbers_of(entry) if not any(abs(number - each) < 1e-9 for each in found)]


def comparable(text: str) -> str:
    """Text as quotes are compared: whitespace dropped, case folded, degree signs made one."""
    text = normalize(text.replace("º", "°").replace("˚", "°"))
    return re.sub(r"\s+", "", text).casefold()


def missing_parts(quote: str, text: str) -> list[str]:
    """The parts of ``quote`` that are not in a page's ``text``."""
    page = comparable(text)
    return [part for part in quote.split(PARTS) if comparable(part) not in page]


def page_text(data: bytes) -> str:
    """A fetched page's text: a web page's visible text, or a PDF's."""
    return html_text(data) if is_page(data) else text_of(data)


def check(listed: dict[str, dict[str, dict[str, Any]]], fetch: Callable[[str], bytes | str]) -> list[Finding]:
    """Every entry whose quote is not on its page, fetching each page once."""
    found: list[Finding] = []
    for url, group in _by_source(entries(listed)).items():
        got = fetch(url)
        if isinstance(got, str):
            found.extend(Finding(entry, f"{url} could not be fetched: {got}", False) for entry in group)
            continue
        text = page_text(got)
        for entry in group:
            missing = missing_parts(entry.entry["quote"], text)
            if missing:
                found.append(Finding(entry, f"not on {url}: " + "; ".join(f'"{part}"' for part in missing), True))
    return found


def _by_source(listed: Iterable[Entry]) -> dict[str, list[Entry]]:
    grouped: dict[str, list[Entry]] = {}
    for entry in listed:
        grouped.setdefault(entry.entry["source"], []).append(entry)
    return grouped


def status(findings: list[Finding]) -> int:
    """0 when every quote was found; 1 when one is not on its page; 2 when only pages were not had."""
    if any(finding.fetched for finding in findings):
        return 1
    return 2 if findings else 0


def report(findings: list[Finding]) -> str:
    """The findings as Markdown: the quotes a page no longer has first, then the pages not fetched."""
    if not findings:
        return "Every quote in values.toml is on its page.\n"
    lines = ["Entries of `src/catalog/merge/filament_types/values.toml` whose quote was not found:", ""]
    for heading, fetched in (("Not on the page", True), ("Page not fetched", False)):
        group = [finding for finding in findings if finding.fetched == fetched]
        if group:
            lines += [f"### {heading}", "", *(f"- `{f.entry.name()}`: {f.reason}" for f in group), ""]
    return "\n".join(lines)


def _fetch(url: str) -> bytes | str:
    try:
        return fetch_sheet(url)
    except Exception as error:
        return f"{type(error).__name__}: {error}"


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-quotes", description=__doc__.split("\n\n")[0])
    parser.add_argument("--report", type=Path, help="write the findings here as Markdown")
    args = parser.parse_args()
    findings = check(table(), _fetch)
    text = report(findings)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text, end="")
    sys.exit(status(findings))


if __name__ == "__main__":
    main()
