"""File update issues against a recording `gh` stand-in; nothing reaches GitHub."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_updates  # noqa: E402
import file_update_issues  # noqa: E402

REPORT = {
    "changed": [{"name": "규정 A", "old_file_no": 1, "new_file_no": 11,
                 "section": "제1편/제1장", "local_path": "규정/규정 A.md"}],
    "new": [{"name": "규정 B", "file_no": 12}],
    "removed": [{"name": "규정 C", "file_no": 3, "section": "제2편/제1장",
                 "local_path": "규정/규정 C.md"}],
}


@pytest.fixture
def gh(monkeypatch):
    state = {"calls": [], "issues": [], "fail": None}

    def run(command, check=False, **_):
        state["calls"].append(command)
        action = " ".join(command[1:3])
        code = 1 if action in ("label create", state["fail"]) else 0
        if check and code:
            raise subprocess.CalledProcessError(code, command)
        found = [i for i in state["issues"]
                 if i["state"] == "OPEN" or command[command.index("--state") + 1] == "all"
                 ] if action == "issue list" else []
        return SimpleNamespace(returncode=code, stdout=json.dumps(found))

    monkeypatch.setattr(file_update_issues.subprocess, "run", run)
    return state


def open_issue(number, title, body):
    return {"number": number, "title": title, "body": body, "state": "OPEN", "comments": []}


def closed_issue(number, title, body, *comments):
    return {**open_issue(number, title, body), "state": "CLOSED",
            "comments": [{"body": c} for c in comments]}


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
    gh["issues"].append(open_issue(7, "[신규 규정] 규정 B", "- **fileNo**: 12\r\n- **감지일**: 2026-12-14"))
    file_update_issues.file_issues(REPORT, "2026-12-21")
    assert [c[4] for c in commands(gh, "create")] == ["[규정 변경] 규정 A", "[규정 삭제] 규정 C"]
    assert commands(gh, "close") == []
    assert capsys.readouterr().out == "Skip duplicate: [신규 규정] 규정 B\n"


def test_change_closed_by_a_person_is_not_filed_again_before_the_index_merge(gh):
    for number, (title, body) in enumerate(file_update_issues.issues_for(REPORT, "2026-12-14"), 7):
        gh["issues"].append(closed_issue(number, title, body, "처리하지 않습니다."))
    file_update_issues.file_issues(REPORT, "2026-12-21")
    assert commands(gh, "create") == []


@pytest.mark.parametrize("later", ["newer issue", "closed as outdated"])
def test_file_number_the_website_returns_to_is_filed_again(gh, later):
    title = "[신규 규정] 규정 B"
    if later == "newer issue":
        gh["issues"] += [closed_issue(9, title, "- **fileNo**: 13"), closed_issue(7, title, "- **fileNo**: 12")]
    else:
        gh["issues"].append(open_issue(7, title, "- **fileNo**: 12"))
        file_update_issues.close_outdated(report_of(), index_of())
        [close] = commands(gh, "close")
        gh["issues"][0] = closed_issue(7, title, "- **fileNo**: 12", close[close.index("--comment") + 1])
    file_update_issues.file_issues(report_of(new=REPORT["new"]), "2026-12-21")
    assert [c[4] for c in commands(gh, "create")] == [title]


def report_of(**kinds):
    return {"changed": [], "new": [], "removed": [], "duplicate_titles": {}, **kinds}


def index_of(*file_nos):
    return {"regulations": [{"name": f"규정 {n}", "file_no": n} for n in file_nos]}


def closed(gh):
    return [c[3] for c in commands(gh, "close")]


def test_weekly_same_title_conflict_is_reported_once(gh, tmp_path, monkeypatch, capsys):
    index = tmp_path / "regulations.json"
    records = [{"name": "규정 A", "file_no": n, "section": f"제{n}편", "local_path": f"{n}.md"}
               for n in (1, 2)]
    index.write_text(json.dumps({"source_url": "https://example.invalid", "regulations": records}))
    before = index.read_bytes()
    monkeypatch.setattr(check_updates, "REGULATIONS_PATH", index)
    monkeypatch.setattr(check_updates, "MIN_EXPECTED_REGULATIONS", 1)
    monkeypatch.setattr(check_updates, "fetch_web_regulations", lambda url: {101: "규정 A"})
    monkeypatch.setattr(sys, "argv", ["check_updates.py", "--json", "--update"])

    for day in ("2026-12-14", "2026-12-21"):
        check_updates.main()
        report = json.loads(capsys.readouterr().out)
        assert index.read_bytes() == before
        assert report["changed"] == report["new"] == report["removed"] == []
        file_update_issues.file_issues(report, day)
        [created] = commands(gh, "create")
        assert created[4] == "[규정 확인] 규정 A"
        assert "**fileNo**: 101" in created[-1] and "미리보기" in created[-1]
        if not gh["issues"]:
            gh["issues"].append(open_issue(7, created[4], created[-1]))
        file_update_issues.close_outdated(report, {"regulations": records})
        assert closed(gh) == []


def test_multiple_website_numbers_do_not_trigger_an_index_conflict(gh):
    file_update_issues.file_issues(report_of(duplicate_titles={"규정 A": [101, 102]}), "2026-12-21")
    assert gh["calls"] == []


def test_new_conflicting_number_replaces_a_missing_one(gh):
    title = "[규정 확인] 규정 A"
    gh["issues"].append(open_issue(7, title, "- **fileNo**: 101"))
    report = report_of(duplicate_titles={"규정 A": [102]})
    file_update_issues.file_issues(report, "2026-12-21")
    [created] = commands(gh, "create")
    assert created[4] == title and "**fileNo**: 102" in created[-1]
    file_update_issues.close_outdated(report, index_of(1, 2))
    assert closed(gh) == ["7"]


def test_newer_file_number_replaces_the_outdated_open_issue(gh):
    title = "[규정 변경] 규정 A"
    gh["issues"].append(open_issue(7, title, "- **이전 fileNo**: 5\n- **새 fileNo**: 1"))

    file_update_issues.file_issues(report_of(changed=REPORT["changed"]), "2026-12-21")
    [created] = commands(gh, "create")
    assert created[4] == title and "- **새 fileNo**: 11\n" in created[-1]
    gh["issues"].append(open_issue(9, title, created[-1]))

    # Until the index pull request is merged, main still holds the old fileNo.
    file_update_issues.close_outdated(report_of(changed=REPORT["changed"]), index_of(1))
    file_update_issues.close_outdated(report_of(removed=REPORT["removed"]), index_of(1))
    assert closed(gh) == []
    file_update_issues.close_outdated(report_of(), index_of(11))
    assert closed(gh) == ["7"]


@pytest.mark.parametrize("file_no", [3, 33])
def test_deletion_issue_of_a_regulation_that_came_back_is_closed(gh, file_no):
    # The skill would delete the Markdown of a current regulation.
    report = report_of(removed=REPORT["removed"])
    [(title, body)] = file_update_issues.issues_for(report, "2026-12-14")
    gh["issues"].append(open_issue(7, title, body))
    index = {"regulations": [{"name": "규정 C", "file_no": file_no}]}
    file_update_issues.close_outdated(report_of(), index)
    assert closed(gh) == ["7"]

    # A later removal is a new change.
    [close] = commands(gh, "close")
    gh["issues"][0] = closed_issue(7, title, body, close[close.index("--comment") + 1])
    file_update_issues.file_issues(report, "2026-12-28")
    assert [c[4] for c in commands(gh, "create")] == [title]


def test_renumbered_regulation_without_markdown_stays_a_new_regulation_issue(gh):
    title = "[신규 규정] 규정 B"
    gh["issues"].append(open_issue(7, title, "- **fileNo**: 12"))
    report = report_of(changed=[{"name": "규정 B", "old_file_no": 12, "new_file_no": 13,
                                 "section": "", "local_path": None}])

    file_update_issues.file_issues(report, "2026-12-21")
    [created] = commands(gh, "create")
    assert created[4] == title and "- **fileNo**: 13\n" in created[-1]

    gh["issues"].append(open_issue(9, title, created[-1]))
    file_update_issues.close_outdated(report_of(), index_of(13))
    assert closed(gh) == ["7"]


def test_report_without_changes_makes_no_gh_call(gh):
    # The weekly workflow runs this step every week; a gh outage must not stop a quiet one.
    file_update_issues.file_issues(report_of(), "2026-12-21")
    assert gh["calls"] == []


def test_removal_without_markdown_files_no_deletion_issue(gh):
    report = report_of(removed=[{"name": "규정 B", "file_no": 12, "section": "", "local_path": None}])
    file_update_issues.file_issues(report, "2026-12-21")
    assert commands(gh, "create") == []


def test_close_outdated_keeps_indexed_listed_and_deletion_issues(gh, monkeypatch, tmp_path):
    gh["issues"] += [
        open_issue(7, "[규정 변경] 규정 C", "- **이전 fileNo**: 2\r\n- **새 fileNo**: 3\r\n"),
        open_issue(8, "[신규 규정] 규정 B", "- **fileNo**: 12"),
        open_issue(9, "[규정 변경] 규정 A", "- **이전 fileNo**: 1\n- **새 fileNo**: 11"),
        # The site can list another regulation under the same name.
        open_issue(10, "[신규 규정] 규정 C", "- **fileNo**: 30"),
        open_issue(11, "[규정 삭제] 규정 C", "- **기존 fileNo**: 3"),
        open_issue(12, "[규정 변경] 직접 작성", "본문"),
        # A new regulation enters the index with its Markdown, so until then only the site has it.
        open_issue(13, "[신규 규정] 규정 D", "- **fileNo**: 40"),
    ]
    index = tmp_path / "regulations.json"
    index.write_text(json.dumps(index_of(11)), encoding="utf-8")
    report = tmp_path / "report.json"
    report.write_text(json.dumps(report_of(
        new=[{"name": "규정 C", "file_no": 30}], duplicate_titles={"규정 D": [40, 41]},
    )), encoding="utf-8")
    monkeypatch.setattr(file_update_issues, "INDEX_PATH", index)
    monkeypatch.setattr(sys, "argv", ["file_update_issues.py", "--close-outdated", str(report)])
    file_update_issues.main()
    assert closed(gh) == ["7", "8"]
    assert commands(gh, "create") == []


@pytest.mark.parametrize("action,calls", [("issue list", 2), ("issue create", 3)])
def test_gh_failure_stops_filing(gh, action, calls):
    # The workflow proposes the updated index only when this step succeeds.
    gh["fail"] = action
    with pytest.raises(subprocess.CalledProcessError):
        file_update_issues.file_issues(REPORT, "2026-12-21")
    assert gh["calls"][-1][1:3] == action.split()
    assert len(gh["calls"]) == calls


def test_return_to_an_older_open_issue_does_not_file_it_twice(gh):
    title = "[신규 규정] 규정 B"
    gh["issues"] = [open_issue(7, title, "- **fileNo**: 12"),
                    closed_issue(9, title, "- **fileNo**: 13")]
    file_update_issues.file_issues(report_of(new=REPORT["new"]), "2026-12-21")
    assert not commands(gh, "create")


def test_failed_closure_stops_the_weekly_job(gh):
    gh["issues"] = [open_issue(7, "[신규 규정] 규정 B", "- **fileNo**: 12")]
    gh["fail"] = "issue close"
    with pytest.raises(subprocess.CalledProcessError):
        file_update_issues.close_outdated(report_of(), index_of(13))
