"""Fills what the Open Filament Database lacks of one maker from its data sheets, in a checkout of it.

Run it in that checkout's own environment, whose schema and checks it uses:

    uv run catalog-gather <scratch>/records.json                          # here
    cd <checkout of the database>
    uv run python <this file> <scratch>/records.json "<maker>" <scratch>/report

It fills empty fields and never changes a value the database has: where the two differ, the report says
so. The report is written as ``report.json`` and ``report.md``, whose tables go in the pull request.
"""

import argparse
import gzip
import json
import urllib.request
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from clear import above_most, annealed_as, conditioned, laid, settings_words, unclear_entry  # type: ignore[import-not-found]
from entries import Sheet, entries_of, settings_of  # type: ignore[import-not-found]
from ofd.enrich.verify import Fetcher, normalize, pdf_text  # type: ignore[import-not-found]
from ofd.review.sustainability import verify_sourced  # type: ignore[import-not-found]

SNAPSHOT = "https://api.openfilamentdatabase.org/json/all.json.gz"
#: How the catalog's own collect names itself (catalog.web).
AGENT = {"User-Agent": "prism3d-filament-catalog (+https://github.com/burdick-dev/prism3d-filament-catalog)"}


class Unread(Exception):
    """A sheet that could not be had, or not be read, now."""


class Database:
    """The checkout, and where each filament of the published snapshot is in it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        filament, mechanical = (
            json.loads((root / f"schemas/{name}_schema.json").read_text(encoding="utf-8"))
            for name in ("filament", "mechanical")
        )
        self.fields: dict[str, Any] = filament["properties"]
        self.entry = list(mechanical["items"]["properties"])
        with urllib.request.urlopen(urllib.request.Request(SNAPSHOT, headers=AGENT)) as answer:
            snapshot = json.loads(gzip.decompress(answer.read()))
        brands = {brand["id"]: brand["slug"] for brand in snapshot["brands"]}
        self.paths = {
            each["id"]: f"data/{brands[each['brand_id']]}/{each['material']}/{each['slug']}/filament.json"
            for each in snapshot["filaments"]
        }
        self.fetcher = Fetcher()

    def sheet(self, record: dict[str, Any], linked: str | None) -> Sheet:
        """The record's sheet, at the address the database links it from when that is the same file."""
        url = record["sheet"]["url"]
        if linked and _file(linked) == _file(url):
            url = linked
        page = self.fetcher.get(url)  # says what went wrong, and raises nothing
        if not page.ok:
            raise Unread(f"{url}: {page.error}")
        data = self.fetcher.download(url).data
        text = pdf_text(data) if data[:4] == b"%PDF" else page.text
        return Sheet(url, record["sheet"]["retrieved"], text, normalize)

    def wrong(self, entry: dict[str, Any]) -> list[str]:
        """What the database's review finds wrong with an entry."""
        errors: list[str] = verify_sourced("mechanical", entry, self.fetcher, None)[0]
        return errors


def _file(url: str) -> str:
    return PurePosixPath(urlsplit(url).path).name


def _hold(done: dict[str, Any], sheet: Sheet, has: dict[str, Any]) -> None:
    """Moves what is not clear enough to send unread (``clear``) from what is filled to ``held``."""
    if not done["linked"] or _file(done["linked"]) != _file(done["sheet"]):
        why = "read from another sheet than the database links"
        done["held"] += [(name, value, why, "") for name, value in done["added"].items()]
        done["held"] += [(each["property"], each["value"], why, each["source_quote"]) for each in done["entries"]]
        done["added"], done["entries"] = {}, []
        return
    clear, unclear = settings_words(done["added"], sheet.text)
    # One end of a range is not sent beside another's end.
    for name in list(clear):
        other = name.replace("min_", "max_") if name.startswith("min_") else name.replace("max_", "min_")
        if other in done["differs"]:
            unclear[name] = f"the database has another `{other}` than the sheet"
            del clear[name]
    for name, why in above_most(done["added"], has).items():
        unclear[name] = why
        clear.pop(name, None)
    done["held"] += [(name, done["added"][name], why, "") for name, why in unclear.items()]
    done["added"], done["words"] = {name: done["added"][name] for name in clear}, clear
    entries = []
    for each in (laid(entry, sheet.text) for entry in done["entries"]):
        if (why := unclear_entry(each, sheet.text)) is None:
            entries.append(each)
        else:
            done["held"].append((each["property"], each["value"], why, each["source_quote"]))
    done["entries"] = entries


def fill(database: Database, record: dict[str, Any], clear_only: bool = False) -> dict[str, Any]:
    """Fills one filament's file from its record, and says what was filled, left out and differs. With
    ``clear_only``, what a person should look at first is not filled but listed as ``held``."""
    path = database.root / database.paths[record["filament"]]
    raw = path.read_text(encoding="utf-8")
    has = json.loads(raw)
    sheet = database.sheet(record, has.get("data_sheet_url"))
    done: dict[str, Any] = {
        "name": has["name"],
        "path": str(path.relative_to(database.root)),
        "sheet": sheet.url,
        "linked": has.get("data_sheet_url"),
        "added": {},
        "differs": {},
        "left": [],
        "entries": [],
        "held": [],
    }
    for name, value in settings_of(record).items():
        whole = database.fields[name].get("type") == "integer"
        if has.get(name) is not None:
            if float(has[name]) != float(value):
                done["differs"][name] = [has[name], value]
        elif whole and value != int(value):
            done["left"].append((name, "the database takes a whole number", str(value)))
        else:
            done["added"][name] = int(value) if whole else value
    if has.get("mechanical"):
        done["left"].append(("results", "the database has some of this filament: compare them by hand", ""))
    else:
        entries, left = entries_of(record, sheet, database.wrong)
        done["entries"] = [conditioned(entry, sheet.text) for entry in entries]
        done["left"] += left
        if not annealed_as(sheet.text) and any(each.get("made") == "annealed" for each in record["measurements"]):
            done["left"].append(("conditioning", "the pieces were annealed: add how, as the sheet writes it", ""))
    if clear_only:
        _hold(done, sheet, has)
    filled = {**has, **done["added"]}
    if done["entries"]:
        filled["mechanical"] = [{key: each[key] for key in database.entry if key in each} for each in done["entries"]]
    if filled != has:
        filled = {key: filled[key] for key in database.fields if key in filled}
        indent = len(second := raw.split("\n")[1]) - len(second.lstrip())
        path.write_text(json.dumps(filled, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    return done


def written(done: list[dict[str, Any]]) -> str:
    """The report's tables: what was filled, what was left out and why, and what differs."""
    filled = [each for each in done if each["added"] or each["entries"]]
    lines = ["| Filament | Path under `data/` | Settings added | Mechanical entries | Sheet |", "|---|---|---|---|---|"]
    for each in filled:
        settings = ", ".join(f"`{name}` {value}" for name, value in each["added"].items()) or "–"
        folder = each["path"].split("/", 2)[2].rsplit("/", 1)[0]
        lines.append(f"| {each['name']} | `{folder}` | {settings} | {len(each['entries']) or '–'} | {each['sheet']} |")
    settings, entries = (sum(len(each[what]) for each in filled) for what in ("added", "entries"))
    lines += ["", f"{len(filled)} files, {settings} settings, {entries} mechanical entries.", "", "Left out:"]
    why: defaultdict[str, set[str]] = defaultdict(set)
    for each in done:
        for name, reason, _ in each["left"]:
            why[reason].add(name.replace("_", " "))
    lines += [f"- **{', '.join(sorted(names))}**: {reason}." for reason, names in why.items()] or ["- nothing"]
    lines += ["", "Where the database and the sheet differ, not changed:"]
    differs = [
        f"- {each['name']}: `{name}` is {theirs} in the database, {ours} on the sheet."
        for each in done
        for name, (theirs, ours) in each["differs"].items()
    ]
    lines += differs or ["- nowhere"]
    links = [f"- {each['name']}: links {each['linked']}, read from {each['sheet']}." for each in done if _other(each)]
    return "\n".join([*lines, *(["", "Read from another sheet than the database links:", *links] if links else []), ""])


def _other(done: dict[str, Any]) -> bool:
    return bool(done["linked"] != done["sheet"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("records", type=Path, help="what catalog-gather wrote")
    parser.add_argument("maker", help="the brand's name, as the records have it")
    parser.add_argument("report", type=Path, help="where to write the report, without .json or .md")
    given = parser.parse_args()
    records = [each for each in json.loads(given.records.read_text("utf-8"))["records"] if each["brand"] == given.maker]
    if not records:
        parser.error(f"no records of {given.maker}")
    database = Database(Path.cwd())
    done = []
    for record in records:
        if record["filament"] not in database.paths:
            print(f"not in the database: {record['name']}")
            continue
        try:
            done.append(fill(database, record))
        except Unread as error:
            print(f"{record['name']}: passed over: {error}")
            continue
        print(f"{record['name']}: {len(done[-1]['added'])} settings, {len(done[-1]['entries'])} entries")
    given.report.with_suffix(".json").write_text(json.dumps(done, indent=1, ensure_ascii=False), encoding="utf-8")
    given.report.with_suffix(".md").write_text(written(done), encoding="utf-8")


if __name__ == "__main__":
    main()
