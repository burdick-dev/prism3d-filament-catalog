"""Checks a file of decisions against its sources: that each quote is on its page, and each sheet is still the
one decided on.

    uv run python .agents/skills/record-decision/scripts/evidence.py <file> [<filament id> ...]

It takes decisions/<brand>.json or discontinued.json, and fetches each address once. It changes nothing, and
exits with 1 when something was not found.
"""

import html
import json
import re
import sys
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

from catalog.datasheets.pdf import fetch_sheet, fingerprint, text_of

#: Gives an address's bytes, or why not.
Fetch = Callable[[str], bytes | str]


def words(text: str) -> str:
    """A text as it is compared: its words, however they are spaced, and with plain quotation marks."""
    return " ".join(re.sub("[“”]", '"', re.sub("[‘’]", "'", text)).split())


def text_on(data: bytes) -> str:
    """Every word of a sheet, or of a page: those it shows, then its source, for a file name in a link. A
    store's page may be JSON, whose text is a page's too."""
    if data[:4] == b"%PDF":
        return text_of(data)
    page = data.decode("utf-8", "replace")
    if page.lstrip()[:1] in ("{", "["):
        page = json.dumps(json.loads(page), ensure_ascii=False).replace("\\n", " ").replace('\\"', '"')
    shown = re.sub(r"(?is)<(script|style|noscript|template)\b.*?</\1>", " ", page)
    return html.unescape(f"{re.sub(r'<[^>]*>', ' ', shown)}\n{page}")


def problems(entry: dict[str, Any], fetch: Fetch) -> Iterator[str]:
    """What of an entry its sources do not bear out."""
    if "sha256" in entry:
        sheet = fetch(entry["url"])
        if isinstance(sheet, str):
            yield f"its sheet was not fetched: {sheet}"
        elif (now := fingerprint(sheet)) != entry["sha256"]:
            yield f"its sheet has changed: its sha256 is now {now}"
    if not entry["evidence"]:
        yield "it has no evidence"
    for each in entry["evidence"]:
        page = fetch(each["url"])
        if isinstance(page, str):
            yield f"not fetched: {page} <{each['url']}>"
        elif words(each["quote"]) not in words(text_on(page)):
            yield f'not found: "{each["quote"]}" <{each["url"]}>'


def main() -> None:
    path, *filaments = sys.argv[1:]
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    wrong = 0
    fetch = cache(fetch_sheet)
    for entry in entries:
        if filaments and entry["filament"] not in filaments:
            continue
        found = list(problems(entry, fetch))
        wrong += len(found)
        print(f"{entry['name']}: {'as written' if not found else ''}")
        for each in found:
            print(f"  {each}")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
