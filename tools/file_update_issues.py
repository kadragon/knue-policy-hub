"""File one GitHub issue per change in a `check_updates.py --json` report.

Usage: python file_update_issues.py REPORT.json

Requires an authenticated `gh`. A change whose issue is already open is skipped. The
update-regulations skill reads the titles and body labels, so keep both in sync with it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

LABEL = "regulation-update"

# (report key, title prefix, body heading, (body label, entry field) lines)
_KINDS = (
    ("changed", "[규정 변경]", "규정 변경 감지", (
        ("규정명", "name"), ("분류", "section"),
        ("이전 fileNo", "old_file_no"), ("새 fileNo", "new_file_no"),
    )),
    ("new", "[신규 규정]", "신규 규정 감지", (
        ("규정명", "name"), ("fileNo", "file_no"),
    )),
    ("removed", "[규정 삭제]", "규정 삭제 감지", (
        ("규정명", "name"), ("분류", "section"), ("기존 fileNo", "file_no"),
    )),
)


def issues_for(report: dict, today: str) -> list[tuple[str, str]]:
    """Return the (title, body) of every issue the report calls for, in filing order."""
    issues = []
    for key, prefix, heading, fields in _KINDS:
        for entry in report[key]:
            lines = [f"- **{label}**: {entry[field]}" for label, field in fields]
            lines.append(f"- **감지일**: {today}")
            issues.append((f"{prefix} {entry['name']}", "\n".join([f"## {heading}", "", *lines])))
    return issues


def _is_open(title: str) -> bool:
    found = subprocess.run(
        ["gh", "issue", "list", "--search", f'"{title}" in:title',
         "--state", "open", "--json", "number", "--jq", "length"],
        stdout=subprocess.PIPE, encoding="utf-8", check=True,
    )
    return int(found.stdout) > 0


def file_issues(report: dict, today: str) -> None:
    """File the missing issues. Any gh lookup or creation failure raises."""
    # The label normally exists already, so a failure here is expected.
    subprocess.run(
        ["gh", "label", "create", LABEL, "--color", "d93f0b", "--description", "규정 변경 감지"],
        stderr=subprocess.DEVNULL,
    )
    for title, body in issues_for(report, today):
        if _is_open(title):
            print(f"Skip duplicate: {title}", flush=True)
            continue
        subprocess.run(
            ["gh", "issue", "create", "--title", title, "--label", LABEL, "--body", body],
            check=True,
        )


def main() -> None:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    file_issues(report, datetime.now(timezone.utc).strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
