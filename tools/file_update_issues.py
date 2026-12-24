"""File one GitHub issue per change in a `check_updates.py --json` report.

Usage: python file_update_issues.py REPORT.json

Requires an authenticated `gh`. A change whose issue is already open is skipped. Open issues that
name a fileNo the regulation no longer has are closed once their replacement exists. A regulation
whose Markdown was never created (`local_path` is null) stays a new regulation when its fileNo
changes, and needs no deletion issue when it is removed. The update-regulations skill reads the
titles and body labels, so keep both in sync with it.
"""

from __future__ import annotations

import json
import re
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

_FILE_NO = re.compile(r"fileNo\*\*: *(\d+)")
# The fileNo the skill processes; "이전 fileNo" is history only.
_CURRENT_FILE_NO = re.compile(r"\*\*(?:새 |기존 )?fileNo\*\*: *(\d+)")


def _by_required_work(report: dict) -> dict:
    """Regroup the entries by the work left for the skill, which needs a Markdown file to act on."""
    return {
        "changed": [c for c in report["changed"] if c["local_path"]],
        "new": report["new"] + [
            {"name": c["name"], "file_no": c["new_file_no"]}
            for c in report["changed"] if not c["local_path"]
        ],
        "removed": [r for r in report["removed"] if r["local_path"]],
    }


def issues_for(report: dict, today: str) -> list[tuple[str, str]]:
    """Return the (title, body) of every issue the report calls for, in filing order."""
    issues = []
    work = _by_required_work(report)
    for key, prefix, heading, fields in _KINDS:
        for entry in work[key]:
            lines = [f"- **{label}**: {entry[field]}" for label, field in fields]
            lines.append(f"- **감지일**: {today}")
            issues.append((f"{prefix} {entry['name']}", "\n".join([f"## {heading}", "", *lines])))
    return issues


def _current_file_no(body: str) -> str | None:
    match = _CURRENT_FILE_NO.search(body)
    return match[1] if match else None


def _open_issues() -> list[dict]:
    found = subprocess.run(
        ["gh", "issue", "list", "--label", LABEL, "--state", "open", "--limit", "1000",
         "--json", "number,title,body"],
        stdout=subprocess.PIPE, encoding="utf-8", check=True,
    )
    return json.loads(found.stdout)


def _outdated(report: dict, wanted: set[tuple[str, str | None]], open_issues: list[dict]) -> list[dict]:
    """Return the open issues that the report's changes leave without work to do."""
    # Match the replaced fileNo too: the site can list two regulations under one name.
    # A deletion issue is never matched here, because its file still has to be deleted.
    replaced = {
        (f"{prefix} {entry['name']}", str(entry[field]))
        for key, field in (("changed", "old_file_no"), ("removed", "file_no"))
        for entry in report[key]
        for prefix in ("[규정 변경]", "[신규 규정]")
    }
    wanted_titles = {title for title, _ in wanted}
    outdated = []
    for issue in open_issues:
        title, body = issue["title"], issue["body"]
        if (title, _current_file_no(body)) in wanted:
            continue
        if title in wanted_titles or any((title, number) in replaced for number in _FILE_NO.findall(body)):
            outdated.append(issue)
    return outdated


def file_issues(report: dict, today: str) -> None:
    """File the missing issues and close outdated ones. Any gh failure on an issue raises."""
    # The label normally exists already, so a failure here is expected.
    subprocess.run(
        ["gh", "label", "create", LABEL, "--color", "d93f0b", "--description", "규정 변경 감지"],
        stderr=subprocess.DEVNULL,
    )
    open_issues = _open_issues()
    already_open = {(i["title"], _current_file_no(i["body"])) for i in open_issues}
    wanted = set()
    for title, body in issues_for(report, today):
        key = (title, _current_file_no(body))
        wanted.add(key)
        if key in already_open:
            print(f"Skip duplicate: {title}", flush=True)
        else:
            subprocess.run(
                ["gh", "issue", "create", "--title", title, "--label", LABEL, "--body", body],
                check=True,
            )
    # Close only after the replacements exist, so a failure never loses a change.
    for issue in _outdated(report, wanted, open_issues):
        subprocess.run(
            ["gh", "issue", "close", str(issue["number"]), "--reason", "not planned",
             "--comment", "이 규정의 fileNo 가 다시 바뀌었거나 웹 목록에서 삭제되어 종료합니다. "
                          "같은 규정의 열린 이슈가 있으면 그 이슈를 처리하세요."],
            check=True,
        )


def main() -> None:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    file_issues(report, datetime.now(timezone.utc).strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
