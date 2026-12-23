"""Keeps one issue for each of catalog-triage's findings, as Dependabot keeps one pull request.

An issue is known by its finding's key, kept unseen in its text with the ids of its items, so its
title may be changed. Only the workflow's own issues count. For each finding:

- An open issue is brought up to date in place, its ticked items kept, and gets a comment only when
  an item is new. It is closed once none of its items is left.
- One closed as not planned, or as a duplicate, settles its items: they never come back. A later
  item gets an issue of its own.
- One closed as completed is reopened when one of its items is still there after its sheet was read
  again, or a new one comes.
- Otherwise an issue is opened. No issue is opened or reopened while ``MOST_OPEN`` are open.

What was looked up of an item is kept in the issue too, under the item, with the day, so it is looked up
again only after ``LOOK_AGAIN_DAYS``.
"""

import datetime
import json
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from catalog.triage import ACTIONS, MOST_ITEMS, NO_CONTEXTS, Context, Finding, Item, body, line

#: The most of its issues a run leaves open by opening or reopening them; other findings wait until one
#: is closed. More, as when some are reopened by hand, are all kept up to date.
MOST_OPEN = 5
LABEL = "errata"
#: Who opens the workflow's issues. An issue of anyone else's is never read or changed.
AUTHOR = "github-actions[bot]"

#: Alone on its line, which the words an issue quotes of a page or a sheet never are.
_marker = re.compile(r"^<!-- catalog-triage (\S+) ([0-9a-f,]*) -->\s*$", re.MULTILINE)
_item = re.compile(r"^- \[([ xX])\] .*<!-- item ([0-9a-f]+)(?: looked (\d{4}-\d\d-\d\d)( asked)?)? -->\s*$")
#: How long what was found of an item is kept before it is looked up again, in days.
LOOK_AGAIN_DAYS = 30

#: Why an issue is closed when what it lists is not to come back.
_SETTLES = ("not_planned", "duplicate")


class Look(Protocol):
    """Looks an item up now (catalog.triage_look)."""

    @property
    def asks(self) -> bool:
        """Whether a model can be asked now: what was looked up without one is then worth another look."""

    def __call__(self, finding: Finding, item: Item, today: str) -> Context | None:
        """What was found of it, or ``None`` when it cannot be looked up."""


#: Asks GitHub's API: a method, a path and what to send, for what it answers.
Api = Callable[[str, str, dict[str, Any] | None], Any]


@dataclass(frozen=True)
class Issue:
    """An issue the workflow opened."""

    number: int
    title: str
    text: str
    open: bool
    #: Why it was closed, as GitHub gives it: "completed", "not_planned" or "duplicate".
    closed_as: str | None
    closed_on: str
    key: str
    ids: frozenset[str]

    @property
    def settles(self) -> bool:
        """Whether what it lists is not to come back."""
        return not self.open and self.closed_as in _SETTLES

    @property
    def ticked(self) -> frozenset[str]:
        """The items ticked."""
        items = (_item.match(each) for each in self.text.split("\n"))
        return frozenset(item[2] for item in items if item is not None and item[1] != " ")

    @property
    def contexts(self) -> dict[str, Context]:
        """What was found of each item it lists that was looked up, by the item's id."""
        found: dict[str, Context] = {}
        at: str | None = None
        for each in self.text.split("\n"):
            if (item := _item.match(each)) is not None:
                at = item[2] if item[3] else None
                if at is not None:
                    found[at] = Context(item[3], asked=item[4] is not None)
            elif at is not None and each.startswith("  - "):
                lines = (*found[at].lines, each.removeprefix("  - ").rstrip())
                found[at] = replace(found[at], lines=lines)
            else:
                at = None
        return found


@dataclass(frozen=True)
class Change:
    """What to do to one issue, ``number``, or to a new one when it is ``None``."""

    said: str
    number: int | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    comment: str | None = None
    opens: bool = False
    #: The finding whose issue it is and the items the issue then lists; none for one it closes.
    lists: tuple[Finding, list[Item]] | None = None


def issue_of(given: dict[str, Any]) -> Issue | None:
    """An issue as GitHub gives it, or ``None`` when it is not one of the workflow's."""
    text = (given["body"] or "").replace("\r\n", "\n")
    marker = _marker.search(text)
    if "pull_request" in given or given["user"]["login"] != AUTHOR or marker is None:
        return None
    return Issue(
        number=given["number"],
        title=given["title"],
        text=text,
        open=given["state"] == "open",
        closed_as=given["state_reason"],
        closed_on=(given["closed_at"] or "")[:10],
        key=marker[1],
        ids=frozenset(filter(None, marker[2].split(","))),
    )


def title_of(finding: Finding) -> str:
    return f"{ACTIONS[finding.cause.action]}: {finding.title}"


def text_of(
    finding: Finding,
    items: list[Item],
    ticked: frozenset[str] = frozenset(),
    contexts: Mapping[str, Context] = NO_CONTEXTS,
) -> str:
    """An issue's text. It says nothing of the run, so an unchanged finding changes no issue."""
    ids = sorted({each for item in items for each in finding.ids(item)})
    return "\n".join(
        [
            *body(items, ticked, marked=True, contexts=contexts),
            "",
            "The weekly triage of the errata keeps this list up to date, and closes the issue once nothing on it"
            " is left. Close it as **not planned** to settle what it lists for good, or as **completed** when it is"
            " fixed: it reopens if an item is still there after its sheet is read again. Ticks are kept; any other"
            " change to this text is not, so write in a comment.",
            "",
            f"<!-- catalog-triage {finding.key} {','.join(ids)} -->",
        ]
    )


def plan(findings: list[Finding], issues: list[Issue], contexts: Mapping[str, Context] = NO_CONTEXTS) -> list[Change]:
    """What to do to the issues, in the findings' order, and then the ones to close. An open issue that
    is as it should be has a change of nothing (``Change.fields``). The ones this run closes make room for
    others."""
    by_key: dict[str, list[Issue]] = {}
    for issue in sorted(issues, key=lambda each: -each.number):
        by_key.setdefault(issue.key, []).append(issue)
    changes = [
        change for each in findings if (change := _for_finding(each, by_key.get(each.key, []), contexts)) is not None
    ]
    found = {finding.key for finding in findings}
    changes += [_close(issue) for issue in issues if issue.open and issue.key not in found]
    closed = sum(change.fields.get("state") == "closed" for change in changes)
    room = MOST_OPEN - sum(issue.open for issue in issues) + closed
    kept = []
    for change in changes:
        if change.opens:
            room -= 1
            if room < 0:
                continue
        kept.append(change)
    return kept


def _for_finding(finding: Finding, issues: list[Issue], contexts: Mapping[str, Context]) -> Change | None:
    """What to do for one finding, from its issues, newest first."""
    settled = frozenset(each for issue in issues if issue.settles for each in issue.ids)
    items = [item for item in finding.items.values() if finding.ids(item) - settled]
    current = next((issue for issue in issues if issue.open), None)
    if current is not None:
        return _update(finding, items, current, contexts) if items else _close(current)
    done = next((issue for issue in issues if not issue.settles), None)
    return _open(finding, items, contexts) if done is None else _reopen(finding, items, settled, done, contexts)


def _open(finding: Finding, items: list[Item], contexts: Mapping[str, Context]) -> Change | None:
    if not finding.enough(len(items)):
        return None
    title = title_of(finding)
    fields = {"title": title, "body": text_of(finding, items, contexts=contexts), "labels": [LABEL]}
    return Change(f"opened {title}", fields=fields, opens=True, lists=(finding, items))


def _left(finding: Finding, items: list[Item], settled: frozenset[str], done: Issue) -> list[Item]:
    """The items to reopen an issue closed as completed for: those it does not list, and those it does
    whose sheet was read again after the day it was closed."""
    return [item for item in items if finding.ids(item) - settled - done.ids or item.checked > done.closed_on]


def _reopen(
    finding: Finding, items: list[Item], settled: frozenset[str], done: Issue, contexts: Mapping[str, Context]
) -> Change | None:
    """Reopens an issue closed as completed for the items it is to have again, when they are enough."""
    left = _left(finding, items, settled, done)
    if not finding.enough(len(left)):
        return None
    return Change(
        f"reopened #{done.number}, {done.title}",
        done.number,
        {"state": "open", **_titled(finding, done), "body": text_of(finding, left, contexts=contexts)},
        "Reopened: these are in the errata since it was closed.\n\n" + _listed(left),
        opens=True,
        lists=(finding, left),
    )


def _titled(finding: Finding, issue: Issue) -> dict[str, str]:
    """The title to give an issue that still has the one its cause had before; none for any other, as
    one given by hand."""
    before = finding.cause.formerly
    if before is None or issue.title != f"{ACTIONS[finding.cause.action]}: {finding.brand}: {before}":
        return {}
    return {"title": title_of(finding)}


def _update(finding: Finding, items: list[Item], issue: Issue, contexts: Mapping[str, Context]) -> Change:
    text = text_of(finding, items, issue.ticked, contexts)
    fields = _titled(finding, issue) | ({} if text == issue.text.rstrip("\n") else {"body": text})
    new = [item for item in items if finding.ids(item) - issue.ids]
    comment = f"New since the last run:\n\n{_listed(new)}" if new else None
    return Change(f"updated #{issue.number}, {issue.title}", issue.number, fields, comment, lists=(finding, items))


def _close(issue: Issue) -> Change:
    return Change(
        f"closed #{issue.number}, {issue.title}",
        issue.number,
        {"state": "closed", "state_reason": "completed"},
        "Nothing this lists is in the errata any more.",
    )


def _listed(items: list[Item]) -> str:
    more = [f"- and {len(items) - MOST_ITEMS} more"] if len(items) > MOST_ITEMS else []
    return "\n".join([f"- {line(item)}" for item in items[:MOST_ITEMS]] + more)


def gh(method: str, path: str, sent: dict[str, Any] | None) -> Any:
    """Asks GitHub's API through its command line, which has the workflow's token. A list comes whole,
    from every page."""
    command = ["gh", "api", "--method", method, path]
    command += ["--paginate", "--slurp"] if sent is None else ["--input", "-"]
    ran = subprocess.run(
        command, input=None if sent is None else json.dumps(sent), check=True, stdout=subprocess.PIPE, text=True
    )
    answer = json.loads(ran.stdout)
    return [each for page in answer for each in page] if sent is None else answer


def look_up(changes: list[Change], known: Mapping[str, Context], look: Look, today: str) -> dict[str, Context]:
    """What ``look`` finds of the items the issues will list that were not looked up in the last
    ``LOOK_AGAIN_DAYS``, or were without the model it now has. One it cannot look up now keeps what is
    known, and is tried again next run."""
    since = (datetime.date.fromisoformat(today) - datetime.timedelta(days=LOOK_AGAIN_DAYS)).isoformat()
    found: dict[str, Context] = {}
    for finding, items in (change.lists for change in changes if change.lists is not None):
        for item in items[:MOST_ITEMS]:
            now = None if _still_good(known.get(item.id), since, look) else look(finding, item, today)
            if now is not None:
                found[item.id] = now
    return found


def _still_good(before: Context | None, since: str, look: Look) -> bool:
    """Whether what is known of an item needs no other look: it is of after ``since``, and no model could
    now be asked that was not then."""
    return before is not None and before.looked > since and (before.asked or not look.asks)


def _today() -> str:
    return datetime.datetime.now(datetime.UTC).date().isoformat()


def keep(
    findings: list[Finding], repo: str, dry_run: bool = False, api: Api = gh, look: Look | None = None
) -> tuple[list[str], dict[str, Context]]:
    """Brings the repository's issues up to date with the findings, and says what was done to each, with
    what is known of their items; with ``dry_run``, only what would be."""
    given = api("GET", f"repos/{repo}/issues?state=all&creator={AUTHOR.replace('[', '%5B').replace(']', '%5D')}", None)
    issues = sorted((issue for each in given if (issue := issue_of(each)) is not None), key=lambda each: each.number)
    contexts = {at: context for issue in issues for at, context in issue.contexts.items()}
    changes = plan(findings, issues, contexts)
    if look is not None:
        contexts |= look_up(changes, contexts, look, _today())
        changes = plan(findings, issues, contexts)
    changes = [change for change in changes if change.fields]
    if not dry_run:
        for change in changes:
            _make(change, repo, api)
    return [change.said for change in changes], contexts


def _make(change: Change, repo: str, api: Api) -> None:
    if change.number is None:
        api("POST", f"repos/{repo}/issues", change.fields)
        return
    path = f"repos/{repo}/issues/{change.number}"
    # The comment first: were the change made and the comment then failed, no later run would say it.
    if change.comment is not None:
        api("POST", f"{path}/comments", {"body": change.comment})
    api("PATCH", path, change.fields)
