"""Markdown quality gate checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_quality  # noqa: E402

NAME = "한국교원대학교 테스트 규정"
BODY = f"# {NAME}\n\n---\n\n## 제1조(목적)\n" + "이 규정은 시험용이다. " * 10 + "\n"


@pytest.fixture(autouse=True)
def _reset_errors():
    check_quality.ERRORS.clear()
    yield
    check_quality.ERRORS.clear()


def _check(tmp_path: Path, extra: str) -> bool:
    path = tmp_path / "규정.md"
    path.write_text(BODY + extra, encoding="utf-8")
    return check_quality._check_md_file(path, NAME, tmp_path)


def test_clean_file_passes(tmp_path):
    assert not _check(tmp_path, "면적은 25㎡로 한다.\n")


# Manually replaced blocks bypass reformat_regulation._normalize_chars().
@pytest.mark.parametrize("unit", ["m²", "m2", "cm2", "km²"])
def test_unnormalized_area_unit_fails(tmp_path, unit):
    assert _check(tmp_path, f"면적은 25{unit}로 한다.\n")
    assert any("면적 단위" in e for e in check_quality.ERRORS)


@pytest.mark.parametrize("extra", ["", "면적 10m2"])
def test_candidate_quality(tmp_path, monkeypatch, extra):
    path = tmp_path / "new.md"
    path.write_text(BODY + extra, encoding="utf-8")
    index = tmp_path / "regulations.json"
    index.write_text(json.dumps({"regulations": [{"name": NAME, "local_path": None}]}))
    monkeypatch.setattr(check_quality, "REGULATIONS_JSON", index)
    monkeypatch.setattr(check_quality, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["check_quality.py", "--candidate", "new.md", NAME])
    if extra:
        with pytest.raises(SystemExit) as error:
            check_quality.main()
        assert error.value.code == 1
        assert any("면적 단위" in e for e in check_quality.ERRORS)
    else:
        check_quality.main()


@pytest.mark.parametrize("text,expected", [
    (BODY, []),
    (BODY + "가․나․다\n", [(None, "U+2024(ONE DOT LEADER) 2개 — U+00B7(·)로 교체 필요")]),
    (BODY + "부 칙\n", [(None, "부칙 1건이 헤더가 아닌 평문으로 남음 — reformat_regulation.py 로 재생성 필요")]),
    ("짧음", [(None, f"첫 줄이 '# {NAME}'과 다름"),
            (None, "파일 길이 2자 (100자 미만)"), (None, "'## ' 헤더 없음")]),
    (BODY.replace(NAME, f"{NAME} 시행세칙", 1), [(None, f"첫 줄이 '# {NAME}'과 다름")]),
])
def test_each_broken_rule_is_reported_in_order(text, expected):
    assert check_quality._md_problems(text, NAME) == expected


@pytest.mark.parametrize(("extra", "message"), [
    ("제 2 장 시 험\n", "제2장 줄에 헤더가 없음 (평문)"),
    ("제2조 (정의) 시험\n", "제2조 줄에 헤더가 없음 (평문)"),
    ("제1조의2 <삭제>\n", "제1조의2 줄에 헤더가 없음 (평문)"),
    ("제2조 삭제\n", "제2조 줄에 헤더가 없음 (평문)"),
    ("| 제2조(정의) | 시험 |\n|---|---|\n", "제2조 줄에 헤더가 없음 (표)"),
    ("| 제2조(정의) | A\\|B |\n|---|---|\n", "제2조 줄에 헤더가 없음 (표)"),
    ("## 부칙\n\n| 제1조(시행일) | 시험 |\n|---|---|\n", "제1조 줄에 헤더가 없음 (표)"),
    ("| 부칙 |  |\n|---|---|\n| 제 1 조(시행일) | 시험 |\n", "제1조 줄에 헤더가 없음 (표)"),
    ("## 제2조(정의)\n\n## 제4조(위임)\n", "제3조 누락"),
    ("## 제2장 시험\n", "제1장 누락"),
])
def test_lost_article_or_chapter_structure_fails(tmp_path, extra, message):
    assert _check(tmp_path, extra)
    assert any(message in e for e in check_quality.ERRORS)


@pytest.mark.parametrize("extra", [
    "제1조제2항을 삭제한다.\n제3조의 목적을 달성한다.\n제2조 삭제에 따른 조치\n",
    "## 제2조 삭제 <개정 2023. 9. 14.>\n\n## 제3조의2(위임)\n\n## 제3조2(소위원회)\n",
    "## 제2조(대상)\n\n제2조(대상) 원문이 제목을 되풀이한다.\n",  # fileNo 875, 934
    "| 조문 | 과태료 |\n|---|---|\n| 제5조(신고) | 10만원 |\n",
    "| 제5조(신고) | 1회 | 10만원 |\n|---|---|---|\n",
    "## 부칙\n\n제1조(시행일) 시험\n\n## 별표\n\n| 제9조(신고) | 10만원 |\n|---|---|\n",
])
def test_kept_structure_and_body_sentences_pass(tmp_path, extra):
    assert not _check(tmp_path, extra)


def test_known_losses_are_excused_only_for_stored_files(tmp_path, monkeypatch):
    monkeypatch.setitem(check_quality._UNREPAIRED_ARTICLES, NAME, {"제2조"})
    assert not _check(tmp_path, "제2조 <삭제>\n\n## 제3조(위임)\n")
    assert check_quality._check_md_file(tmp_path / "규정.md", NAME, tmp_path, candidate=True)


@pytest.mark.parametrize("title", ["한국교원대학교 다른 규정", f"{NAME} 시행세칙"])
def test_wrong_body_title_names_its_line_unless_it_is_the_official_name(title):
    text = BODY.replace("---", title)
    [(line, message)] = check_quality._md_problems(text, NAME)
    assert line == 3 and f"본문 규정명 '{title}'" in message
    assert check_quality._md_problems(text, NAME, title) == []


@pytest.fixture
def check_index(tmp_path, monkeypatch):
    index = tmp_path / "regulations.json"
    changed = tmp_path / "changed.txt"
    changed.write_text("", encoding="utf-8")
    monkeypatch.setattr(check_quality, "ROOT", tmp_path)
    monkeypatch.setattr(check_quality, "REGULATIONS_JSON", index)
    monkeypatch.setattr(check_quality, "AGENT_PROMPT", tmp_path / "prompt.md")
    monkeypatch.setattr(sys, "argv", ["check_quality.py", "--files-from", str(changed)])
    first = {"name": NAME, "section": "제1편", "file_no": 1, "local_path": "a.md",
             "domain": "학사·교육과정", "audience": ["학부생"]}
    second = {**first, "name": "다른 규정", "file_no": 2, "local_path": "b.md"}
    for entry in (first, second):
        (tmp_path / entry["local_path"]).write_text(BODY.replace(NAME, entry["name"]), encoding="utf-8")

    def run(**overrides):
        index.write_text(json.dumps({"regulations": [first, {**second, **overrides}]}), encoding="utf-8")
        check_quality.main()

    return run


@pytest.mark.parametrize("number", [1, "1", False, 2.0])
def test_index_only_pr_rejects_duplicate_or_non_integer_numbers(check_index, number, capsys):
    check_index()
    with pytest.raises(SystemExit) as error:
        check_index(file_no=number)
    assert error.value.code == 1
    assert "file_no" in capsys.readouterr().out


@pytest.mark.parametrize("path", ["missing.md", "."])
def test_index_only_pr_requires_a_regular_file(check_index, path, capsys):
    with pytest.raises(SystemExit) as error:
        check_index(local_path=path)
    assert error.value.code == 1
    assert "파일 없음" in capsys.readouterr().out


def test_index_only_pr_cannot_assign_one_document_to_two_entries(check_index, capsys):
    with pytest.raises(SystemExit) as error:
        check_index(local_path="a.md")
    assert error.value.code == 1
    assert "a.md" in capsys.readouterr().out


@pytest.mark.parametrize("field,value", [("domain", "기타"), ("audience", [])])
def test_index_only_pr_still_checks_taxonomy(check_index, field, value, capsys):
    with pytest.raises(SystemExit) as error:
        check_index(**{field: value})
    assert error.value.code == 1
    assert field in capsys.readouterr().out
