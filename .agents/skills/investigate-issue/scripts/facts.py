"""What the catalog holds about an errata issue, and what a sheet or a maker's page says, to investigate it.

    uv run python .agents/skills/investigate-issue/scripts/facts.py issue <number> [--repo OWNER/REPO]
    uv run python .agents/skills/investigate-issue/scripts/facts.py page <url> [--for FILAMENT_ID]

``issue`` lists, for each item of an issue catalog-triage opened, the filaments it names: what is
published for each and from which source, how its sheet stood when last checked, what was decided of
it, and the maker's other filaments, in case the same problem is theirs. ``page`` prints the words of
a sheet or page, as fetched now, with ``--for`` what its maker's reader would take from it for that
filament, were the sheet decided to be its. It reads catalog.db's HEAD commit, GitHub and the page,
and changes none of them.
"""

from catalog.storage.dolt import PATH, Connection, read_committed, rows  # isort: skip  (loads DoltLite first)

import argparse
import datetime
import html
import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from catalog.datasheets.decisions import decided
from catalog.datasheets.page import is_page
from catalog.datasheets.pdf import fetch_sheet, fingerprint, text_of
from catalog.datasheets.readers import READERS
from catalog.datasheets.record import DatasheetRecord
from catalog.datasheets.sheet import read_fetched
from catalog.datasheets.targets import Target, decisions_for
from catalog.triage import Finding, Item, _digest, triage
from catalog.triage_issues import Issue, issue_of
from catalog.triage_look import page_of

REPO = "burdick-dev/prism3d-filament-catalog"
#: What is shown of a filament, by the name its source is kept under.
SETTINGS = {
    "density": ("density",),
    "nozzle": ("nozzle_min", "nozzle_max"),
    "bed": ("bed_min", "bed_max"),
    "chamber": ("chamber_min", "chamber_max"),
    "drying": ("drying_temp", "drying_hours"),
    "fan": ("fan_min", "fan_max"),
    "print_speed": ("print_speed_min", "print_speed_max"),
    "max_flow": ("max_flow",),
    "min_nozzle": ("min_nozzle",),
}


_listed_item = re.compile(r"<!-- item ([0-9a-f]+)")
#: Where a page's words break into lines.
_breaks = re.compile(r"(?i)<(?:br|/?(?:p|div|li|tr|h\d|section|table|ul|ol))\b[^>]*>")
_linked_sheet = re.compile(r"""(?i)<a\b[^>]*\bhref=["']([^"']+\.pdf[^"']*)["'][^>]*>""")


#: How long a line is that is left out when a page repeats it.
SENTENCE = 60


def github_issue(repo: str, number: int) -> dict[str, Any]:
    """An issue as GitHub gives it."""
    asked = ["gh", "api", f"repos/{repo}/issues/{number}"]
    given: dict[str, Any] = json.loads(subprocess.run(asked, check=True, stdout=subprocess.PIPE, text=True).stdout)
    return given


def settings(filament: dict[str, Any]) -> str:
    """What is published of a filament's settings, each with the source it came from."""
    sources = json.loads(filament["sources"] or "{}")
    shown = []
    for name, columns in SETTINGS.items():
        values = ["?" if filament[column] is None else f"{filament[column]:g}" for column in columns]
        if any(value != "?" for value in values):
            shown.append(f"{name} {'/'.join(values)} ({sources.get(name, 'no source')})")
    return "; ".join(shown) or "none"


def filament_facts(db: Connection, filament_id: str) -> Iterator[str]:
    """One filament: what is published, how its sheet stood, and what was decided of it."""
    filament = rows(
        db, "select f.*, b.name brand from filaments f join brands b on b.id = f.brand_id where f.id = ?", filament_id
    )[0]
    gone = "; DISCONTINUED" if filament["discontinued"] else ""
    yield f"  {filament['name']} ({filament['material']}, {filament_id}{gone})"
    yield f"    published settings: {settings(filament)}"
    yield f"    published results: {_results(db, filament_id)}"
    yield f"    sheet linked: {filament['data_sheet_url']}"
    for check in rows(db, "select * from sheet_checks where filament_id = ?", filament_id):
        state = check["held_back"] or check["failure"] or "read"
        yield f"    checked {check['checked_at']}: {state} <{check['url']}>"
    for sold in rows(
        db,
        """select l.store, min(l.url) url from store_links l join colors c on c.id = l.color_id
           where c.filament_id = ? group by l.store order by l.store""",
        filament_id,
    ):
        yield f"    sold at {sold['store']}: <{sold['url']}>"
    for made in decisions_for(filament["brand"]):
        if made["filament"] == filament_id:
            yield f"    decided covers={made['covers']} for sha256 {made['sha256']}: {made['why']}"


def _results(db: Connection, filament_id: str) -> str:
    """How many results are published of a filament from each source, and the sheet it was last read from."""
    counts = rows(db, "select source, count(*) n from measurements where filament_id = ? group by source", filament_id)
    read = rows(db, "select url from sheet_reads where filament_id = ?", filament_id)
    said = ", ".join(f"{count['n']} ({count['source']})" for count in counts) or "none"
    return f"{said}; record read from {read[0]['url']}" if read else f"{said}; no record of a sheet"


def item_facts(db: Connection, finding: Finding, item: Item, listed: frozenset[str]) -> Iterator[str]:
    """One item the triage finds now, its filaments, and who else links its sheet."""
    new = "" if finding.ids(item) & listed else " (NOT ON THE ISSUE YET)"
    yield f"\nITEM {item.id}{new}: {item.reason} <{item.url}>"
    if item.quote:
        yield f"  the sheet's row: {item.quote}"
    for filament_id in item.filament_ids:
        yield from filament_facts(db, filament_id)
    others = ", ".join(_sharing(db, item)) or "none"
    yield f"  others linking this file: {others}"


def _sharing(db: Connection, item: Item) -> list[str]:
    """The other filaments whose sheet has the item's file name: a maker may serve one file from two addresses."""
    linked = rows(
        db,
        """select b.name brand, f.id, f.name, f.data_sheet_url from filaments f join brands b on b.id = f.brand_id
           where f.data_sheet_url is not null order by b.name, f.name""",
    )
    file = _file(item.url)
    return [
        f"{each['brand']} {each['name']}"
        for each in linked
        if file and _file(each["data_sheet_url"]) == file and each["id"] not in item.filament_ids
    ]


def _file(url: str) -> str:
    return PurePosixPath(urlsplit(url).path).name


def maker_facts(db: Connection, brand_id: str) -> Iterator[str]:
    """Every filament of the maker and how its sheet stands: where the same problem may be."""
    found = rows(
        db,
        """select f.*, s.held_back, s.failure, r.filament_id has_record,
                  (select count(*) from measurements m where m.filament_id = f.id) results
           from filaments f left join sheet_reads r on r.filament_id = f.id
           left join sheet_checks s on s.filament_id = f.id where f.brand_id = ? order by f.name""",
        brand_id,
    )
    yield f"\nTHE MAKER'S FILAMENTS ({len({each['id'] for each in found})})"
    for each in found:
        state = each["held_back"] or each["failure"] or ("read" if each["has_record"] else "not read")
        yield f"  {each['name']} ({each['material']}, {each['id']}): {state} <{each['data_sheet_url'] or 'no sheet'}>"
        yield f"    {settings(each)}; {each['results']} results"


def issue_facts(db: Connection, issue: Issue) -> Iterator[str]:
    """What an issue lists, as the catalog has it now."""
    yield f"#{issue.number} {issue.title} ({'open' if issue.open else f'closed as {issue.closed_as}'})"
    finding = next((each for each in triage(db)[0] if each.key == issue.key), None)
    if finding is not None:
        for item in finding.items.values():
            yield from item_facts(db, finding, item, issue.ids)
    now = {each for item in finding.items.values() for each in finding.ids(item)} if finding is not None else set()
    yield from settled_facts(db, issue, issue.ids - now)
    yield from maker_facts(db, _brand_of(issue))


def settled_facts(db: Connection, issue: Issue, gone: frozenset[str]) -> Iterator[str]:
    """What an issue lists that the errata no longer have, with what became of each filament that can be named."""
    if not gone:
        return
    yield f"\nNO LONGER IN THE ERRATA: {len(gone)} of the {len(issue.ids)} the issue lists"
    listed = _listed_item.findall(issue.text)
    for each in rows(db, "select id from filaments where brand_id = ? order by name", _brand_of(issue)):
        # A link is listed for each filament that has it (catalog.triage.Finding.ids).
        if any(_digest(item, each["id"]) in gone for item in listed):
            yield from filament_facts(db, each["id"])
    yield from (f"  item {item}, by its row" for item in listed if item in gone)


def _brand_of(issue: Issue) -> str:
    return issue.key.rsplit("/", maxsplit=1)[-1]


def page_facts(url: str, data: bytes) -> Iterator[str]:
    """The words of a sheet, or of a web page with the data sheets it links."""
    yield f"sha256 {fingerprint(data)}"
    if not is_page(data):
        yield text_of(data)
        return
    page = page_of(url, data)
    yield f"a web page titled: {page.title}"
    for sheet, words in page.sheets.items():
        yield f"links a sheet: {words} <{sheet}>"
    yield from page_lines(data.decode("utf-8", "replace"))


def page_lines(page: str) -> Iterator[str]:
    """The words a page shows, line by line, each sheet's address by its link: from its main part when it
    marks one, else from its first heading, since a store's menus come before it."""
    page = re.sub(r"(?is)<(script|style|noscript|svg|template|nav|footer|select)\b.*?</\1>", " ", page)
    shown = re.search(r"(?is)<main\b.*?</main>", page) or re.search(r"(?is)<h1\b.*", page)
    page = _linked_sheet.sub(r" [\1] ", " ".join((shown[0] if shown else page).split()))
    page = re.sub(r"<[^>]*>", " ", _breaks.sub("\n", page))
    said: set[str] = set()
    for each in page.split("\n"):
        line = " ".join(html.unescape(each).split())
        # Only a sentence said again is left out: a table's repeated number or unit is part of it.
        if line and line not in said:
            yield line
        if len(line) > SENTENCE:
            said.add(line)


def reading(record: DatasheetRecord) -> Iterator[str]:
    """What a sheet's record holds: its settings, its results and what was held back, each with the sheet's row."""
    given: dict[str, Any] = {**record}
    for name in ("made_of", "specimen", *SETTINGS):
        if given.get(name) is not None:
            yield f"  {name}: {json.dumps(given[name], ensure_ascii=False)}"
    for result in given["measurements"]:
        made = result.get("made") or "as the sheet's pieces were"
        yield f"  {result['property']} {result['value']} {result['unit']} ({made}): {result['source_quote']}"
    for each in given.get("held_back", []):
        yield f"  HELD BACK: {json.dumps(each, ensure_ascii=False)}"


def would_read(db: Connection, filament_id: str, url: str, data: bytes) -> Iterator[str]:
    """What the maker's reader would take from a sheet for a filament, were it decided to be its."""
    filament = rows(
        db, "select f.*, b.name brand from filaments f join brands b on b.id = f.brand_id where f.id = ?", filament_id
    )[0]
    brand, sha256 = filament["brand"], fingerprint(data)
    yield f"\nIF IT WERE DECIDED TO COVER {brand} {filament['name']}"
    if (reader := READERS.get(brand)) is None:
        yield f"no reader for {brand}"
        return
    if (
        made := decided([each for each in decisions_for(brand) if each["filament"] == filament_id], sha256)
    ) is not None:
        yield f"(already decided: covers={made['covers']})"
    target = Target(
        filament_id,
        brand,
        filament["name"],
        filament["material"],
        url,
        decisions=(
            {
                "filament": filament_id,
                "name": filament["name"],
                "url": url,
                "sha256": sha256,
                "covers": True,
                "why": "to see what it gives",
                "evidence": [],
            },
        ),
    )
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    # Without the database's own results, whose disagreement with the sheet's a collect would hold back.
    record = read_fetched(target, reader, None, today, data)
    yield from [record] if isinstance(record, str) else reading(record)
    yield f"published now: {settings(filament)}"
    yield "Not compared with the Open Filament Database's own results, as a collect does."


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--catalog", default=PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    of_issue = commands.add_parser("issue")
    of_issue.add_argument("number", type=int)
    of_issue.add_argument("--repo", default=REPO)
    of_page = commands.add_parser("page")
    of_page.add_argument("url")
    of_page.add_argument("--for", dest="filament")
    given = parser.parse_args()
    if given.command == "issue":
        issue = issue_of(github_issue(given.repo, given.number))
        if issue is None:
            sys.exit(f"#{given.number} is not an issue catalog-triage opened: investigate it from its own text")
        with read_committed(given.catalog) as catalog:
            print("\n".join(issue_facts(catalog.db, issue)))
        return
    data = fetch_sheet(given.url)
    if isinstance(data, str):
        sys.exit(f"not fetched: {data}")
    print("\n".join(page_facts(given.url, data)))
    if given.filament:
        with read_committed(given.catalog) as catalog:
            print("\n".join(would_read(catalog.db, given.filament, given.url, data)))


if __name__ == "__main__":
    main()
