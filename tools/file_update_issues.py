"""File one GitHub issue per change in a `check_updates.py --json` report.

Usage: python file_update_issues.py REPORT.json
       python file_update_issues.py --close-outdated REPORT.json

Requires an authenticated `gh`. The report repeats a change every week until the pull request with
the index update is merged, so a change whose issue was already filed is skipped, also when a person
closed that issue. A regulation whose Markdown was never created (`local_path` is null) stays a new
regulation when its fileNo changes, and needs no deletion issue when it is removed. The
update-regulations skill reads the titles and body labels, so keep both in sync with it.

`--close-outdated` closes the open change and new-regulation issues whose fileNo is neither in
regulations.json nor on the website, and the open deletion issues whose regulation is in
regulations.json: processing one would delete a current file. It does nothing while the report still holds a changed or
removed fileNo: the index update is then not merged, and its issues are still current.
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
_OUTDATED = "최신 인덱스와 맞지 않아 자동으로 종료합니다."  # marks the issues that close_outdated() closed


class _Kind(NamedTuple):
    """Everything that differs between the kinds of update issue."""

    key: str  # in the check_updates.py report
    prefix: str
    heading: str
    fields: tuple[tuple[str, str], ...]  # (body label, entry field)
    file_no_label: str  # the fileNo the skill processes; "이전 fileNo" is history only
    in_index: bool  # the index or the website holds that fileNo for as long as the issue is current


_KINDS = (
    _Kind("changed", "[규정 변경]", "규정 변경 감지", (
        ("규정명", "name"), ("분류", "section"),
        ("이전 fileNo", "old_file_no"), ("새 fileNo", "new_file_no"),
    ), file_no_label="새 fileNo", in_index=True),
    _Kind("new", "[신규 규정]", "신규 규정 감지", (
        ("규정명", "name"), ("fileNo", "file_no"),
    ), file_no_label="fileNo", in_index=True),
    # The regulation leaves the index with the merge. It is back when the website lists it again.
    _Kind("removed", "[규정 삭제]", "규정 삭제 감지", (
        ("규정명", "name"), ("분류", "section"), ("기존 fileNo", "file_no"),
    ), file_no_label="기존 fileNo", in_index=False),
    _Kind("ambiguous", "[규정 확인]", "같은 이름의 규정이 인덱스에 여러 건 있습니다", (
        ("규정명", "name"), ("fileNo", "file_no"),
    ), file_no_label="fileNo", in_index=True),
)

_CURRENT_FILE_NO = re.compile(rf"\*\*(?:{'|'.join(k.file_no_label for k in _KINDS)})\*\*: *(\d+)")
_INDEXED_PREFIXES = tuple(k.prefix for k in _KINDS if k.in_index)
_DELETION_PREFIXES = tuple(k.prefix for k in _KINDS if not k.in_index)


def _by_required_work(report: dict) -> dict:
    """Group changes for the update skill and unresolved matches for manual review."""
    return {
        "changed": [c for c in report["changed"] if c["local_path"]],
        "new": report["new"] + [
            {"name": c["name"], "file_no": c["new_file_no"]}
            for c in report["changed"] if not c["local_path"]
        ],
        "removed": [r for r in report["removed"] if r["local_path"]],
        # Only a single listed number means multiple missing index entries compete for it.
        "ambiguous": [
            {"name": name, "file_no": numbers[0]}
            for name, numbers in report.get("duplicate_titles", {}).items() if len(numbers) == 1
        ],
    }


def issues_for(report: dict, today: str) -> list[tuple[str, str]]:
    """Return the (title, body) of every issue the report calls for, in filing order."""
    issues = []
    work = _by_required_work(report)
    for kind in _KINDS:
        for entry in work[kind.key]:
            lines = [f"- **{label}**: {entry[field]}" for label, field in kind.fields]
            lines.append(f"- **감지일**: {today}")
            if kind.key == "ambiguous":
                lines.extend(["", "기존 항목을 모두 유지했습니다. 미리보기 본문과 각 항목의 분류를 대조해 주세요."])
            issues.append(
                (f"{kind.prefix} {entry['name']}", "\n".join([f"## {kind.heading}", "", *lines]))
            )
    return issues


def _current_file_no(body: str) -> str | None:
    match = _CURRENT_FILE_NO.search(body)
    return match[1] if match else None


def _issues(state: str, fields: str) -> list[dict]:
    found = subprocess.run(
        ["gh", "issue", "list", "--label", LABEL, "--state", state, "--limit", "1000",
         "--json", fields],
        stdout=subprocess.PIPE, encoding="utf-8", check=True,
    )
    return json.loads(found.stdout)


def _already_filed() -> set[tuple[str, str | None]]:
    """Return the (title, fileNo) of every change that needs no new issue.

    A closed issue counts when it is the newest one with its title. After a newer issue, or after
    close_outdated(), the same fileNo is a new change: the website went back to it.
    """
    filed = set()
    titles = set()
    issues = _issues("all", "number,title,body,state,comments")
    for issue in sorted(issues, key=lambda i: i["number"], reverse=True):
        newest = issue["title"] not in titles
        titles.add(issue["title"])
        outdated = any(_OUTDATED in c["body"] for c in issue["comments"])
        if issue["state"] == "OPEN" or (newest and not outdated):
            filed.add((issue["title"], _current_file_no(issue["body"])))
    return filed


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
    filed = _already_filed()
    for title, body in issues:
        if (title, _current_file_no(body)) in filed:
            print(f"Skip duplicate: {title}", flush=True)
        else:
            subprocess.run(
                ["gh", "issue", "create", "--title", title, "--label", LABEL, "--body", body],
                check=True,
            )


def close_outdated(report: dict, index: dict) -> None:
    """Close the open issues that contradict an index that matches the website."""
    if report["changed"] or report["removed"]:
        print("인덱스 변경이 아직 main 에 병합되지 않아 이슈를 종료하지 않습니다.", flush=True)
        return
    current = {str(r["file_no"]) for r in index["regulations"] + report["new"]}
    # The website lists these too, but the report cannot tell which regulation each one is.
    current |= {str(n) for file_nos in report["duplicate_titles"].values() for n in file_nos}
    # By name, because the regulation can come back with another fileNo.
    withdrawn = {f"{prefix} {r['name']}" for prefix in _DELETION_PREFIXES for r in index["regulations"]}
    for issue in _issues("open", "number,title,body"):
        if issue["title"] in withdrawn:
            reason = "이 규정은 삭제되지 않고 규정 인덱스에 남아 있습니다."
        elif issue["title"].startswith(_INDEXED_PREFIXES):
            file_no = _current_file_no(issue["body"])
            if file_no is None or file_no in current:
                continue
            reason = f"fileNo {file_no} 이(가) 규정 인덱스와 웹사이트에 없습니다."
        else:
            continue
        subprocess.run(
            ["gh", "issue", "close", str(issue["number"]), "--reason", "not planned",
             "--comment", f"{reason} {_OUTDATED} "
                          "같은 규정의 열린 이슈가 있으면 그 이슈를 처리하세요."],
            check=True,
        )


def main() -> None:
    report = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
    if sys.argv[1] == "--close-outdated":
        close_outdated(report, json.loads(INDEX_PATH.read_text(encoding="utf-8")))
        return
    file_issues(report, datetime.now(timezone.utc).strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
