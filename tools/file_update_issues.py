"""File one GitHub issue per change in a `check_updates.py --json` report.

Usage: python file_update_issues.py REPORT.json
       python file_update_issues.py --close-outdated

Requires an authenticated `gh`. A change whose issue is already open is skipped. A regulation whose
Markdown was never created (`local_path` is null) stays a new regulation when its fileNo changes,
and needs no deletion issue when it is removed. The update-regulations skill reads the titles and
body labels, so keep both in sync with it.

`--close-outdated` closes the open change and new-regulation issues whose fileNo is not in
regulations.json. Run it only after the updated index is pushed: until then the old fileNo is still
the recorded one, and the next run could not file a closed issue again.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

LABEL = "regulation-update"
INDEX_PATH = Path(__file__).parent / "regulations.json"


class _Kind(NamedTuple):
    """Everything that differs between the kinds of update issue."""

    key: str  # in the check_updates.py report
    prefix: str
    heading: str
    fields: tuple[tuple[str, str], ...]  # (body label, entry field)
    file_no_label: str  # the fileNo the skill processes; "이전 fileNo" is history only
    in_index: bool  # the index holds that fileNo for as long as the issue is current


_KINDS = (
    _Kind("changed", "[규정 변경]", "규정 변경 감지", (
        ("규정명", "name"), ("분류", "section"),
        ("이전 fileNo", "old_file_no"), ("새 fileNo", "new_file_no"),
    ), file_no_label="새 fileNo", in_index=True),
    _Kind("new", "[신규 규정]", "신규 규정 감지", (
        ("규정명", "name"), ("fileNo", "file_no"),
    ), file_no_label="fileNo", in_index=True),
    # A deletion issue names a fileNo that already left the index, so it is never outdated.
    _Kind("removed", "[규정 삭제]", "규정 삭제 감지", (
        ("규정명", "name"), ("분류", "section"), ("기존 fileNo", "file_no"),
    ), file_no_label="기존 fileNo", in_index=False),
)

_CURRENT_FILE_NO = re.compile(rf"\*\*(?:{'|'.join(k.file_no_label for k in _KINDS)})\*\*: *(\d+)")
_INDEXED_PREFIXES = tuple(k.prefix for k in _KINDS if k.in_index)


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
    for kind in _KINDS:
        for entry in work[kind.key]:
            lines = [f"- **{label}**: {entry[field]}" for label, field in kind.fields]
            lines.append(f"- **감지일**: {today}")
            issues.append(
                (f"{kind.prefix} {entry['name']}", "\n".join([f"## {kind.heading}", "", *lines]))
            )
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


def file_issues(report: dict, today: str) -> None:
    """File the missing issues. Any gh failure on an issue raises.

    A report that calls for no issue makes no gh call, so a week without changes cannot fail here.
    """
    issues = issues_for(report, today)
    if not issues:
        return
    # The label normally exists already, so a failure here is expected.
    subprocess.run(
        ["gh", "label", "create", LABEL, "--color", "d93f0b", "--description", "규정 변경 감지"],
        stderr=subprocess.DEVNULL,
    )
    already_open = {(i["title"], _current_file_no(i["body"])) for i in _open_issues()}
    for title, body in issues:
        if (title, _current_file_no(body)) in already_open:
            print(f"Skip duplicate: {title}", flush=True)
        else:
            subprocess.run(
                ["gh", "issue", "create", "--title", title, "--label", LABEL, "--body", body],
                check=True,
            )


def close_outdated(index: dict) -> None:
    """Close the open issues that ask for a fileNo the index no longer has."""
    indexed = {str(r["file_no"]) for r in index["regulations"]}
    for issue in _open_issues():
        if not issue["title"].startswith(_INDEXED_PREFIXES):
            continue
        file_no = _current_file_no(issue["body"])
        if file_no is None or file_no in indexed:
            continue
        subprocess.run(
            ["gh", "issue", "close", str(issue["number"]), "--reason", "not planned",
             "--comment", f"fileNo {file_no} 이(가) 더 이상 규정 인덱스에 없어 종료합니다. "
                          "같은 규정의 열린 이슈가 있으면 그 이슈를 처리하세요."],
            check=True,
        )


def main() -> None:
    if sys.argv[1] == "--close-outdated":
        close_outdated(json.loads(INDEX_PATH.read_text(encoding="utf-8")))
        return
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    file_issues(report, datetime.now(timezone.utc).strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
