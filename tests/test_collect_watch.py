import datetime
from typing import Any

import pytest

from scripts.collect_watch import MARKER, TITLE, Stopped, keep, stopped

NOW = datetime.datetime(2026, 12, 26, 16, tzinfo=datetime.UTC)
SINCE = Stopped(NOW - datetime.timedelta(hours=30), "No run has succeeded.")


def ago(hours: float) -> str:
    return (NOW - datetime.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def run(hours: float, conclusion: str | None) -> dict[str, Any]:
    status = "queued" if conclusion is None else "completed"
    return {"created_at": ago(hours), "conclusion": conclusion, "status": status, "html_url": "https://run"}


def issue(number: int = 7, state: str = "open", reason: str | None = None, closed: float = 0, body: str = "") -> Any:
    at = ago(closed) if state == "closed" else None
    return {"number": number, "state": state, "state_reason": reason, "closed_at": at, "body": f"{body}{MARKER}"}


class Asked(list[tuple[str, str, dict[str, Any] | None]]):
    def __call__(self, method: str, path: str, sent: dict[str, Any] | None) -> Any:
        self.append((method, path, sent))
        return {"number": 8}


@pytest.mark.parametrize(
    ("runs", "pulls"),
    [
        ([run(2, "success"), run(30, "failure")], []),
        ([run(2, "failure"), run(8, "failure"), run(14, "success")], []),
        ([run(2, "failure")], []),
        ([run(2, "success")], [{"number": 5, "created_at": ago(3)}]),
        ([], []),
    ],
    ids=["just succeeded", "failed for under a day", "first run failed", "pull request just opened", "never ran"],
)
def test_collect_is_not_stopped_until_a_day_has_passed(runs: list[Any], pulls: list[Any]) -> None:
    assert stopped(runs, pulls, NOW) is None


def test_no_run_succeeding_for_a_day_is_stopped() -> None:
    found = stopped([run(1, None), run(6, "timed_out"), run(12, "cancelled"), run(26, "success")], [], NOW)
    assert found == Stopped(
        NOW - datetime.timedelta(hours=26),
        "No run has succeeded since 2026-12-25 14:00 UTC.\n\n"
        "- 2026-12-26 15:00 UTC: [queued](https://run)\n"
        "- 2026-12-26 10:00 UTC: [timed out](https://run)\n"
        "- 2026-12-26 04:00 UTC: [cancelled](https://run)",
    )
    never = stopped([run(1, "failure"), run(26, "failure")], [], NOW)
    assert never is not None
    assert never.text.startswith("None of the last 2 runs succeeded.")
    idle = stopped([run(26, "success")], [], NOW)
    assert idle is not None
    assert idle.text.endswith("None has started since.")


def test_a_pull_request_open_for_a_day_is_stopped_though_runs_succeed() -> None:
    # Each run then stops at once, and succeeds.
    found = stopped([run(1, "success")], [{"number": 5, "created_at": ago(25)}], NOW)
    assert found is not None
    assert found.text.startswith("Its pull request #5 has been open since 2026-12-25 15:00 UTC")


def test_opens_one_issue_and_keeps_it_up_to_date() -> None:
    api = Asked()
    assert keep(SINCE, [], "o/r", api) == "opened #8"
    [(method, path, sent)] = api
    assert (method, path) == ("POST", "repos/o/r/issues")
    assert sent is not None
    assert sent["title"] == TITLE
    assert SINCE.text in sent["body"]

    same, other = Asked(), Asked()
    assert keep(SINCE, [{**issue(), "body": sent["body"]}], "o/r", same) == "#7 is open for it"
    assert same == []
    keep(SINCE, [issue(body="older")], "o/r", other)
    assert other == [("PATCH", "repos/o/r/issues/7", {"body": sent["body"]})]


def test_closes_the_issue_once_collect_runs_again() -> None:
    api = Asked()
    assert keep(None, [issue()], "o/r", api) == "closed #7"
    assert [each[:2] for each in api] == [("POST", "repos/o/r/issues/7/comments"), ("PATCH", "repos/o/r/issues/7")]
    quiet = Asked()
    assert keep(None, [issue(state="closed", reason="completed")], "o/r", quiet) == "collect is updating the catalog"
    assert quiet == []


def test_one_closed_as_not_planned_since_it_stopped_stays_closed() -> None:
    api = Asked()
    assert keep(SINCE, [issue(state="closed", reason="not_planned", closed=2)], "o/r", api) == "#7 was closed for it"
    assert api == []


@pytest.mark.parametrize(
    "before",
    [
        issue(state="closed", reason="not_planned", closed=50),
        # Closed by the watch itself, after the last run that succeeded.
        issue(state="closed", reason="completed", closed=20),
        {**issue(), "body": "another issue of the workflows"},
        {**issue(), "pull_request": {}},
    ],
    ids=["closed for an earlier stop", "closed when collect ran again", "another issue", "a pull request"],
)
def test_any_other_issue_does_not_keep_a_new_one_from_opening(before: Any) -> None:
    assert keep(SINCE, [before], "o/r", Asked()) == "opened #8"
