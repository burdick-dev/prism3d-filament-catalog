"""Prepare an issue report from Semgrep and publish new findings from main."""

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from string import punctuation
from tempfile import TemporaryDirectory
from textwrap import indent
from typing import Self

from scripts.semgrep_supply_chain import SEVERITY_LABELS, Blocking, Dependency, blocking_advisories, dependency_match

SEVERITY = {"ERROR": "high", "HIGH": "high", "CRITICAL": "critical"}
ISSUE_SEVERITY = r"high|critical|medium|low|unknown"
LABELS = {
    "semgrep": ("5319e7", "Security finding filed by Semgrep"),
    "high": ("d73a4a", "High-severity issue"),
    "critical": ("b60205", "Critical-severity issue"),
    **SEVERITY_LABELS,
}
BUG = "Bug"
FINGERPRINT = r"(?:[a-f0-9]{64}|[a-f0-9]{128})_[0-9]+"
MARKER = re.compile(rf"^<!-- semgrep-finding: ({FINGERPRINT}) -->$", re.MULTILINE)
ESCAPE = str.maketrans({character: f"&#{ord(character)};" for character in punctuation})


def object_fields(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def entries(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("expected a JSON array")
    return value


def checked_text(value: object, pattern: str, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"missing or invalid {field}")
    return value


def short_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join("".join(char if char.isprintable() else " " for char in value).split())
    return text if len(text) <= limit else text[:limit] + "…"


def metadata_values(value: object) -> tuple[str, ...]:
    values = value if isinstance(value, list) else [value]
    return tuple(dict.fromkeys(text for item in values if (text := short_text(item, 160))))[:8]


def line_range(first: object, last: object) -> tuple[int, int]:
    if type(first) is not int or first < 1:
        raise ValueError("invalid start line in Semgrep finding")
    return first, max(first, last) if type(last) is int else first


def relative_path(value: object) -> str:
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("invalid source path in Semgrep finding")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError("expected a repository-relative Semgrep source path")
    return value


@dataclass(frozen=True)
class Finding:
    fingerprint: str
    severity: str
    rule: str
    path: str
    first: int
    last: int
    message: str
    confidence: str
    classes: tuple[str, ...]
    cwe: tuple[str, ...]
    owasp: tuple[str, ...]
    dependency: Dependency | None = None

    @classmethod
    def read(cls, value: object) -> Self:
        fields = object_fields(value)
        first, last = line_range(fields.get("first"), fields.get("last"))
        return cls(
            checked_text(fields.get("fingerprint"), FINGERPRINT, "Semgrep fingerprint"),
            checked_text(fields.get("severity"), ISSUE_SEVERITY, "severity"),
            checked_text(fields.get("rule"), r"[\w.-]+", "Semgrep rule ID"),
            relative_path(fields.get("path")),
            first,
            last,
            short_text(fields.get("message"), 1500),
            short_text(fields.get("confidence"), 16),
            metadata_values(fields.get("classes")),
            metadata_values(fields.get("cwe")),
            metadata_values(fields.get("owasp")),
            Dependency.parse(fields["dependency"]) if fields.get("dependency") is not None else None,
        )

    @property
    def labels(self) -> tuple[str, str]:
        return "semgrep", self.severity

    def issue(self, repo: str, sha: str, run_id: str, excerpt: str) -> dict[str, object]:
        location = f"line {self.first}" if self.first == self.last else f"lines {self.first}-{self.last}"
        if self.dependency:
            subject = f"{self.dependency.package}: {self.dependency.advisory}"
            location_label = "Lockfile"
            reference = f"[Semgrep advisory](https://semgrep.dev/orgs/-/supply-chain/advisories?q={self.rule})"
        else:
            subject = f"{self.rule} in {self.path}:{self.first}"
            location_label = "Location"
            reference = f"[Semgrep rule](https://semgrep.dev/r/{self.rule})"
        details = {
            "Severity": self.severity.title(),
            location_label: f"{self.path}, {location}",
            "Scanned commit": sha,
            "Confidence": self.confidence.title(),
            "Vulnerability class": ", ".join(self.classes),
            "CWE": ", ".join(self.cwe),
            "OWASP": ", ".join(self.owasp),
        }
        if self.dependency:
            details.update(self.dependency.details())
        sections = ["\n".join(f"- **{key}:** {value.translate(ESCAPE)}" for key, value in details.items() if value)]
        if self.message:
            sections.append(f"### Why Semgrep flagged it\n\n{self.message.translate(ESCAPE)}")
        if excerpt and not self.dependency:
            sections.append(f"### Matched code\n\n{indent(excerpt, '    ')}")
        sections += [
            f"{reference} · [Workflow run](https://github.com/{repo}/actions/runs/{run_id})",
            f"<!-- semgrep-finding: {self.fingerprint} -->",
        ]
        title = f"[Semgrep {self.severity.title()}] {subject}"
        return {"title": title[:256], "body": "\n\n".join(sections), "type": BUG, "labels": self.labels}


def code_finding(extra: dict[str, object], metadata: dict[str, object]) -> bool:
    return (
        metadata.get("category") == "security"
        and extra.get("is_ignored") is not True
        and extra.get("sca_info") is None
        and extra.get("secret_hash") is None
        and extra.get("validation_state") in (None, "NO_VALIDATOR")
    )


def _issue_finding(match: dict[str, object], blocked: Blocking) -> Finding | None:
    extra = object_fields(match.get("extra"))
    metadata = object_fields(extra.get("metadata", {}))
    severity = SEVERITY.get(str(extra.get("severity")))
    dependency = dependency_match(match, extra, blocked)
    location: dict[str, object]
    if dependency:
        location = {
            "fingerprint": dependency.details.fingerprint,
            "severity": dependency.severity,
            "path": dependency.lockfile,
            "first": dependency.line,
            "dependency": asdict(dependency.details),
        }
    elif severity and code_finding(extra, metadata):
        location = {
            "fingerprint": extra.get("fingerprint"),
            "severity": severity,
            "path": match.get("path"),
            "first": object_fields(match.get("start")).get("line"),
            "last": object_fields(match.get("end", {})).get("line"),
        }
    else:
        return None
    return Finding.read(
        {
            **location,
            "rule": match.get("check_id"),
            "message": extra.get("message"),
            "confidence": metadata.get("confidence"),
            "classes": metadata.get("vulnerability_class"),
            "cwe": metadata.get("cwe"),
            "owasp": metadata.get("owasp"),
        }
    )


def select_findings(report: object, rendered: str = "") -> list[Finding]:
    blocked = blocking_advisories(rendered)
    findings: dict[str, Finding] = {}
    for result in entries(object_fields(report).get("results")):
        if finding := _issue_finding(object_fields(result), blocked):
            findings.setdefault(finding.fingerprint, finding)
    return list(findings.values())


def scan(report: Path, env: Mapping[str, str]) -> int:
    with TemporaryDirectory() as work:
        raw = Path(work) / "semgrep.json"
        rendered = Path(work) / "semgrep.txt"
        result = subprocess.run(
            ["semgrep", "ci", "--no-suppress-errors", "--json-output", raw, "--text-output", rendered],
            check=False,
        )
        # Preserve Semgrep's exit 1 for blocking findings, but still file those findings.
        if result.returncode not in (0, 1):
            return result.returncode
        findings = select_findings(json.loads(raw.read_text(encoding="utf-8")), rendered.read_text(encoding="utf-8"))
    if findings:
        report.write_text(json.dumps([asdict(finding) for finding in findings]), encoding="utf-8")
        with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as outputs:
            outputs.write("report=true\n")
    return result.returncode


def gh_json(arguments: list[str], payload: dict[str, object] | None = None) -> object:
    argv = ["gh", "api", *arguments]
    if payload is not None:
        argv += ["--method", "POST", "--input", "-"]
    response = subprocess.run(
        argv, input=json.dumps(payload) if payload is not None else None, check=True, capture_output=True, text=True
    )
    return json.loads(response.stdout)


def pages(endpoint: str, *fields: str) -> list[dict[str, object]]:
    query = ["-f", "per_page=100", *(part for field in fields for part in ("-f", field))]
    report = gh_json([endpoint, "--method", "GET", "--paginate", "--slurp", *query])
    return [object_fields(item) for page in entries(report) for item in entries(page)]


def filed_fingerprints(endpoint: str) -> set[str]:
    filed: set[str] = set()
    for issue in pages(endpoint, "state=all", "labels=semgrep"):
        body = issue.get("body")
        if "pull_request" not in issue and isinstance(body, str):
            filed.update(MARKER.findall(body))
    return filed


def ensure_labels(endpoint: str, wanted: set[str]) -> None:
    existing = {str(label.get("name")).casefold() for label in pages(endpoint)}
    for name in sorted(wanted - existing):
        color, description = LABELS[name]
        gh_json([endpoint], {"name": name, "color": color, "description": description})


def source_excerpt(sha: str, finding: Finding) -> str:
    # Use the tracked blob, not the scanner's raw snippet, a checkout path, or a dataflow trace.
    result = subprocess.run(["git", "cat-file", "blob", f"{sha}:{finding.path}"], check=False, capture_output=True)
    if result.returncode or b"\0" in result.stdout:
        return ""
    last = min(finding.last, finding.first + 11)
    lines = result.stdout.decode("utf-8", errors="replace").split("\n")[finding.first - 1 : last]
    clipped = [line[:180] + "…" if len(line) > 180 else line for line in lines]
    if clipped and last < finding.last:
        clipped.append("…")
    return "\n".join(clipped)


def create_issue(endpoint: str, finding: Finding, repo: str, sha: str, run_id: str) -> None:
    excerpt = "" if finding.dependency else source_excerpt(sha, finding)
    issue = finding.issue(repo, sha, run_id, excerpt)
    created = object_fields(gh_json([endpoint], issue))
    returned_type = created.get("type")
    if not isinstance(returned_type, dict) or returned_type.get("name") != BUG:
        raise ValueError(f"GitHub created issue #{created.get('number')} without type {BUG}")


def publish(report: Path, env: Mapping[str, str]) -> None:
    if not env.get("GH_TOKEN"):
        raise ValueError("missing GitHub issue token")
    repo = checked_text(env.get("GITHUB_REPOSITORY"), r"[\w.-]+/[\w.-]+", "GitHub repository")
    sha = checked_text(env.get("GITHUB_SHA"), r"[a-f0-9]{40}", "commit SHA")
    run_id = checked_text(env.get("GITHUB_RUN_ID"), r"[0-9]+", "workflow run ID")
    findings = [Finding.read(item) for item in entries(json.loads(report.read_text(encoding="utf-8")))]
    if not findings:
        return
    endpoint = f"repos/{repo}/issues"
    filed = filed_fingerprints(endpoint)
    pending = {finding.fingerprint: finding for finding in findings if finding.fingerprint not in filed}
    if not pending:
        return
    ensure_labels(f"repos/{repo}/labels", {label for finding in pending.values() for label in finding.labels})
    for finding in pending.values():
        create_issue(endpoint, finding, repo, sha, run_id)


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["scan", "publish"])
    parser.add_argument("report", type=Path)
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    try:
        if env.get("GITHUB_REF") != "refs/heads/main" or env.get("GITHUB_EVENT_NAME") not in {
            "push",
            "schedule",
            "workflow_dispatch",
        }:
            raise ValueError("Semgrep issue reporting requires a scan of main")
        if args.command == "scan":
            return scan(args.report, env)
        publish(args.report, env)
    except subprocess.CalledProcessError as error:
        print(f"Semgrep issue reporting: {error.stderr.strip() or error}", file=sys.stderr)
        return 1
    except (KeyError, OSError, ValueError) as error:
        print(f"Semgrep issue reporting: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
