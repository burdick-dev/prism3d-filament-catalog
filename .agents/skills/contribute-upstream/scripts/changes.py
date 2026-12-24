"""What merged pull requests of the Open Filament Database changed, for the tracking comment of #164.

    uv run python .agents/skills/contribute-upstream/scripts/changes.py <number> [<number> ...]

One line for each, from its own diff: a review may have changed it since it was opened.
"""

import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any

REPO = "SimplyPrint/open-filament-database"


def changed(before: dict[str, Any], after: dict[str, Any]) -> Counter[str]:
    """What one file's change came to, by what it did to each field."""
    found: Counter[str] = Counter()
    for name in before.keys() | after.keys():
        old, new = before.get(name), after.get(name)
        if name == "mechanical":
            found["mechanical entries"] += len(new or []) - len(old or [])
        elif old != new:
            did = " (removed)" if new is None else "" if old is None else " (changed)"
            found[f"`{name}`{did}"] += 1
    return +found


def said(found: Counter[str], files: int) -> str:
    entries = found.pop("mechanical entries", 0)
    fields = ", ".join(f"{name} ×{count}" if count > 1 else name for name, count in sorted(found.items()))
    parts = [f"fields: {fields}"] if fields else []
    parts += [f"{entries} mechanical entries"] if entries else []
    return f"{files} | {'; '.join(parts) or 'nothing in filament.json'}"


def _gh(path: str) -> Any:
    ran = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"], check=True, stdout=subprocess.PIPE, text=True)
    return json.loads(ran.stdout)


def _file(path: str, commit: str) -> dict[str, Any]:
    asked = ["gh", "api", f"repos/{REPO}/contents/{path}?ref={commit}", "-H", "Accept: application/vnd.github.raw+json"]
    ran = subprocess.run(asked, check=True, stdout=subprocess.PIPE, text=True)
    given: dict[str, Any] = json.loads(ran.stdout)
    return given


def _of_file(listed: dict[str, Any], before: str, merge: str) -> Counter[str]:
    """What a merge did to one file, as GitHub lists it."""
    path, status = listed["filename"], listed["status"]
    old = {} if status == "added" else _file(path, before)
    return changed(old, {} if status == "removed" else _file(path, merge))


def line(number: str) -> str:
    """One pull request's line of the tracking comment's table."""
    pull = _gh(f"pulls/{number}")
    if not pull["merged"]:
        return f"{REPO}#{number} is not merged ({pull['state']})"
    merge = pull["merge_commit_sha"]
    commit = _gh(f"commits/{merge}?per_page=100")
    before = commit["parents"][0]["sha"]
    files = [each for each in commit["files"] if each["filename"].endswith("/filament.json")]
    with ThreadPoolExecutor(8) as together:
        found = sum(together.map(lambda each: _of_file(each, before, merge), files), Counter[str]())
    return f"| {REPO}#{number} | {pull['title']} | {said(found, len(files))} |"


def main() -> None:
    for number in sys.argv[1:]:
        print(line(number))


if __name__ == "__main__":
    main()
