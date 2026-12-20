"""Check the PR description and its own commits, excluding GitHub's test merge."""

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

CREDIT = re.compile(
    r"^\s*(?:[-*]\s+)?(?:🤖\s*)?(?:#{1,6}\s+)?"
    r"(?:co-authored-by:|assisted-by:|generated-by:|"
    r"(?:generated|written|created|assisted|powered|summary) (?:with|by) |"
    r"apply suggestion from )\s*(.*)$",
    re.IGNORECASE,
)
AGENT = re.compile(
    r"\b(?:Claude(?: Code| Opus| Sonnet| Fable| Haiku)|Copilot|ChatGPT|Codex|"
    r"Cursor|Devin AI|Gemini|CodeRabbit|OpenAI|Delta Cloud Runner|AI agent)\b|"
    r"^(?:Claude|Devin|AI|Delta)\s*$|"
    r"<(?:noreply@(?:anthropic\.com|cursor\.com|openai\.com)|runner@delta\.dev)>|\[bot\]",
    re.IGNORECASE,
)


def has_credit(text: str) -> bool:
    for line in text.splitlines():
        match = CREDIT.match(line)
        if match and AGENT.search(match[1]):
            return True
    return False


def violations(body: str | None, base: str, head: str) -> Iterator[str]:
    if has_credit(body or ""):
        yield "PR description"
    log = subprocess.check_output(["git", "log", "--format=%H%x00%B", "-z", f"{base}..{head}", "--"])
    fields = log.decode(errors="replace").removesuffix("\0").split("\0") if log else []
    for sha, message in zip(fields[::2], fields[1::2], strict=True):
        if has_credit(message):
            yield f"commit {sha[:12]}"


if __name__ == "__main__":
    pr = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["pull_request"]
    problems = list(violations(pr["body"], pr["base"]["sha"], pr["head"]["sha"]))
    if problems:
        sys.exit("Remove agent credits from: " + ", ".join(problems))
