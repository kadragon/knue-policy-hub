"""File update issues against a recording `gh` stand-in; nothing reaches GitHub."""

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
    state = {"calls": [], "open": set(), "fail": None}

    def run(command, check=False, **_):
        state["calls"].append(command)
        action = " ".join(command[1:3])
        code = 1 if action in ("label create", state["fail"]) else 0
        if check and code:
            raise subprocess.CalledProcessError(code, command)
        found = action == "issue list" and any(t in command[4] for t in state["open"])
        return SimpleNamespace(returncode=code, stdout=f"{int(found)}\n")

    monkeypatch.setattr(file_update_issues.subprocess, "run", run)
    return state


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
    gh["open"].add("[신규 규정] 규정 B")
    file_update_issues.file_issues(REPORT, "2026-12-21")
    created = [c[4] for c in gh["calls"] if c[1:3] == ["issue", "create"]]
    assert created == ["[규정 변경] 규정 A", "[규정 삭제] 규정 C"]
    assert capsys.readouterr().out == "Skip duplicate: [신규 규정] 규정 B\n"


@pytest.mark.parametrize("action,calls", [("issue list", 2), ("issue create", 3)])
def test_gh_failure_stops_filing(gh, action, calls):
    # The workflow pushes the updated index only when this step succeeds.
    gh["fail"] = action
    with pytest.raises(subprocess.CalledProcessError):
        file_update_issues.file_issues(REPORT, "2026-12-21")
    assert gh["calls"][-1][1:3] == action.split()
    assert len(gh["calls"]) == calls
