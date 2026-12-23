"""catalog-triage's issues: one for each finding, over the weeks, whatever is done to it meanwhile."""

import json
import subprocess
from typing import Any

import pytest

from catalog.triage import CONVERTIBLE, SUSPECT, WRONG_SHEET, Cause, Finding, Item
from catalog.triage_issues import AUTHOR, MOST_OPENED, gh, keep


class GitHub:
    """A repository's issues, answering as GitHub's API does."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []
        self.comments: list[tuple[int, str]] = []
        self.sent: list[tuple[str, str]] = []

    def __call__(self, method: str, path: str, sent: dict[str, Any] | None) -> Any:
        self.sent.append((method, path))
        if sent is None:
            return [dict(issue) for issue in self.issues]
        if path == "repos/o/r/issues":
            self.add(**sent)
        elif path.endswith("/comments"):
            self.comments.append((int(path.split("/")[-2]), sent["body"]))
        else:
            self.issues[int(path.rsplit("/", maxsplit=1)[-1]) - 1].update(sent)
        return {}

    def add(self, title: str, body: str, labels: list[str], author: str = AUTHOR) -> None:
        self.issues.append(
            {
                "number": len(self.issues) + 1,
                "title": title,
                "body": body,
                "labels": labels,
                "user": {"login": author},
                "state": "open",
                "state_reason": None,
                "closed_at": None,
            }
        )

    def close(self, number: int, reason: str, day: str = "2027-01-10") -> None:
        self.issues[number - 1].update(state="closed", state_reason=reason, closed_at=f"{day}T09:00:00Z")

    def states(self) -> list[str]:
        return [issue["state"] for issue in self.issues]


@pytest.fixture
def github() -> GitHub:
    return GitHub()


def item(name: str, checked: str = "2027-01-01", filaments: tuple[str, ...] = ("one",)) -> Item:
    return Item("https://example.test/a.pdf", "9 is outside 1 to 5", name, list(filaments), list(filaments), checked)


def finding(*items: Item, cause: Cause = SUSPECT, brand: str = "b") -> Finding:
    return Finding(brand, brand.upper(), cause, {(each.url, each.reason, each.quote): each for each in items})


def test_an_issue_is_opened_once_and_left_alone_while_nothing_changes(github: GitHub) -> None:
    assert keep([finding(item("a"))], "o/r", api=github) == [
        "opened Review a suspect value: B: values fail a check or are doubted"
    ]
    assert github.issues[0]["labels"] == ["errata"]
    # Renamed by hand, stored with GitHub's line ends, and its sheet checked again: still its issue.
    github.issues[0].update(title="Mine", body=github.issues[0]["body"].replace("\n", "\r\n"))
    assert keep([finding(item("a", "2027-02-01"))], "o/r", api=github) == []
    assert len(github.issues) == 1
    assert not github.comments


def test_an_open_issue_is_updated_in_place_and_keeps_its_ticks(github: GitHub) -> None:
    keep([finding(item("a"), item("b"))], "o/r", api=github)
    github.issues[0]["body"] = github.issues[0]["body"].replace("- [ ] one: `a`", "- [x] one: `a`")
    keep([finding(item("a"), item("c"))], "o/r", api=github)
    body = github.issues[0]["body"]
    assert "- [x] one: `a`" in body
    assert "- [ ] one: `c`" in body
    assert "`b`" not in body
    assert [number for number, _ in github.comments] == [1]
    assert "`c`" in github.comments[0][1]
    assert "`a`" not in github.comments[0][1]
    # An item gone is no news.
    keep([finding(item("a"))], "o/r", api=github)
    assert len(github.comments) == 1


def test_an_issue_with_nothing_left_is_closed(github: GitHub) -> None:
    keep([finding(item("a"))], "o/r", api=github)
    assert keep([], "o/r", api=github) == ["closed #1, Review a suspect value: B: values fail a check or are doubted"]
    assert github.issues[0]["state_reason"] == "completed"
    assert keep([], "o/r", api=github) == []


@pytest.mark.parametrize("reason", ["not_planned", "duplicate"])
def test_what_is_closed_as_not_planned_never_comes_back(github: GitHub, reason: str) -> None:
    keep([finding(item("a"))], "o/r", api=github)
    github.close(1, reason)
    assert keep([finding(item("a", "2027-06-01"))], "o/r", api=github) == []
    # A new item gets an issue of its own, which lists only it.
    keep([finding(item("a", "2027-06-01"), item("b"))], "o/r", api=github)
    assert github.states() == ["closed", "open"]
    assert "`a`" not in github.issues[1]["body"]
    # With the new item gone too, that issue is closed, though the settled one is still held back.
    keep([finding(item("a", "2027-06-01"))], "o/r", api=github)
    assert github.states() == ["closed", "closed"]


def test_a_completed_issue_reopens_only_when_its_sheet_was_read_again_and_the_item_is_still_there(
    github: GitHub,
) -> None:
    keep([finding(item("a"), item("b"))], "o/r", api=github)
    github.close(1, "completed", "2027-01-10")
    assert keep([finding(item("a", "2027-01-10"), item("b", "2027-01-02"))], "o/r", api=github) == []
    keep([finding(item("a", "2027-01-11"), item("b", "2027-01-02"))], "o/r", api=github)
    assert github.states() == ["open"]
    assert "`a`" in github.comments[0][1]
    assert "`b`" not in github.issues[0]["body"]


def test_a_completed_issue_reopens_for_a_new_item(github: GitHub) -> None:
    keep([finding(item("a"))], "o/r", api=github)
    github.close(1, "completed")
    keep([finding(item("a"), item("b"))], "o/r", api=github)
    assert github.states() == ["open"]


def test_a_link_settled_for_one_filament_is_not_settled_for_another(github: GitHub) -> None:
    keep([finding(item("a"), cause=WRONG_SHEET)], "o/r", api=github)
    github.close(1, "not_planned")
    keep([finding(item("a", filaments=("one", "two")), cause=WRONG_SHEET)], "o/r", api=github)
    assert github.states() == ["closed", "open"]


def test_a_reader_cause_needs_enough_rows_to_open_an_issue_and_not_to_keep_one(github: GitHub) -> None:
    few = [item(str(n)) for n in range(4)]
    assert keep([finding(*few, cause=CONVERTIBLE)], "o/r", api=github) == []
    keep([finding(*few, item("4"), cause=CONVERTIBLE)], "o/r", api=github)
    keep([finding(*few, cause=CONVERTIBLE)], "o/r", api=github)
    assert github.states() == ["open"]


def test_a_run_opens_only_so_many_and_the_next_opens_the_rest(github: GitHub) -> None:
    findings = [finding(item("a"), brand=f"b{n}") for n in range(MOST_OPENED + 2)]
    keep(findings, "o/r", api=github)
    assert len(github.issues) == MOST_OPENED
    keep(findings, "o/r", api=github)
    assert len(github.issues) == MOST_OPENED + 2


def test_an_issue_of_anyone_elses_is_left_alone(github: GitHub) -> None:
    keep([finding(item("a"))], "o/r", api=github)
    github.issues[0]["user"] = {"login": "someone"}
    github.add("Unmarked", "Written by another workflow", [])
    keep([finding(item("a"))], "o/r", api=github)
    assert github.states() == ["open", "open", "open"]
    assert not github.comments


def test_a_dry_run_changes_nothing(github: GitHub) -> None:
    assert len(keep([finding(item("a"))], "o/r", dry_run=True, api=github)) == 1
    assert [method for method, _ in github.sent] == ["GET"]


def test_a_long_list_keeps_every_items_id(github: GitHub) -> None:
    many = [item(str(n)) for n in range(40)]
    keep([finding(*many, cause=CONVERTIBLE)], "o/r", api=github)
    assert "- and 15 more" in github.issues[0]["body"]
    assert keep([finding(*many, cause=CONVERTIBLE)], "o/r", api=github) == []
    keep([finding(*many, *(item(f"new {n}") for n in range(30)), cause=CONVERTIBLE)], "o/r", api=github)
    assert "- and 5 more" in github.comments[0][1]


def test_github_is_asked_for_every_page_and_sent_json(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[tuple[list[str], str | None]] = []

    def run(command: list[str], **given: Any) -> subprocess.CompletedProcess[str]:
        ran.append((command, given["input"]))
        return subprocess.CompletedProcess(command, 0, stdout="[[1], [2]]" if given["input"] is None else "{}")

    monkeypatch.setattr(subprocess, "run", run)
    assert gh("GET", "repos/o/r/issues", None) == [1, 2]
    assert gh("POST", "repos/o/r/issues", {"title": "t"}) == {}
    assert "--paginate" in ran[0][0]
    assert json.loads(ran[1][1] or "") == {"title": "t"}
