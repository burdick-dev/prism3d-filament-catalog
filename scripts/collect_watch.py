"""Keeps one issue while collect has stopped updating the catalog.

    python3 -m scripts.collect_watch OWNER/REPO APP

Collect has stopped when no run of it has succeeded for ``PATIENCE``, as when each fails or none finds a
runner, or when its pull request has been open that long, since no other is opened until it merges.
One failed run is not that: the next is six hours away. The issue is brought up to date while collect is
stopped and closed once it runs again. Closed as not planned before then, it is left closed. ``APP`` is
the login collect opens its pull requests as.
"""

import datetime
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

PATIENCE = datetime.timedelta(hours=24)
TITLE = "Collect has stopped updating the catalog"
#: Who opens the issue. Anyone else's is never read or changed.
AUTHOR = "github-actions[bot]"
MARKER = "<!-- catalog-collect-watch -->"
CLOSING = (
    "This closes itself once collect updates the catalog again. Close it as **not planned** to hear no more until then."
)
#: How a person closes it to hear no more of it until collect has run again.
SETTLES = ("not_planned", "duplicate")
#: The most runs the issue lists.
MOST_RUNS = 10

#: Asks GitHub's API: a method, a path and what to send, for what it answers.
Api = Callable[[str, str, dict[str, Any] | None], Any]


def gh(method: str, path: str, sent: dict[str, Any] | None) -> Any:
    command = ["gh", "api", "--method", method, path, *([] if sent is None else ["--input", "-"])]
    given = None if sent is None else json.dumps(sent)
    return json.loads(subprocess.run(command, input=given, check=True, stdout=subprocess.PIPE, text=True).stdout)


@dataclass(frozen=True)
class Stopped:
    """Since when collect has not updated the catalog, and what to say of it."""

    since: datetime.datetime
    text: str


def _at(given: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(given)


def _day(at: datetime.datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M UTC")


def stopped(runs: list[dict[str, Any]], pulls: list[dict[str, Any]], now: datetime.datetime) -> Stopped | None:
    """Whether collect has stopped, from its latest runs, newest first, and its open pull requests."""
    waiting = [pull for pull in pulls if now - _at(pull["created_at"]) >= PATIENCE]
    if waiting:
        oldest = min(waiting, key=lambda pull: _at(pull["created_at"]))
        since = _at(oldest["created_at"])
        opened = f"Its pull request #{oldest['number']} has been open since {_day(since)}"
        return Stopped(since, f"{opened}, and no other is opened until it merges.")
    if not runs:
        return None
    good = next((at for at, run in enumerate(runs) if run["conclusion"] == "success"), None)
    later = runs[:good]
    since = _at(runs[-1 if good is None else good]["created_at"])
    if now - since < PATIENCE:
        return None
    first = (
        f"None of the last {len(runs)} runs succeeded."
        if good is None
        else f"No run has succeeded since {_day(since)}."
    )
    listed = [_line(run) for run in later[:MOST_RUNS]] or ["None has started since."]
    return Stopped(since, "\n".join([first, "", *listed]))


def _line(run: dict[str, Any]) -> str:
    state = str(run["conclusion"] or run["status"]).replace("_", " ")
    return f"- {_day(_at(run['created_at']))}: [{state}]({run['html_url']})"


def keep(found: Stopped | None, issues: list[dict[str, Any]], repo: str, api: Api = gh) -> str:
    """Opens, updates or closes the issue, given the repository's of ``AUTHOR``, and says which."""
    ours = [issue for issue in issues if "pull_request" not in issue and MARKER in (issue["body"] or "")]
    current = next((issue for issue in ours if issue["state"] == "open"), None)
    path = f"repos/{repo}/issues"
    if found is None:
        if current is None:
            return "collect is updating the catalog"
        api("POST", f"{path}/{current['number']}/comments", {"body": "Collect is updating the catalog again."})
        api("PATCH", f"{path}/{current['number']}", {"state": "closed", "state_reason": "completed"})
        return f"closed #{current['number']}"
    body = f"{found.text}\n\n{CLOSING}\n\n{MARKER}"
    if current is not None:
        if current["body"] != body:
            api("PATCH", f"{path}/{current['number']}", {"body": body})
        return f"#{current['number']} is open for it"
    settled = [each for each in ours if each["state_reason"] in SETTLES and _at(each["closed_at"]) > found.since]
    if settled:
        return f"#{settled[0]['number']} was closed for it"
    return f"opened #{api('POST', path, {'title': TITLE, 'body': body})['number']}"


def main() -> None:
    repo, app = sys.argv[1], sys.argv[2]
    runs = gh("GET", f"repos/{repo}/actions/workflows/collect.yml/runs?branch=main&per_page=50", None)["workflow_runs"]
    opened = gh("GET", f"repos/{repo}/pulls?state=open&per_page=100", None)
    pulls = [pull for pull in opened if pull["user"]["login"] == app and pull["head"]["ref"].startswith("collect/")]
    creator = AUTHOR.replace("[", "%5B").replace("]", "%5D")
    issues = gh("GET", f"repos/{repo}/issues?state=all&creator={creator}&per_page=100", None)
    print(keep(stopped(runs, pulls, datetime.datetime.now(datetime.UTC)), issues, repo))


if __name__ == "__main__":
    main()
