"""Turns on auto-merge for Dependabot's minor and patch updates, so each merges once its checks pass.

    python3 -m scripts.dependabot_merge OWNER/REPO

A pull request qualifies when Dependabot opened it on this repository, every commit is Dependabot's
own and signed by GitHub, and every update its commits name is a minor or patch one, of nothing in
``REVIEWED``. Any other waits for a person. Dependabot proposes a release only once it is a week old
(.github/dependabot.yml), but for a fix to a security alert.
"""

import json
import re
import subprocess
import sys
from collections.abc import Callable
from typing import Any

DEPENDABOT = "dependabot[bot]"
#: DoltLite writes catalog.db, so its updates are reviewed by a person.
REVIEWED = frozenset({"doltlite"})
MERGED = frozenset({"version-update:semver-minor", "version-update:semver-patch"})

#: What Dependabot ends its commit message with: each dependency updated, and how.
_updates = re.compile(r"^---\nupdated-dependencies:\n(.*?)^\.\.\.$", re.MULTILINE | re.DOTALL)
_update = re.compile(r"^- dependency-name: (.+)\n((?:  .+\n)*)", re.MULTILINE)
_kind = re.compile(r"^  update-type: (\S+)$", re.MULTILINE)

#: Runs the GitHub CLI with the arguments given, for what it prints.
Gh = Callable[[list[str]], str]


def gh(arguments: list[str]) -> str:
    return subprocess.run(["gh", *arguments], check=True, capture_output=True, text=True).stdout


def updates(message: str) -> dict[str, str | None]:
    """How a commit of Dependabot's updates each dependency it names; ``None`` when it does not say."""
    block = _updates.search(message)
    found: dict[str, str | None] = {}
    for name, fields in _update.findall(block[1]) if block else []:
        kind = _kind.search(fields)
        found[name.strip("\"'")] = kind[1] if kind else None
    return found


def why_not(commits: list[dict[str, Any]]) -> str | None:
    """Why a pull request of these commits waits for a person, or ``None`` when it may merge itself."""
    if not commits:
        return "it has no commits"
    for commit in commits:
        author, committer = commit["author"] or {}, commit["committer"] or {}
        signed = commit["commit"]["verification"]["verified"]
        if author.get("login") != DEPENDABOT or committer.get("login") != "web-flow" or not signed:
            return "it has a commit that is not Dependabot's own"
        named = updates(commit["commit"]["message"])
        if not named:
            return "a commit does not say what it updates"
        if reviewed := sorted(REVIEWED & named.keys()):
            return f"it updates {', '.join(reviewed)}"
        if other := sorted(name for name, kind in named.items() if kind not in MERGED):
            return f"not a minor or patch update: {', '.join(other)}"
    return None


def _all(path: str, run: Gh) -> list[dict[str, Any]]:
    """A list of GitHub's, whole, from every page."""
    pages = json.loads(run(["api", path, "--paginate", "--slurp"]))
    return [each for page in pages for each in page]


def merge(repo: str, run: Gh = gh) -> list[str]:
    """Turns on auto-merge for each open pull request that qualifies, and says what came of each."""
    said = []
    for pull in _all(f"repos/{repo}/pulls?state=open&per_page=100", run):
        head = pull["head"]
        if pull["user"]["login"] != DEPENDABOT or (head["repo"] or {}).get("full_name") != repo:
            continue
        number = pull["number"]
        if pull["auto_merge"] is not None:
            said.append(f"#{number}: already merges once its checks pass")
            continue
        why = why_not(_all(f"repos/{repo}/pulls/{number}/commits?per_page=100", run))
        if why is None:
            # Only the commits just looked at: a push since makes GitHub refuse.
            command = ["pr", "merge", str(number), "--repo", repo, "--auto", "--merge", "--match-head-commit"]
            try:
                run([*command, head["sha"]])
            except subprocess.CalledProcessError as error:
                why = f"GitHub refused: {' '.join((error.stderr or str(error)).split())}"
        said.append(
            f"#{number}: merges once its checks pass" if why is None else f"#{number}: left for a person: {why}"
        )
    return said


def main() -> None:
    for line in merge(sys.argv[1]) or ["no open pull request of Dependabot's"]:
        print(line)


if __name__ == "__main__":
    main()
