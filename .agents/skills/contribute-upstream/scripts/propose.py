"""Prepares the next makers' pull requests to the Open Filament Database, for the weekly upstream workflow.

Run it in a checkout of the database's own ``main``, in that checkout's environment:

    uv run python <this file> <records.json> <pulls.json> <folder> <most>

``records.json`` is what catalog-gather wrote, and ``pulls.json`` the operator's pull requests there, of
any state (``gh pr list --json files,title``). The first makers with something clear to send are taken
(``clear``), ``most`` at most, of the filaments no earlier pull request of ours sent values for: what a
person left out of one stays out. Their files are changed in the checkout, and ``folder`` gets a folder for
each, ``01`` onward, with:

- ``title`` and ``body.md``, of the pull request, and ``maker``, for its branch;
- ``files``, the changed files that are its own, one a line;
- ``held.md``, what a person should look at before it is sent, when there is any.

It writes nothing there when no maker has anything clear to send. It opens nothing itself.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

from prepare import Database, Unread, fill, written  # type: ignore[import-not-found]

TEMPLATE = Path(".github/PULL_REQUEST_TEMPLATE/data-addition.md")
#: The terms the operator accepted, for every pull request this sends. Of any other version the box is left empty.
TERMS = "docs/contribution-terms/v1.0.md)"
#: What the template asks that is done here, or by the workflow before the pull request is opened.
DONE = (
    "Updating existing data",
    "Ran `python -m ofd validate --folder-names`",
    "Ran `python -m ofd validate --json-files`",
    "Ran `python -m ofd validate --store-ids`",
    "All validation checks pass",
    "Used proper folder structure",
    "Used correct JSON schema format",
    "Technical specifications verified from official sources",
    "Data sheets/safety sheets linked where available",
)
CHANGED = "**What's being added/changed:**\n"
NOTES = "**Additional Notes:**"
#: The longest text GitHub takes is 65536 characters.
MOST = 60000


def sent_before(pulls: list[dict[str, Any]]) -> set[str]:
    """The files our earlier pull requests sent values for; one that only changed links sent none."""
    return {file["path"] for pull in pulls if " values from " in pull["title"] for file in pull["files"]}


def claimed(root: Path) -> set[str]:
    """The brands whose own people sign off a change to them, which a person sends."""
    claims = json.loads((root / "ofd/brand_claims.json").read_text(encoding="utf-8"))["claims"]
    return set(claims)


def ticked(template: str, item: str) -> str:
    """The template with ``item`` ticked, which it must have."""
    found, count = re.subn(rf"^- \[ \] {re.escape(item)}", f"- [x] {item}", template, count=1, flags=re.MULTILINE)
    if count != 1:
        raise SystemExit(f"the database's template has no line {item!r} now: read it, and bring this script up to date")
    return found


def body(template: str, maker: str, done: list[dict[str, Any]]) -> str:
    """The database's own template, filled in."""
    for item in DONE:
        template = ticked(template, item)
    terms = next((line for line in template.splitlines() if "I agree to the [contribution terms]" in line), "")
    if TERMS in terms:
        template = template.replace(terms, terms.replace("- [ ]", "- [x]", 1))
    for anchor in (CHANGED, NOTES):
        if template.count(anchor) != 1:
            raise SystemExit(f"the database's template has no {anchor.strip()} now: bring this script up to date")
    said = (
        f"Adds values from {maker}'s own technical data sheets. Only empty fields are filled; no existing value"
        " changes. Each sheet is the file the entry already links as `data_sheet_url`, and each value is copied"
        " from it in the sheet's own unit."
    )
    rows = [f'- {each["name"]}, `{name}`: "{words}"' for each in done for name, words in each.get("words", {}).items()]
    words = ["", "<details><summary>The sheets' words for each setting</summary>", "", *rows, "", "</details>"]
    notes = (
        " Prepared by a script that sends only values with a plain row or label of their own on the sheet."
        " Values it was unsure of are left out."
    )

    def filled(more: list[str]) -> str:
        text = template.replace(CHANGED, "\n".join([CHANGED, said, "", written(done).rstrip(), *more, ""]))
        return text.replace(NOTES, NOTES + notes)

    whole = filled(words if rows else [])
    return whole if len(whole) <= MOST else filled([])


def held(maker: str, done: list[dict[str, Any]]) -> str | None:
    """What a person should look at, or ``None``."""
    lines = []
    for each in done:
        if each["held"]:
            lines += ["", f"**{each['name']}**, <{each['sheet']}>", ""]
            for name, value, why, quote in each["held"]:
                row = " ".join(quote.replace("`", "'").split())
                lines.append(
                    f"- `{name}` {value}: {why}" + ("" if why.endswith("?") else ".") + (f" `{row}`" if row else "")
                )
    if not lines:
        return None
    text = "\n".join(
        [
            f"These values of {maker}'s sheets are not in the Open Filament Database, and were not sent to it: a script"
            " could not tell for sure that they are right. Check them against the sheets, and ask for those that are"
            " to be sent. Close this as **not planned** to leave them out.",
            *lines,
        ]
    )
    return text if len(text) <= MOST else text[:MOST].rsplit("\n", 1)[0] + "\n\nAnd more."


def propose(
    database: Database, records: list[dict[str, Any]], before: set[str], most: int
) -> list[tuple[str, list[dict[str, Any]]]]:
    """The next makers with something clear to send, and what was filled for each one's filaments."""
    signed = claimed(database.root)
    makers: dict[str, list[dict[str, Any]]] = {}
    for record in sorted(records, key=lambda each: (each["brand"].casefold(), each["name"].casefold())):
        path = database.paths.get(record["filament"])
        if path and path not in before and path.split("/")[1] not in signed and (database.root / path).is_file():
            makers.setdefault(record["brand"], []).append(record)
    read, found = 0, []
    for maker, theirs in makers.items():
        if len(found) == most:
            break
        done = []
        for record in theirs:
            try:
                done.append(fill(database, record, clear_only=True))
            except Unread as error:  # it waits for another week
                print(f"{maker} {record['name']}: passed over: {error}")
        read += len(done)
        count = sum(len(each["added"]) + len(each["entries"]) for each in done)
        print(f"{maker}: {count} values clear, {sum(len(each['held']) for each in done)} held", flush=True)
        if count:
            found.append((maker, done))
    if makers and most and not read:
        raise SystemExit("no sheet could be read: this is no quiet week")
    return found


def main() -> None:
    records, pulls, folder = (Path(each) for each in sys.argv[1:4])
    most = int(sys.argv[4])
    before = sent_before(json.loads(pulls.read_text(encoding="utf-8")))
    given = json.loads(records.read_text(encoding="utf-8"))["records"]
    found = propose(Database(Path.cwd()), given, before, most)
    if not found:
        print("no maker has anything clear to send")
        return
    template = TEMPLATE.read_text(encoding="utf-8")
    for number, (maker, done) in enumerate(found, start=1):
        own = folder / f"{number:02}"
        own.mkdir(parents=True)
        out = {
            "maker": maker,
            "title": f"Add {maker} values from its data sheets",
            "body.md": body(template, maker, done),
            "files": "".join(f"{each['path']}\n" for each in done if each["added"] or each["entries"]),
            "held.md": held(maker, done),
        }
        for name, text in out.items():
            if text is not None:
                (own / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
