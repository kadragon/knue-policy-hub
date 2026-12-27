"""Propose the index against a local bare remote and a `gh` stand-in; nothing reaches GitHub."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import propose_index_update as tool  # noqa: E402

REPORT = {
    "changed": [{"name": "규정 A", "old_file_no": 1, "new_file_no": 11}],
    "new": [{"name": "규정 B", "file_no": 12}],
    "removed": [{"name": "규정 C", "file_no": 3}],
}


def git(cwd, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args],
                          cwd=cwd, stdout=subprocess.PIPE, encoding="utf-8", check=True)
    return done.stdout.strip()


def index_text(*file_nos, checked="2026-12-14"):
    return json.dumps({"last_checked": checked, "regulations": [{"file_no": n} for n in file_nos]})


class Repo:
    """A remote whose main holds the index, and the pull requests `gh` knows about."""

    def __init__(self, root):
        self.root = root
        self.remote = root / "remote.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.pulls = []
        self.gh_calls = []
        self.runs = 0
        self.commit_to_main(index_text(1, 3))

    def checkout(self):
        self.runs += 1
        work = self.root / f"work{self.runs}"
        # A shallow clone over file://, as actions/checkout makes one.
        git(self.root, "clone", "-q", "--depth=1", self.remote.as_uri(), str(work))
        return work

    def commit_to_main(self, index, extra="a"):
        work = self.checkout()
        (work / "tools").mkdir(exist_ok=True)
        (work / tool.INDEX).write_text(index, encoding="utf-8")
        (work / "other.txt").write_text(extra, encoding="utf-8")
        git(work, "add", ".")
        git(work, "commit", "-qm", "main")
        git(work, "push", "-q", "origin", "HEAD:refs/heads/main")

    def weekly_run(self, monkeypatch, index=None, report=REPORT):
        work = self.checkout()
        if index:
            (work / tool.INDEX).write_text(index, encoding="utf-8")
        monkeypatch.chdir(work)
        tool.propose(report, "2026-12-21")

    def tip(self, branch=tool.BRANCH):
        return git(self.remote, "rev-parse", f"refs/heads/{branch}")

    def gh(self, *args):
        self.gh_calls.append(args[:2])
        if args[:2] == ("pr", "list"):
            return json.dumps([p for p in self.pulls if p["open"]])
        if args[:2] == ("pr", "create"):
            self.pulls.append({"number": 5, "isCrossRepository": False, "open": True,
                               "body": args[args.index("--body") + 1]})
            return "https://example.invalid/pull/5\n"
        if args[:2] == ("pr", "close"):
            self.pulls[-1]["open"] = False
        elif args[0] == "api":
            assert args[3] == "repos/{owner}/{repo}/pulls/5"
            self.pulls[-1]["body"] = args[-1].removeprefix("body=")
        else:
            pytest.fail(f"Unexpected gh call: {args}")
        return ""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = Repo(tmp_path)
    run = tool._run
    monkeypatch.setattr(tool, "_run", lambda *c: repo.gh(*c[1:]) if c[0] == "gh" else run(*c))
    return repo


def test_change_opens_one_pull_request_and_leaves_main_alone(repo, monkeypatch):
    main = repo.tip("main")
    repo.weekly_run(monkeypatch, index_text(11))
    assert repo.tip("main") == main
    assert git(repo.remote, "diff", "--name-only", "main", tool.BRANCH) == tool.INDEX
    assert git(repo.remote, "show", f"{tool.BRANCH}:{tool.INDEX}") == index_text(11)
    [pull] = repo.pulls
    assert "- 변경: 규정 A (1 → 11)\n- 삭제: 규정 C (3)\n" in pull["body"]
    assert "규정 B" not in pull["body"]
    assert pull["body"].index("**Approve workflows to run**") < pull["body"].index("병합합니다")


def test_later_change_updates_the_open_pull_request(repo, monkeypatch):
    repo.weekly_run(monkeypatch, index_text(11))
    repo.commit_to_main(index_text(1, 3, 7), extra="b")
    report = {**REPORT, "changed": [{"name": "규정 A", "old_file_no": 1, "new_file_no": 21}]}
    repo.weekly_run(monkeypatch, index_text(21, 7), report)
    [pull] = repo.pulls
    assert pull["open"] and "(1 → 21)" in pull["body"]
    # Rebuilt from the current main, so the pull request holds the index alone and no conflict.
    assert git(repo.remote, "rev-parse", f"{tool.BRANCH}^") == repo.tip("main")
    assert git(repo.remote, "show", f"{tool.BRANCH}:{tool.INDEX}") == index_text(21, 7)


def test_same_change_a_week_later_keeps_the_finished_checks(repo, monkeypatch):
    repo.weekly_run(monkeypatch, index_text(11))
    tip = repo.tip()
    repo.weekly_run(monkeypatch, index_text(11, checked="2026-12-21"))
    assert repo.tip() == tip
    assert len(repo.pulls) == 1


def test_pull_request_closed_without_a_merge_is_proposed_again(repo, monkeypatch):
    repo.weekly_run(monkeypatch, index_text(11))
    repo.pulls[0]["open"] = False
    repo.weekly_run(monkeypatch, index_text(11))
    assert [p["open"] for p in repo.pulls] == [False, True]


def test_index_that_matches_the_website_closes_the_obsolete_pull_request(repo, monkeypatch):
    repo.weekly_run(monkeypatch, index_text(11))
    tip = repo.tip()
    repo.weekly_run(monkeypatch)
    assert not repo.pulls[0]["open"]
    assert repo.tip() == tip
    repo.gh_calls.clear()
    repo.weekly_run(monkeypatch)
    assert repo.gh_calls == [("pr", "list")]


def test_pull_request_from_a_fork_is_not_ours(repo, monkeypatch):
    repo.pulls.append({"number": 4, "isCrossRepository": True, "open": True, "body": ""})
    repo.weekly_run(monkeypatch, index_text(11))
    assert [p["number"] for p in repo.pulls] == [4, 5]


def test_rejected_push_opens_no_pull_request(repo, monkeypatch):
    hook = repo.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    with pytest.raises(subprocess.CalledProcessError):
        repo.weekly_run(monkeypatch, index_text(11))
    assert repo.pulls == []


def test_same_file_numbers_keep_metadata_edits_from_main(repo, monkeypatch):
    repo.weekly_run(monkeypatch, index_text(11))
    current = json.loads(index_text(1, 3))
    current["regulations"][0]["domain"] = "학사·교육과정"
    repo.commit_to_main(json.dumps(current))
    updated = json.loads(index_text(11))
    updated["regulations"][0]["domain"] = "학사·교육과정"
    repo.weekly_run(monkeypatch, json.dumps(updated))
    assert json.loads(git(repo.remote, "show", f"{tool.BRANCH}:{tool.INDEX}")) == updated
