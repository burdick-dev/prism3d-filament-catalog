"""Sorts the errata into the few things a person could act on, and reports them.

    catalog-triage [--catalog catalog.db] [--out report.md]

Fixed rules, over catalog.db's HEAD commit: an erratum asks for a link to be checked, a reader to be
improved or a suspect value to be reviewed, or is held back on purpose and asks for nothing. What is
left is one finding for each maker and cause, under a key that stays the same from run to run
whatever is in it. The report lists each finding, and counts what asks for nothing by reason, so a
reason sorted wrongly shows. It opens no issue and changes nothing.
"""

from catalog.storage.dolt import PATH, Connection, read_committed, rows  # isort: skip  (loads DoltLite first)

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from catalog.datasheets import rows as row_reader
from catalog.datasheets.readers import novtau
from catalog.datasheets.results import NOT_EXACT
from catalog.export.errata import _escape, _link, _reason_pattern

#: What each kind of finding asks for, in the order they are listed.
ACTIONS = {"link": "Check a link", "value": "Review a suspect value", "reader": "Improve a reader"}
#: The most items a finding lists; it says how many more there are.
MOST_ITEMS = 25
#: The fewest rows of one maker and cause that are worth a change to a reader.
FEWEST_ROWS = 5


@dataclass(frozen=True)
class Cause:
    """Why something was held back, as a finding is keyed and titled by it."""

    action: str
    slug: str
    title: str


WRONG_SHEET = Cause("link", "wrong-sheet", "linked sheets are for another product")
NOT_FETCHED = Cause("link", "not-fetched", "linked sheets cannot be fetched")
NOT_A_SHEET = Cause("link", "not-a-sheet", "links lead to no sheet")
SUSPECT = Cause("value", "suspect", "values fail a check or are doubted")
NOT_READ = Cause("reader", "not-read", "the reader fails on a sheet")
TEMPLATE = Cause("reader", "template", "sheets are in a layout no reader knows")

#: The start of a whole sheet's reason, and what it asks for. One not here asks for nothing.
_SHEETS = {
    "the sheet is for ": WRONG_SHEET,
    "the sheet has no column for ": WRONG_SHEET,
    "not a template this reader knows": TEMPLATE,
    "the page lists no specifications": NOT_A_SHEET,
    "a web page, not a sheet": NOT_A_SHEET,
    "the store page led to a file": NOT_A_SHEET,
    "not a web page, as ": NOT_A_SHEET,
    "off ": NOT_A_SHEET,
}

#: The rules that hold back a value a better reader might read. Every other rule holds one back on
#: purpose, or for want of what the sheet does not say: a heat deflection's load, a number where the
#: piece did not break, a digit text recognition was unsure of.
_ROWS = {
    row_reader.SPLIT_NUMBER: Cause("reader", "split-number", "numbers have a gap in them"),
    row_reader.NO_NUMBER: Cause("reader", "no-number", "rows with no number found"),
    row_reader.SEVERAL_LOADS: Cause("reader", "several-loads", "heat deflections with more than one load"),
    row_reader.NO_UNIT: Cause("reader", "no-unit", "rows with no unit found"),
    row_reader.SEVERAL_UNITS: Cause("reader", "several-units", "rows with more than one unit"),
    row_reader.SEVERAL_NUMBERS: Cause("reader", "several-numbers", "rows with more than one number"),
    "its cells are not the table's columns": Cause("reader", "columns", "rows that do not fit their table's columns"),
    "its ± is drawn as two marks apart from its numbers, so they cannot be told apart": Cause(
        "reader", "drawn-plus-minus", "± drawn apart from its numbers"
    ),
    novtau.NOT_READ: Cause("reader", "both-directions", "rows that give both directions, each a range"),
    NOT_EXACT: Cause("reader", "not-one-result", "rows that are not one result"),
}

#: A unit the row reader does not take is reader work only when it converts to the catalog's: J/m,
#: kg·cm/cm and cm³/10 min measure something else.
CONVERTIBLE = Cause("reader", "psi", "results in psi")
_psi = re.compile(r"\bk?psi\b", re.IGNORECASE)

#: What a value held back before its cause was kept starts with; its cause is found from its quote.
_BEFORE_CAUSES = "not one result: "
#: The shared row reader takes such a value's quote, which does not say its maker's reader would.
NOT_KNOWN = "held back before its cause was kept, and not known until its sheet is read again"
#: A sheet's own unit for a property the catalog keeps in another: right, and nothing to act on.
_other_unit = re.compile(r"izod_\w+ should be in kJ/m2, not J/m")
#: What a whole sheet's reason ends with when its filament keeps a record (catalog.storage.sheet_errata).
_kept = re.compile(r"; the values read from \S+ on \S+ are kept$")


@dataclass
class Item:
    """One thing a finding lists: a sheet, or a value of one, however many filaments link it."""

    url: str
    reason: str
    quote: str | None
    filaments: list[str] = field(default_factory=list)


@dataclass
class Finding:
    """What one maker's errata of one cause ask for."""

    brand_id: str
    brand: str
    cause: Cause
    items: dict[tuple[str, str, str | None], Item] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """What the finding is known by from run to run: never its title, counts or items."""
        return f"{self.cause.action}/{self.cause.slug}/{self.brand_id}"

    @property
    def due(self) -> bool:
        """Whether it is worth acting on: a few rows of one cause are not, and anything else is."""
        of_rows = self.cause == CONVERTIBLE or self.cause in _ROWS.values()
        return not of_rows or len(self.items) >= FEWEST_ROWS

    @property
    def title(self) -> str:
        return f"{self.brand}: {self.cause.title}"


def reason_of(erratum: dict[str, Any]) -> str:
    """Why an erratum's value or sheet is held back, in today's words and without what is kept."""
    reason = _kept.sub("", str(erratum["reason"]))
    if erratum["kind"] == "excluded_by_rule" and reason.startswith(_BEFORE_CAUSES):
        return row_reader.why_unread(str(erratum["quote"] or "").replace(" | ", " ")) or NOT_KNOWN
    return reason


def cause_of(kind: str, reason: str, quote: str | None = None) -> Cause | None:
    """What an erratum asks for, or ``None`` when it is held back on purpose."""
    if kind == "not_fetched":
        return NOT_FETCHED
    if kind == "not_read":
        return NOT_READ
    if kind == "sheet_held_back":
        return next((cause for start, cause in _SHEETS.items() if reason.startswith(start)), None)
    if kind in ("failed_check", "doubted"):
        return None if _other_unit.fullmatch(reason) else SUSPECT
    if reason == row_reader.UNREAD_UNIT:
        return CONVERTIBLE if _psi.search(quote or "") else None
    return _ROWS.get(reason)


def triage(db: Connection) -> tuple[list[Finding], Counter[tuple[str, str]]]:
    """The findings, by action and then most items first, and how many errata of each kind and reason
    ask for nothing."""
    findings: dict[tuple[str, Cause], Finding] = {}
    nothing: Counter[tuple[str, str]] = Counter()
    for row in rows(
        db,
        """select b.id brand_id, b.name brand, f.name filament, e.url, e.quote, e.reason, e.kind
           from errata e join filaments f on f.id = e.filament_id join brands b on b.id = f.brand_id
           order by b.id, f.name, f.id, e.position""",
    ):
        reason = reason_of(row)
        cause = cause_of(str(row["kind"]), reason, row["quote"])
        if cause is None:
            nothing[(_reason_pattern(reason), str(row["kind"]))] += 1
            continue
        finding = findings.setdefault((row["brand_id"], cause), Finding(row["brand_id"], row["brand"], cause))
        item = finding.items.setdefault((row["url"], reason, row["quote"]), Item(row["url"], reason, row["quote"]))
        if row["filament"] not in item.filaments:
            item.filaments.append(row["filament"])
    order = list(ACTIONS)
    return (
        sorted(findings.values(), key=lambda each: (order.index(each.cause.action), -len(each.items), each.key)),
        nothing,
    )


def _item(item: Item, reason: bool) -> str:
    quote = f": {_escape(item.quote)}" if item.quote else ""
    why = f" ({_escape(item.reason)})" if reason else ""
    return f"- [ ] {_escape(', '.join(item.filaments))}{quote}{why} {_link(item.url)}"


def body(finding: Finding) -> list[str]:
    """What the finding lists, one line for each item, and why: once when it is the same for all."""
    items = list(finding.items.values())
    shared = len({item.reason for item in items}) == 1
    lines = [f"Why: {_escape(items[0].reason)}", ""] if shared else []
    lines += [_item(item, reason=not shared) for item in items[:MOST_ITEMS]]
    more = len(items) - MOST_ITEMS
    return lines + ([f"- and {more} more"] if more > 0 else [])


def report(findings: list[Finding], nothing: Counter[tuple[str, str]]) -> str:
    """The report, in Markdown."""
    due = [finding for finding in findings if finding.due]
    few = [finding for finding in findings if not finding.due]
    lines = ["# Errata to act on", "", f"{len(due)} findings. No issue was opened."]
    for action, name in ACTIONS.items():
        of_action = [finding for finding in due if finding.cause.action == action]
        lines += ["", f"## {name} ({len(of_action)})"]
        for finding in of_action:
            lines += ["", f"<details><summary>{_html(finding.title)} ({len(finding.items)})</summary>", ""]
            lines += [f"`{finding.key}`", "", *body(finding), "", "</details>"]
    lines += ["", f"## Fewer than {FEWEST_ROWS} rows, so not yet worth a reader's change ({len(few)})", ""]
    lines += [f"- {_escape(finding.title)} ({len(finding.items)})" for finding in few]
    unknown = sum(count for (reason, _), count in nothing.items() if reason == NOT_KNOWN)
    lines += ["", f"## Cause not known yet ({unknown})", "", f"Each was {NOT_KNOWN}."]
    lines += [
        "",
        f"## Held back on purpose ({nothing.total() - unknown})",
        "",
        "| Why | Kind | Errata |",
        "|---|---|---:|",
    ]
    lines += [
        f"| {_escape(reason)} | `{kind}` | {count} |"
        for (reason, kind), count in sorted(nothing.items(), key=lambda each: (-each[1], each[0]))
        if reason != NOT_KNOWN
    ]
    return "\n".join(lines) + "\n"


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-triage", description=__doc__.split("\n\n")[0])
    parser.add_argument("--catalog", default=PATH, help="the catalog to read (default catalog.db)")
    parser.add_argument("--out", type=Path, help="the file to write the report to (default: print it)")
    args = parser.parse_args()
    with read_committed(args.catalog) as committed:
        made = report(*triage(committed.db))
    if args.out is None:
        sys.stdout.write(made)
    else:
        args.out.write_text(made, encoding="utf-8")


if __name__ == "__main__":
    main()
