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


def test_wrong_body_title_names_its_line_unless_it_is_the_official_name():
    text = BODY.replace("---", "한국교원대학교 다른 규정")
    [(line, message)] = check_quality._md_problems(text, NAME)
    assert line == 3 and "본문 규정명 '한국교원대학교 다른 규정'" in message
    assert check_quality._md_problems(text, NAME, "한국교원대학교 다른 규정") == []
