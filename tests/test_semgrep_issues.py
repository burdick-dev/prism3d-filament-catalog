import json
import subprocess
from dataclasses import asdict, replace
from html import unescape
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from scripts import semgrep_issues as reporter

SHA = "a" * 40
FINGERPRINT = "b" * 128 + "_0"
MAIN = {
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_EVENT_NAME": "schedule",
    "GH_TOKEN": "fixture",
    "GITHUB_REPOSITORY": "owner/catalog",
    "GITHUB_SHA": SHA,
    "GITHUB_RUN_ID": "12",
}
SOURCE = "first = 'outside the match'\nsecond = '<script>'\nthird = '```'\nfourth = 'outside the match'\n"


def match(severity: str, **extra: object) -> dict[str, object]:
    return {
        "check_id": "python.example",
        "path": "src/example.py",
        "start": {"line": 2},
        "end": {"line": 3},
        "extra": {
            "severity": severity,
            "fingerprint": FINGERPRINT,
            "message": "Validate input @someone [notes](https://example.invalid).",
            "lines": "not read from git",
            "dataflow_trace": "not used in issue",
            "metadata": {
                "category": "security",
                "confidence": "HIGH",
                "vulnerability_class": ["Path Traversal", "Path Traversal"],
                "cwe": ["CWE-22: Path Traversal"],
                "owasp": "A01:2021 - Broken Access Control",
            },
            **extra,
        },
    }


def finding() -> reporter.Finding:
    (result,) = reporter.select_findings({"results": [match("ERROR")]})
    return result


def test_filter_only_keeps_reportable_code_findings() -> None:
    results = [
        match("INFO"),
        match("WARNING"),
        match("MEDIUM"),
        match("HIGH", is_ignored=True),
        match("HIGH", sca_info={}),
        match("HIGH", secret_hash="hash"),
        match("HIGH", validation_state="CONFIRMED_VALID"),
        match("HIGH", metadata={}),
        match("ERROR"),
        match("HIGH"),
        match("CRITICAL", fingerprint="c" * 128 + "_0"),
    ]
    assert [(item.severity, item.fingerprint) for item in reporter.select_findings({"results": results})] == [
        ("high", FINGERPRINT),
        ("critical", "c" * 128 + "_0"),
    ]


@pytest.mark.parametrize("invalid", [{"path": "../outside"}, {"path": "/outside"}, {"start": {"line": True}}])
def test_invalid_source_locations_are_refused(invalid: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="Semgrep"):
        reporter.select_findings({"results": [match("HIGH") | invalid]})


def test_issue_uses_native_bug_type_severity_and_safe_inline_details() -> None:
    issue = finding().issue("owner/catalog", SHA, "12", "second = '<script>'\nthird = '```'")
    body = issue["body"]
    assert isinstance(body, str)
    details, _, explanation, _, code, links, marker = body.split("\n\n")
    assert dict(unescape(line).split(":** ", 1) for line in details.splitlines()) == {
        "- **Severity": "High",
        "- **Location": "src/example.py, lines 2-3",
        "- **Scanned commit": SHA,
        "- **Confidence": "High",
        "- **Vulnerability class": "Path Traversal",
        "- **CWE": "CWE-22: Path Traversal",
        "- **OWASP": "A01:2021 - Broken Access Control",
    }
    assert explanation == (
        "Validate input &#64;someone &#91;notes&#93;&#40;https&#58;&#47;&#47;example&#46;invalid&#41;&#46;"
    )
    assert code.splitlines() == ["    second = '<script>'", "    third = '```'"]
    assert links.split(" · ") == [
        "[Semgrep rule](https://semgrep.dev/r/python.example)",
        "[Workflow run](https://github.com/owner/catalog/actions/runs/12)",
    ]
    assert marker == f"<!-- semgrep-finding: {FINGERPRINT} -->"
    assert (issue["type"], issue["labels"]) == ("Bug", ("semgrep", "high"))


def test_excerpt_reads_only_matched_lines_from_the_scanned_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    file = Path("src/example.py")
    file.parent.mkdir()
    file.write_text(SOURCE, encoding="utf-8")
    subprocess.run(["git", "add", "--", str(file)], check=True)
    identity = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, "commit", "-qm", "fixture"], check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    file.write_text("edited after the scan\n", encoding="utf-8")
    assert reporter.source_excerpt(sha, finding()) == "second = '<script>'\nthird = '```'"
    assert reporter.source_excerpt(sha, replace(finding(), path="untracked.py")) == ""


@pytest.mark.parametrize(
    ("ref", "event"),
    [
        ("refs/pull/3/merge", "pull_request"),
        ("refs/heads/topic", "workflow_dispatch"),
        ("refs/heads/main", "pull_request"),
    ],
)
def test_non_main_or_pr_never_runs_the_reporter(
    ref: str, event: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = Mock()
    monkeypatch.setattr(subprocess, "run", runner)
    env = MAIN | {"GITHUB_REF": ref, "GITHUB_EVENT_NAME": event}
    for command in ("scan", "publish"):
        assert reporter.main([command, str(tmp_path / "report")], env) == 1
    runner.assert_not_called()


@pytest.mark.parametrize(
    ("status", "severity", "artifact"), [(1, "HIGH", True), (0, "WARNING", False), (2, "HIGH", False)]
)
def test_scan_preserves_the_policy_exit_status(
    status: int, severity: str, artifact: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def semgrep(argv: list[str | Path], *, check: bool) -> subprocess.CompletedProcess[str]:
        assert argv[:-1] == ["semgrep", "ci", "--no-suppress-errors", "--json-output"]
        assert not check
        Path(argv[-1]).write_text(json.dumps({"results": [match(severity)]}), encoding="utf-8")
        return subprocess.CompletedProcess(argv, status)

    report = tmp_path / "report"
    outputs = tmp_path / "outputs"
    monkeypatch.setattr(subprocess, "run", semgrep)
    assert reporter.main(["scan", str(report)], MAIN | {"GITHUB_OUTPUT": str(outputs)}) == status
    assert report.exists() == artifact
    assert outputs.exists() == artifact
    if artifact:
        assert outputs.read_text(encoding="utf-8") == "report=true\n"
        (item,) = json.loads(report.read_text(encoding="utf-8"))
        assert reporter.Finding.read(item) == finding()
        assert set(item) == set(asdict(finding()))


def test_publish_deduplicates_closed_issues_and_creates_labels_for_new_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = replace(finding(), first=9, last=9).issue("owner/catalog", "c" * 40, "11", "")
    critical = replace(finding(), fingerprint="c" * 128 + "_0", severity="critical")
    report = tmp_path / "report"
    report.write_text(json.dumps([asdict(finding()), asdict(critical), asdict(critical)]), encoding="utf-8")
    github = Mock(
        side_effect=[
            [[{"body": None}], [{"state": "closed", "body": old["body"]}]],
            [[{"name": "semgrep"}]],
            {},
            {"type": {"name": "Bug"}},
        ]
    )
    source = Mock(return_value="def only_the_match(): pass")
    monkeypatch.setattr(reporter, "gh_json", github)
    monkeypatch.setattr(reporter, "source_excerpt", source)
    assert reporter.main(["publish", str(report)], MAIN) == 0
    calls = github.call_args_list
    assert len(calls) == 4
    assert {"--paginate", "--slurp", "state=all", "labels=semgrep"} <= set(calls[0].args[0])
    assert calls[2].args == (
        ["repos/owner/catalog/labels"],
        {"name": "critical", "color": "b60205", "description": "Critical-severity issue"},
    )
    assert calls[3].args == (
        ["repos/owner/catalog/issues"],
        critical.issue("owner/catalog", SHA, "12", "def only_the_match(): pass"),
    )
    source.assert_called_once_with(SHA, critical)


def test_github_omitting_the_issue_type_is_not_reported_as_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = tmp_path / "report"
    report.write_text(json.dumps([asdict(finding())]), encoding="utf-8")
    github = Mock(side_effect=[[], [[{"name": "semgrep"}, {"name": "High"}]], {"number": 7, "type": None}])
    monkeypatch.setattr(reporter, "gh_json", github)
    monkeypatch.setattr(reporter, "source_excerpt", lambda *_: "")
    assert reporter.main(["publish", str(report)], MAIN) == 1
    assert len(github.call_args_list) == 3


@pytest.mark.parametrize(
    ("token", "main", "expected"),
    [
        ("secret", "true", "python3 scripts/semgrep_issues.py scan /scratch/semgrep-issues.json"),
        ("secret", "false", "semgrep ci --no-suppress-errors"),
        ("", "true", "semgrep scan --config p/python --config p/github-actions --metrics=off --error src .github"),
    ],
)
def test_workflow_selects_the_reporter_only_for_authenticated_main(
    token: str, main: str, expected: str, tmp_path: Path
) -> None:
    workflow = yaml.safe_load(Path(".github/workflows/semgrep.yml").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    assert jobs["publish-issues"]["permissions"] == {"contents": "read", "issues": "write"}
    assert "permissions" not in jobs["semgrep"]
    (scan,) = [step for step in jobs["semgrep"]["steps"] if step.get("id") == "scan"]
    for name in ("python3", "semgrep"):
        bin_file = tmp_path / name
        bin_file.write_text(f'#!/bin/sh\nprintf "%s %s\\n" {name} "$*"\n', encoding="utf-8")
        bin_file.chmod(0o755)
    run = subprocess.run(
        ["/bin/sh", "-eu", "-c", scan["run"]],
        env={"PATH": str(tmp_path), "SEMGREP_APP_TOKEN": token, "REPORT_ISSUES": main, "RUNNER_TEMP": "/scratch"},
        check=True,
        capture_output=True,
        text=True,
    )
    assert run.stdout.strip() == expected
