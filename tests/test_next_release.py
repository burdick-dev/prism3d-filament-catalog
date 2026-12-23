import subprocess
from pathlib import Path

import pytest

from scripts.next_release import CATALOG, PUBLISH, SCHEMA, FormatChanged, last_release, main, next_tag


def git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "-C", str(repo), *identity, *args], check=True, capture_output=True)


def commit(repo: Path, path: str, text: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)
    git(repo, "add", path)
    git(repo, "commit", "-m", f"Change {path}")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository whose last release, catalog-20, is its HEAD."""
    git(tmp_path, "init")
    commit(tmp_path, CATALOG, "first")
    commit(tmp_path, SCHEMA, "CREATE TABLE brands (id);")
    commit(tmp_path, PUBLISH, "--artifact-type application/vnd.burdick-dev.filament-catalog.v9")
    for tag in ("catalog-2026.12.12.4", "catalog-9", "catalog-20"):
        git(tmp_path, "tag", "-a", tag, "-m", tag, "--no-sign")
    return tmp_path


def test_last_release_counts_numbers_and_not_dates() -> None:
    assert last_release(["catalog-9", "catalog-20", "catalog-2026.12.12.4", "v99", "catalog-21-rc"]) == 20
    assert last_release(["catalog-2026.12.12.4"]) is None


def test_a_changed_catalog_is_due_the_next_number(repo: Path) -> None:
    commit(repo, CATALOG, "second")
    assert next_tag(repo) == "catalog-21"


def test_an_unchanged_catalog_is_due_nothing(repo: Path) -> None:
    commit(repo, "README.md", "words")
    assert next_tag(repo) is None


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (SCHEMA, "CREATE TABLE brands (id, name);"),
        (PUBLISH, "--artifact-type application/vnd.burdick-dev.filament-catalog.v10"),
    ],
)
def test_a_changed_format_is_left_to_a_person(repo: Path, path: str, text: str) -> None:
    commit(repo, CATALOG, "second")
    commit(repo, path, text)
    with pytest.raises(FormatChanged, match="since catalog-20"):
        next_tag(repo)


def test_a_publish_change_that_keeps_the_format_is_released(repo: Path) -> None:
    commit(repo, CATALOG, "second")
    commit(repo, PUBLISH, "# faster\n--artifact-type application/vnd.burdick-dev.filament-catalog.v9")
    assert next_tag(repo) == "catalog-21"


def test_missing_tags_stop_the_run(tmp_path: Path) -> None:
    git(tmp_path, "init")
    commit(tmp_path, CATALOG, "first")
    with pytest.raises(ValueError, match="fetched with its tags"):
        next_tag(tmp_path)


def test_main_reports_each_outcome(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    assert main() == 0
    assert capsys.readouterr().out == ""
    commit(repo, CATALOG, "second")
    assert main() == 0
    assert capsys.readouterr().out == "tag=catalog-21\n"
    commit(repo, SCHEMA, "CREATE TABLE brands (id, name);")
    assert main() == 1
    told = capsys.readouterr()
    assert told.out == ""
    assert told.err.startswith("::error::")
