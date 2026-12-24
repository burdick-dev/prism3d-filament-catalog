"""Sorts the errata into the few things a person could act on, and reports them.

    catalog-triage [--catalog catalog.db] [--out report.md] [--issues OWNER/REPO [--look] [--dry-run]]

Fixed rules, over catalog.db's HEAD commit: an erratum asks for a link to be checked, a reader to be
improved or a suspect value to be reviewed, or is held back on purpose and asks for nothing. What is
left is one finding for each maker and cause, under a key that stays the same from run to run
whatever is in it. The report lists each finding, and counts what asks for nothing by reason, so a
reason sorted wrongly shows. With ``--issues`` each finding also keeps one issue of that repository
(catalog.triage_issues); without it, nothing is changed. With ``--look``, what the makers' own pages
say of each link to check is put under it (catalog.triage_look), and what a local model makes of it
where the environment gives one (catalog.triage_model).
"""

from catalog.storage.dolt import PATH, Connection, read_committed, rows  # isort: skip  (loads DoltLite first)

import argparse
import hashlib
import re
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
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
#: The longest a sheet's words are quoted.
MOST_QUOTED = 300


@dataclass(frozen=True)
class Cause:
    """Why something was held back, as a finding is keyed and titled by it."""

    action: str
    slug: str
    title: str
    #: What it was titled before, so an issue still titled so is renamed.
    formerly: str | None = None


WRONG_SHEET = Cause(
    "link", "wrong-sheet", "sheet titles do not match", formerly="linked sheets are for another product"
)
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

#: A unit the row reader does not take is reader work only when it converts to the catalog's:
#: kg·cm/cm and cm³/10 min measure something else.
CONVERTIBLE = Cause("reader", "psi", "results in psi")
_psi = re.compile(r"\bk?psi\b", re.IGNORECASE)

#: What a value held back before its cause was kept starts with; its cause is found from its quote.
_BEFORE_CAUSES = "not one result: "
#: The shared row reader takes such a value's quote, which does not say its maker's reader would.
NOT_KNOWN = "held back before its cause was kept, and not known until its sheet is read again"
#: How :data:`catalog.datasheets.rows.UNREAD_UNIT` starts, whatever units it goes on to name.
_UNREAD_UNIT = "its unit is one the row reader does not take"
#: A result held back before the catalog kept J/m too: nothing to act on, as its sheet's next check reads it.
_other_unit = re.compile(r"izod_\w+ should be in kJ/m2, not J/m")
#: What a whole sheet's reason ends with when its filament keeps a record (catalog.storage.sheet_errata).
_kept = re.compile(r"; the values read from \S+ on \S+ are kept$")


_upload = re.compile(r"(?<=[?&])v=\d+&?")


@dataclass
class Item:
    """One thing a finding lists: a sheet, or a value of one, however many filaments link it."""

    url: str
    reason: str
    quote: str | None
    filaments: list[str] = field(default_factory=list)
    filament_ids: list[str] = field(default_factory=list)
    #: The day its sheet was last checked.
    checked: str = ""

    @property
    def id(self) -> str:
        """What the item is known by from run to run: a sheet's upload, Shopify's ``?v=``, is no part of it."""
        return _digest(_upload.sub("", self.url), self.reason, self.quote or "")


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:10]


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
        """Whether it is worth acting on (:meth:`enough`)."""
        return self.enough(len(self.items))

    def enough(self, items: int) -> bool:
        """Whether ``items`` of its items are worth acting on: a few rows of one cause are not, and
        any number of anything else is."""
        of_rows = self.cause == CONVERTIBLE or self.cause in _ROWS.values()
        return items >= FEWEST_ROWS if of_rows else items > 0

    def ids(self, item: Item) -> set[str]:
        """What ``item`` is settled by: a link, for each filament that has it, as another filament's
        may be wrong where one's is right; a value or a row, however many filaments share its sheet."""
        if self.cause.action != "link":
            return {item.id}
        return {_digest(item.id, filament) for filament in item.filament_ids}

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
    if reason.startswith(_UNREAD_UNIT):
        return CONVERTIBLE if _psi.search(quote or "") else None
    return _ROWS.get(reason)


def triage(db: Connection) -> tuple[list[Finding], Counter[tuple[str, str]]]:
    """The findings, by action and then most items first, and how many errata of each kind and reason
    ask for nothing."""
    findings: dict[tuple[str, Cause], Finding] = {}
    nothing: Counter[tuple[str, str]] = Counter()
    for row in rows(
        db,
        """select b.id brand_id, b.name brand, f.id filament_id, f.name filament, e.url, e.quote, e.reason, e.kind,
                  s.checked_at checked
           from errata e join filaments f on f.id = e.filament_id join brands b on b.id = f.brand_id
           left join sheet_checks s on s.filament_id = e.filament_id and s.url = e.url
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
        if row["filament_id"] not in item.filament_ids:
            item.filament_ids.append(row["filament_id"])
        item.checked = max(item.checked, row["checked"] or "")
    order = list(ACTIONS)
    return (
        sorted(findings.values(), key=lambda each: (order.index(each.cause.action), -len(each.items), each.key)),
        nothing,
    )


def plain(text: str) -> str:
    """Text as Markdown that shows it as it is, and that GitHub takes for no mention of a person or an
    issue: a sheet may well say "HDT @0.45 MPa"."""
    return re.sub(r"[@#]", r"\g<0><!-- -->", _escape(text))


def code(text: str) -> str:
    """A sheet's own words, as code, where GitHub looks for no mention either."""
    text = re.sub(r"\s+", " ", text).strip()
    text = text if len(text) <= MOST_QUOTED else text[: MOST_QUOTED - 1] + "…"
    fence = "`" * (max((len(run) for run in re.findall("`+", text)), default=0) + 1)
    return f"{fence}{text}{fence}" if fence == "`" else f"{fence} {text} {fence}"


def line(item: Item, reason: bool = True) -> str:
    """One item, and why it is held back when ``reason`` is set."""
    quote = f": {code(item.quote)}" if item.quote else ""
    why = f" ({plain(item.reason)})" if reason else ""
    return f"{plain(', '.join(item.filaments))}{quote}{why} {_link(item.url)}"


@dataclass(frozen=True)
class Context:
    """What was found out of an item (catalog.triage_look), a line of Markdown each, and on which day."""

    looked: str
    lines: tuple[str, ...] = ()
    #: Whether the local model was asked too (catalog.triage_model).
    asked: bool = False


#: When nothing was looked up.
NO_CONTEXTS: Mapping[str, Context] = MappingProxyType({})


def body(
    items: list[Item],
    ticked: frozenset[str] = frozenset(),
    marked: bool = False,
    contexts: Mapping[str, Context] = NO_CONTEXTS,
) -> list[str]:
    """What a finding lists, one line for each item, and why: once when it is the same for all. An item
    whose id is ``ticked`` is, and what ``contexts`` has of it, by its id, is under it; each line carries
    its item's id and the day it was looked up, unseen, when ``marked`` is set."""
    shared = len({item.reason for item in items}) == 1
    lines = [f"Why: {plain(items[0].reason)}", ""] if shared else []
    for item in items[:MOST_ITEMS]:
        context = contexts.get(item.id)
        looked = "" if context is None else f" looked {context.looked}{' asked' * context.asked}"
        mark = f" <!-- item {item.id}{looked} -->" if marked else ""
        lines.append(f"- [{'x' if item.id in ticked else ' '}] {line(item, reason=not shared)}{mark}")
        lines += [] if context is None else [f"  - {each}" for each in context.lines]
    more = len(items) - MOST_ITEMS
    return lines + ([f"- and {more} more"] if more > 0 else [])


def report(
    findings: list[Finding],
    nothing: Counter[tuple[str, str]],
    issues: list[str] | None = None,
    contexts: Mapping[str, Context] = NO_CONTEXTS,
) -> str:
    """The report, in Markdown, with what was done to ``issues``, if any were kept, and ``contexts``."""
    due = [finding for finding in findings if finding.due]
    few = [finding for finding in findings if not finding.due]
    lines = ["# Errata to act on", "", f"{len(due)} findings."]
    if issues is not None:
        lines += ["", f"## Issues ({len(issues)} changed)", "", *(f"- {plain(each)}" for each in issues)]
    for action in ACTIONS:
        lines += _to_act_on(action, [finding for finding in due if finding.cause.action == action], contexts)
    lines += ["", f"## Fewer than {FEWEST_ROWS} rows, so not yet worth a reader's change ({len(few)})", ""]
    lines += [f"- {_escape(finding.title)} ({len(finding.items)})" for finding in few]
    return "\n".join(lines + _held_back(nothing)) + "\n"


def _to_act_on(action: str, findings: list[Finding], contexts: Mapping[str, Context]) -> list[str]:
    """The report's section of the findings that ask for one action."""
    lines = ["", f"## {ACTIONS[action]} ({len(findings)})"]
    for finding in findings:
        lines += ["", f"<details><summary>{_html(finding.title)} ({len(finding.items)})</summary>", ""]
        lines += [f"`{finding.key}`", "", *body(list(finding.items.values()), contexts=contexts), "", "</details>"]
    return lines


def _held_back(nothing: Counter[tuple[str, str]]) -> list[str]:
    """The report's sections of what asks for nothing: what is not known yet, and each reason's count."""
    known = Counter({key: count for key, count in nothing.items() if key[0] != NOT_KNOWN})
    unknown = nothing.total() - known.total()
    lines = ["", f"## Cause not known yet ({unknown})", "", f"Each was {NOT_KNOWN}."]
    lines += ["", f"## Held back on purpose ({known.total()})", "", "| Why | Kind | Errata |", "|---|---|---:|"]
    by_count = sorted(known.items(), key=lambda each: (-each[1], each[0]))
    return lines + [f"| {_escape(reason)} | `{kind}` | {count} |" for (reason, kind), count in by_count]


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> None:
    parser = argparse.ArgumentParser(prog="catalog-triage", description=__doc__.split("\n\n")[0])
    parser.add_argument("--catalog", default=PATH, help="the catalog to read (default catalog.db)")
    parser.add_argument("--out", type=Path, help="the file to write the report to (default: print it)")
    parser.add_argument("--issues", metavar="OWNER/REPO", help="keep an issue of this repository for each finding")
    parser.add_argument("--look", action="store_true", help="look on the makers' pages for what the issues ask")
    parser.add_argument("--dry-run", action="store_true", help="say what --issues would do, and do none of it")
    args = parser.parse_args()
    # Imported here, as they take the findings from this module.
    from catalog import triage_issues, triage_look, triage_model  # noqa: PLC0415

    changed, contexts = None, NO_CONTEXTS
    with read_committed(args.catalog) as committed:
        findings, nothing = triage(committed.db)
        if args.issues:
            look = triage_look.Look(committed.db, ask=triage_model.LocalModel.of()) if args.look else None
            changed, contexts = triage_issues.keep(findings, args.issues, args.dry_run, look=look)
    made = report(findings, nothing, changed, contexts)
    if args.out is None:
        sys.stdout.write(made)
    else:
        args.out.write_text(made, encoding="utf-8")


if __name__ == "__main__":
    main()
