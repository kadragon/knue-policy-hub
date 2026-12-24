"""File update issues against a recording `gh` stand-in; nothing reaches GitHub."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import file_update_issues  # noqa: E402

REPORT = {
    "changed": [{"name": "규정 A", "old_file_no": 1, "new_file_no": 11,
                 "section": "제1편/제1장", "local_path": "규정/규정 A.md"}],
    "new": [{"name": "규정 B", "file_no": 12}],
    "removed": [{"name": "규정 C", "file_no": 3, "section": "제2편/제1장"}],
}


@pytest.fixture
def gh(monkeypatch):
    state = {"calls": [], "open": [], "fail": None}

    def run(command, check=False, **_):
        state["calls"].append(command)
        action = " ".join(command[1:3])
        code = 1 if action in ("label create", state["fail"]) else 0
        if check and code:
            raise subprocess.CalledProcessError(code, command)
        # Like GitHub's phrase search, this also returns longer titles.
        found = [i for i in state["open"] if action == "issue list" and i["title"].startswith(command[4].split('"')[1])]
        return SimpleNamespace(returncode=code, stdout=json.dumps(found))

    monkeypatch.setattr(file_update_issues.subprocess, "run", run)
    return state


def open_issue(number, title, body):
    return {"number": number, "title": title, "body": body}


def commands(gh, action):
    return [c for c in gh["calls"] if c[1:3] == ["issue", action]]


def test_bodies_carry_the_labels_the_skill_reads():
    assert file_update_issues.issues_for(REPORT, "2026-12-21") == [
        ("[규정 변경] 규정 A",
         "## 규정 변경 감지\n\n- **규정명**: 규정 A\n- **분류**: 제1편/제1장\n"
         "- **이전 fileNo**: 1\n- **새 fileNo**: 11\n- **감지일**: 2026-12-21"),
        ("[신규 규정] 규정 B",
         "## 신규 규정 감지\n\n- **규정명**: 규정 B\n- **fileNo**: 12\n- **감지일**: 2026-12-21"),
        ("[규정 삭제] 규정 C",
         "## 규정 삭제 감지\n\n- **규정명**: 규정 C\n- **분류**: 제2편/제1장\n"
         "- **기존 fileNo**: 3\n- **감지일**: 2026-12-21"),
    ]


def test_open_issue_is_skipped_and_existing_label_is_tolerated(gh, capsys):
    gh["open"].append(open_issue(7, "[신규 규정] 규정 B", "- **fileNo**: 12\r\n- **감지일**: 2026-12-14"))
    file_update_issues.file_issues(REPORT, "2026-12-21")
    assert [c[4] for c in commands(gh, "create")] == ["[규정 변경] 규정 A", "[규정 삭제] 규정 C"]
    assert commands(gh, "close") == []
    assert capsys.readouterr().out == "Skip duplicate: [신규 규정] 규정 B\n"


def test_newer_file_number_replaces_the_outdated_open_issue(gh):
    title = "[규정 변경] 규정 A"
    outdated = open_issue(7, title, "- **이전 fileNo**: 11\n- **새 fileNo**: 5")
    other = open_issue(8, f"{title} 시행세칙", "- **새 fileNo**: 6")
    gh["open"] += [outdated, other]
    report = {"changed": REPORT["changed"], "new": [], "removed": []}

    file_update_issues.file_issues(report, "2026-12-21")
    [created] = commands(gh, "create")
    assert created[4] == title and "- **새 fileNo**: 11\n" in created[-1]
    assert [c[3] for c in commands(gh, "close")] == ["7"]
    assert gh["calls"].index(created) < gh["calls"].index(commands(gh, "close")[0])

    # A run that failed between the two steps only has the close left to do.
    gh["calls"].clear()
    gh["open"].append(open_issue(9, title, created[-1]))
    file_update_issues.file_issues(report, "2026-12-28")
    assert commands(gh, "create") == []
    assert [c[3] for c in commands(gh, "close")] == ["7"]


@pytest.mark.parametrize("action,calls", [("issue list", 2), ("issue create", 3)])
def test_gh_failure_stops_filing(gh, action, calls):
    # The workflow pushes the updated index only when this step succeeds.
    gh["fail"] = action
    with pytest.raises(subprocess.CalledProcessError):
        file_update_issues.file_issues(REPORT, "2026-12-21")
    assert gh["calls"][-1][1:3] == action.split()
    assert len(gh["calls"]) == calls
