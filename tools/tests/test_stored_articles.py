"""Regression coverage for missing body articles in the published corpus (#128)."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from check_quality import _UNREPAIRED_ARTICLES  # noqa: E402
from compare_articles import parse_articles  # noqa: E402

REGULATIONS = json.loads((ROOT / "tools/regulations.json").read_text(encoding="utf-8"))["regulations"]


@pytest.mark.parametrize(
    "name, numbers",
    [
        ("총장임용후보자 선정에 관한 규정", range(33, 46)),
        ("발전기획위원회 규정", [7, 8, 9, 10, "10조2", 11, 12, 13]),
        ("생명윤리위원회 규정", range(9, 13)),
        ("입학전형관리위원회 및 공정관리대책위원회 규정", [14]),
        ("사도교육원 규정", ["5조의3"]),
        ("부설미호중학교 학칙", range(21, 24)),
        ("부설고등학교 학칙", [12, 16, "16조의1", 22, 23, 24, 25, 30, 31]),
    ],
)
def test_stored_articles(name, numbers):
    title = f"한국교원대학교 {name}"
    path = ROOT / next(reg["local_path"] for reg in REGULATIONS if reg["name"] == title)
    articles = parse_articles(path.read_text(encoding="utf-8"), title).articles
    expected = [f"제{n}조" if isinstance(n, int) else f"제{n}" for n in numbers]
    assert [key for key in articles if key in expected] == expected
    for key in expected:
        text = articles[key].text
        if key == "제5조의3":
            assert text == "삭제 <2021. 2. 23.>"
        else:
            assert text.partition("\n")[2].strip(), key
    assert title not in _UNREPAIRED_ARTICLES


def test_foreign_student_regulation_is_not_the_graduate_regulation():
    title = "한국교원대학교 외국인 학생 수학에 관한 규정"
    path = ROOT / next(reg["local_path"] for reg in REGULATIONS if reg["name"] == title)
    text = path.read_text(encoding="utf-8")
    version = parse_articles(text, title)
    assert version.title == title
    assert list(version.articles) == [f"제{n}조" for n in range(1, 12)]
    assert "한국교원대학교 학칙 제91조" in version.articles["제1조"].text
    assert "복수학위 편입유학생의 전공이수" in version.articles["제10조"].text
    assert "교환학생의 유학기간 인정" in version.articles["제11조"].text
    assert [line for line in text.splitlines() if line.startswith("## 부칙")] == [
        "## 부칙(규정 제 421호, 2010. 7. 26.)",
        "## 부칙(규정 제477호, 2012. 10. 5.)",
        "## 부칙(규정 제523호, 2013. 9. 5.)",
    ]
    assert text.rstrip().endswith("재학중인 외국인 학생부터 적용한다.")
