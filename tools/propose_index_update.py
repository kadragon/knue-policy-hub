"""Propose the updated regulations.json in one pull request against main.

Usage: python propose_index_update.py REPORT.json

Run it in a checkout of main after `check_updates.py --json --update > REPORT.json`. Requires an
authenticated `gh` and push access. main accepts only checked commits, so the index goes to one bot
branch and a person merges it. The branch is rebuilt from main on every change, which keeps a single
pull request that never conflicts. When the index needs no update, an open pull request is obsolete
and is closed.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BRANCH = "automation/regulations-index"
BASE = "main"
INDEX = "tools/regulations.json"
TITLE = "chore: regulations.json 자동 업데이트"
BOT = ("-c", "user.name=github-actions[bot]",
       "-c", "user.email=github-actions[bot]@users.noreply.github.com")


def _run(*command: str) -> str:
    return subprocess.run(command, stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout


def body_for(report: dict) -> str:
    """Return the pull request text: what changed, and what the reader has to do."""
    lines = ["주간 점검에서 찾은 fileNo 변경을 `tools/regulations.json`에 반영합니다.", ""]
    lines += [f"- 변경: {c['name']} ({c['old_file_no']} → {c['new_file_no']})" for c in report["changed"]]
    lines += [f"- 삭제: {r['name']} ({r['file_no']})" for r in report["removed"]]
    lines += [
        "",
        "## 병합 방법",
        "",
        "1. 아래 병합 상자에서 **Approve workflows to run**을 누릅니다. "
        "자동으로 만든 PR이라 누르기 전에는 필수 검사 `quality`가 시작되지 않습니다.",
        "2. 필수 검사 `quality`와 `GitGuardian Security Checks`가 통과하면 병합합니다.",
        "",
        "병합하면 더 이상 맞지 않는 `regulation-update` 이슈가 자동으로 닫힙니다. "
        "마크다운은 병합한 뒤 `update-regulations` 스킬로 갱신합니다.",
        "",
        "신규 규정은 이 PR에 없습니다. `[신규 규정]` 이슈를 처리할 때 마크다운과 함께 등록합니다.",
        "",
        "병합 전에 변경이 더 생기면 이 PR이 갱신되고 1번을 다시 해야 합니다. "
        "이 브랜치는 자동으로 덮어쓰므로 직접 커밋하지 마세요.",
    ]
    return "\n".join(lines)


def _open_pull_request() -> str | None:
    found = json.loads(_run(
        "gh", "pr", "list", "--head", BRANCH, "--base", BASE, "--state", "open",
        "--json", "number,isCrossRepository",
    ))
    # `--head` also matches a branch of the same name in a fork.
    return next((str(p["number"]) for p in found if not p["isCrossRepository"]), None)


def _proposed_regulations() -> list | None:
    """Return the regulations on the bot branch, or None when the branch does not exist."""
    if not _run("git", "ls-remote", "origin", f"refs/heads/{BRANCH}"):
        return None
    _run("git", "fetch", "--depth=1", "origin", f"refs/heads/{BRANCH}")
    return json.loads(_run("git", "show", f"FETCH_HEAD:{INDEX}"))["regulations"]


def propose(report: dict, today: str) -> None:
    """Open, update or close the index pull request. Any git or gh failure raises."""
    number = _open_pull_request()
    if not _run("git", "status", "--porcelain", "--", INDEX):
        if number:
            _run("gh", "pr", "close", number, "--comment",
                 "main 의 인덱스가 웹사이트와 이미 같아 이 PR이 필요 없습니다.")
        return

    # A push discards the finished checks, so skip it when only `last_checked` differs.
    updated = json.loads(Path(INDEX).read_text(encoding="utf-8"))["regulations"]
    if number is None or _proposed_regulations() != updated:
        _run("git", *BOT, "commit", "-m", f"{TITLE} ({today})", "--", INDEX)
        _run("git", "push", "--force", "origin", f"HEAD:refs/heads/{BRANCH}")
    body = body_for(report)
    if number:
        _run("gh", "api", "--method", "PATCH", f"repos/{{owner}}/{{repo}}/pulls/{number}",
             "-f", f"body={body}")
    else:
        print(_run("gh", "pr", "create", "--head", BRANCH, "--base", BASE,
                   "--title", TITLE, "--body", body), end="")


def main() -> None:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    propose(report, datetime.now(timezone.utc).strftime("%Y-%m-%d"))


if __name__ == "__main__":
    main()
