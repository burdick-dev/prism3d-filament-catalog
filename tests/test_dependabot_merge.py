import json
import subprocess
from typing import Any

import pytest

from scripts.dependabot_merge import merge, updates, why_not

REPO = "owner/catalog"


def message(**kinds: str | None) -> str:
    """A commit message as Dependabot writes it, updating each dependency as given."""
    named = "".join(
        f"- dependency-name: {name}\n  dependency-version: 1.2.3\n  dependency-type: direct:production\n"
        + (f"  update-type: version-update:semver-{kind}\n" if kind else "")
        + "  dependency-group: python\n"
        for name, kind in kinds.items()
    )
    return (
        "Bump the python group\n\n- [Commits](https://example.com)\n\n---\nupdated-dependencies:\n"
        f"{named}...\n\nSigned-off-by: dependabot[bot]"
    )


def commit(text: str, author: str = "dependabot[bot]", committer: str = "web-flow", signed: bool = True) -> Any:
    return {
        "author": {"login": author},
        "committer": {"login": committer},
        "commit": {"message": text, "verification": {"verified": signed}},
    }


def pull(number: int, author: str = "dependabot[bot]", repo: str = REPO, auto: object = None) -> Any:
    return {
        "number": number,
        "user": {"login": author},
        "head": {"sha": f"sha{number}", "repo": {"full_name": repo}},
        "auto_merge": auto,
    }


def test_reads_what_a_commit_updates() -> None:
    assert updates(message(ruff="patch", httpx="minor", odd=None)) == {
        "ruff": "version-update:semver-patch",
        "httpx": "version-update:semver-minor",
        "odd": None,
    }
    assert updates(message(ruff="patch").replace("ruff", '"@types/node"')) == {
        "@types/node": "version-update:semver-patch"
    }
    # Only Dependabot's own block counts, not words like it elsewhere.
    assert updates("- dependency-name: ruff\n  update-type: version-update:semver-patch\n") == {}


@pytest.mark.parametrize(
    ("commits", "why"),
    [
        ([commit(message(ruff="patch", httpx="minor"))], None),
        ([commit(message(ruff="patch", httpx="major"))], "not a minor or patch update: httpx"),
        ([commit(message(ruff=None))], "not a minor or patch update: ruff"),
        ([commit(message(doltlite="patch"))], "it updates doltlite"),
        ([commit("Bump ruff")], "a commit does not say what it updates"),
        ([], "it has no commits"),
        (
            [commit(message(ruff="patch")), commit(message(ruff="patch"), author="someone")],
            "it has a commit that is not Dependabot's own",
        ),
        ([commit(message(ruff="patch"), committer="someone")], "it has a commit that is not Dependabot's own"),
        ([commit(message(ruff="patch"), signed=False)], "it has a commit that is not Dependabot's own"),
        ([{**commit(message(ruff="patch")), "author": None}], "it has a commit that is not Dependabot's own"),
    ],
)
def test_only_dependabots_own_minor_and_patch_updates_merge_themselves(commits: list[Any], why: str | None) -> None:
    assert why_not(commits) == why


def test_turns_on_auto_merge_for_the_commits_it_looked_at() -> None:
    pulls = [
        pull(1),
        pull(2, author="someone"),
        pull(3, repo="someone/catalog"),
        pull(4, auto={"merge_method": "merge"}),
        pull(5),
        pull(6),
    ]
    kinds = {1: "patch", 5: "major", 6: "minor"}
    merged = []

    def run(arguments: list[str]) -> str:
        if arguments[0] == "pr":
            merged.append(arguments)
            if arguments[2] == "6":
                raise subprocess.CalledProcessError(1, arguments, stderr="refusing to allow\na GitHub App\n")
            return ""
        if arguments[1].startswith(f"repos/{REPO}/pulls?"):
            return json.dumps([pulls])
        number = int(arguments[1].split("/")[4])
        # Two pages of commits: one on a later page counts too.
        return json.dumps([[commit(message(httpx="patch"))], [commit(message(ruff=kinds[number]))]])

    assert merge(REPO, run) == [
        "#1: merges once its checks pass",
        "#4: already merges once its checks pass",
        "#5: left for a person: not a minor or patch update: ruff",
        "#6: left for a person: GitHub refused: refusing to allow a GitHub App",
    ]
    assert merged[0] == ["pr", "merge", "1", "--repo", REPO, "--auto", "--merge", "--match-head-commit", "sha1"]
    assert [each[2] for each in merged] == ["1", "6"]
