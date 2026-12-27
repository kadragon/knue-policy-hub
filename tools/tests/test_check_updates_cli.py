"""Exercise the weekly update CLI with local files and an in-memory HTTP server."""

import json
import sys
from datetime import datetime
from html import escape
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_updates  # noqa: E402


@pytest.fixture
def cli(tmp_path, monkeypatch):
    source_url = "https://regulations.invalid/list"
    records = [
        {"name": f"규정 {number}", "file_no": number, "section": "제1편/제1장",
         "domain": "학사·교육과정", "audience": ["학부생"],
         "local_path": f"규정/규정 {number}.md"}
        for number in range(1, check_updates.MIN_EXPECTED_REGULATIONS + 1)
    ]
    data = {"source_url": source_url, "last_checked": "2026-01-01T00:00:00Z",
            "regulations": records}
    path = tmp_path / "regulations.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(check_updates, "REGULATIONS_PATH", path)
    state = {"web": {r["file_no"]: r["name"] for r in records}, "status": 200}

    def respond(request):
        state["requests"] = state.get("requests", 0) + 1
        assert str(request.url) == source_url
        if state.get("timeout"):
            raise httpx.ReadTimeout("Simulated timeout", request=request)
        links = ['<a href="/other">Ignore</a>', '<a href="?fileNo=9999">Untitled</a>']
        for number, name in state["web"].items():
            for suffix in ("미리보기", "다운로드"):
                links.append(f'<a href="?fileNo={number}" '
                             f'title="{escape(name)} {suffix}[새창]">Open</a>')
        return httpx.Response(state["status"], text="\n".join(links))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        # Keep real response parsing and HTTP status handling; replace only transport.
        monkeypatch.setattr(check_updates.httpx, "get", client.get)

        def run(*args):
            monkeypatch.setattr(sys, "argv", ["check_updates.py", *args])
            check_updates.main()

        yield path, data, state, run


def test_json_report_parses_links_without_writing(cli, capsys):
    path, data, state, run = cli
    before = path.read_bytes()
    del state["web"][1]
    state["web"][101] = "규정 1"
    run("--json")
    report = json.loads(capsys.readouterr().out)
    assert report["web_count"] == len(data["regulations"])
    assert report["stored_count"] == len(data["regulations"])
    assert report["changed"] == [{"name": "규정 1", "old_file_no": 1,
                                  "new_file_no": 101, "section": "제1편/제1장",
                                  "local_path": "규정/규정 1.md"}]
    assert report["new"] == report["removed"] == []
    assert path.read_bytes() == before


def test_update_persists_changes_and_preserves_metadata(cli):
    path, data, state, run = cli
    del state["web"][1]
    del state["web"][2]
    state["web"].update({101: "규정 1", 102: "신규 규정", 103: state["web"].pop(3)})
    run("--update")
    saved = json.loads(path.read_text(encoding="utf-8"))
    by_number = {r["file_no"]: r for r in saved["regulations"]}
    assert by_number[101] == {**data["regulations"][0], "file_no": 101}
    assert by_number[103] == {**data["regulations"][2], "file_no": 103}
    assert 1 not in by_number and 2 not in by_number
    # The quality check rejects an entry without tags and a file, and with it the index pull request.
    assert 102 not in by_number
    assert [r for r in saved["regulations"] if r["file_no"] < 100] == data["regulations"][3:]
    assert saved["source_url"] == data["source_url"]
    assert saved["last_checked"] != data["last_checked"]
    assert datetime.strptime(saved["last_checked"], "%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("new", [{}, {102: "신규 규정"}])
def test_nothing_to_apply_leaves_index_byte_identical(cli, new):
    path, _, state, run = cli
    state["web"].update(new)
    before = path.read_bytes()
    run("--update")
    assert path.read_bytes() == before


@pytest.mark.parametrize("count", [0, check_updates.MIN_EXPECTED_REGULATIONS - 1])
def test_incomplete_list_fails_without_output_or_index_write(cli, capsys, count):
    path, _, state, run = cli
    before = path.read_bytes()
    state["web"] = dict(list(state["web"].items())[:count])
    with pytest.raises(SystemExit) as error:
        run("--json", "--update")
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "너무 적습니다" in captured.err
    assert path.read_bytes() == before


@pytest.mark.parametrize("failure", ["http", "timeout"])
def test_network_failure_cannot_modify_index(cli, capsys, failure):
    path, _, state, run = cli
    before = path.read_bytes()
    state["status"] = 503 if failure == "http" else 200
    state["timeout"] = failure == "timeout"
    with pytest.raises(httpx.HTTPStatusError if failure == "http" else httpx.ReadTimeout):
        run("--json", "--update")
    assert capsys.readouterr().out == ""
    assert path.read_bytes() == before


def test_duplicate_titles_warn_on_stderr_and_do_not_replace_local_entry(cli, capsys):
    path, _, state, run = cli
    before = path.read_bytes()
    del state["web"][1]
    state["web"].update({101: "규정 1", 102: "규정 1"})
    run("--json")
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["duplicate_titles"] == {"규정 1": [101, 102]}
    assert report["changed"] == report["new"] == report["removed"] == []
    assert "중복 노출" in captured.err
    run("--update")
    assert path.read_bytes() == before


@pytest.mark.parametrize("changed", [True, False])
def test_json_update_uses_one_listing(cli, capsys, changed):
    path, _, state, run = cli
    before = path.read_bytes()
    if changed:
        state["web"][101] = state["web"].pop(1)
    run("--json", "--update")
    report = json.loads(capsys.readouterr().out)
    assert state["requests"] == 1
    if changed:
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["regulations"][0]["file_no"] == report["changed"][0]["new_file_no"] == 101
    else:
        assert not report["changed"]
        assert path.read_bytes() == before


def test_revision_targets(cli, monkeypatch, capsys):
    _, data, state, run = cli
    state["web"][101] = state["web"].pop(1)
    del state["web"][2]
    state["web"][102] = "신규 규정"
    expected = data["regulations"][2:]

    def check(rows, workers):
        assert rows == expected
        return [], []

    monkeypatch.setattr(check_updates, "check_revisions", check)
    run("--check-revisions")
    output = capsys.readouterr().out
    assert f"개정일자 대조: {len(expected)}건 검사" in output
    assert "본문 개정 없음" in output


def test_interrupted_update_keeps_the_previous_index(cli, monkeypatch):
    path, _, state, run = cli
    state["web"][101] = state["web"].pop(1)
    before = path.read_bytes()

    def partial_write(data, stream, **kwargs):
        stream.write('{"regulations": [')
        raise OSError("disk full")

    monkeypatch.setattr(json, "dump", partial_write)
    with pytest.raises(OSError, match="disk full"):
        run("--update")
    assert path.read_bytes() == before


def test_unreadable_local_copy_does_not_abort_the_revision_batch(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    import parse_preview

    monkeypatch.setattr(check_updates, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(check_updates, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(parse_preview, "parse_preview", lambda number: "개정 2026. 12. 21.")
    (tmp_path / "broken.md").write_bytes(b"\xff")
    (tmp_path / "valid.md").write_text("제정 2024. 2. 29.", encoding="utf-8")
    records = [{"name": name, "local_path": name, "file_no": number}
               for number, name in enumerate(["broken.md", "valid.md"], start=1)]

    revised, unknown = check_updates.check_revisions(records, workers=1)
    assert [r["file_no"] for r in revised] == [2]
    [failed] = unknown
    assert failed["file_no"] == 1 and "broken.md" in failed["error"]
    assert failed["site_date"] == "2026-12-21"


def test_one_web_number_cannot_replace_two_missing_records(cli, capsys):
    path, data, state, run = cli
    data["regulations"][1].update(name="규정 1", section="제2편/제1장")
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    del state["web"][1], state["web"][2]
    state["web"].update({101: "규정 1", 102: "신규 규정"})
    run("--json", "--update")
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["changed"] == report["removed"] == []
    assert report["new"] == [{"name": "신규 규정", "file_no": 102}]
    assert report["duplicate_titles"] == {"규정 1": [101]}
    assert "규정 1" in captured.err and "101" in captured.err
    assert path.read_bytes() == before


def test_failed_previews_do_not_produce_an_all_clear(cli, monkeypatch, capsys):
    _, _, _, run = cli

    def unavailable(rows, workers):
        return [], [{**row, "local_date": "2026-01-01", "site_date": None, "error": "timeout"}
                    for row in rows]

    monkeypatch.setattr(check_updates, "check_revisions", unavailable)
    run("--check-revisions")
    output = capsys.readouterr().out
    assert "판정 불가" in output and "timeout" in output
    assert "본문 개정 없음" not in output


def test_revision_retry_distinguishes_equal_newer_and_unavailable(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    import parse_preview

    previews = {1: ["개정 2026. 1. 1."], 2: [None, "개정 2026. 2. 1."], 3: [None, None]}

    def preview(number):
        text = previews[number].pop(0)
        if text is None:
            raise TimeoutError("viewer stalled")
        return text

    monkeypatch.setattr(check_updates, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(check_updates, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(parse_preview, "parse_preview", preview)
    records = []
    for number in previews:
        name = f"규정 {number}"
        path = tmp_path / f"{name}.md"
        path.write_text("개정 2026. 1. 1.", encoding="utf-8")
        records.append({"name": name, "file_no": number, "local_path": path.name})

    revised, unknown = check_updates.check_revisions(records, workers=1)
    assert [r["file_no"] for r in revised] == [2]
    [failed] = unknown
    assert failed["file_no"] == 3 and "viewer stalled" in failed["error"]
