"""Regression coverage for text once missing from the published corpus (#126, #128, #130, #133)."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from check_quality import _UNREPAIRED_ARTICLES  # noqa: E402
from compare_articles import parse_articles  # noqa: E402

REGULATIONS = json.loads((ROOT / "tools/regulations.json").read_text(encoding="utf-8"))["regulations"]


def _stored_text(name):
    path = next(reg["local_path"] for reg in REGULATIONS if reg["name"] == f"한국교원대학교 {name}")
    return (ROOT / path).read_text(encoding="utf-8")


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
    articles = parse_articles(_stored_text(name), title).articles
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
    text = _stored_text("외국인 학생 수학에 관한 규정")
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


RULE = "이 규정은 공포한 날부터 시행한다."
CODE = "이 학칙은 공포한 날부터 시행한다."


# Each 부칙 of the official text in source order: heading without the 부칙 label, first body line.
@pytest.mark.parametrize(
    "name, expected",
    [
        ("설치령", [(" <제34299호, 2024. 3. 12.>", "이 영은 공포한 날부터 시행한다.")]),
        ("총장임용후보자 선정에 관한 규정", [
            ("(규정 제684호, 2019. 8. 7.)", RULE),
            ("(규정 제688호, 2019. 9. 25.)", RULE),
            ("(규정 제809호, 2023. 7. 24.)", RULE),
            ("(규정 제829호, 2024. 2. 29.)", "이 개정 규정은 공포한 날부터 시행한다."),
            ("(규정 제876호, 2026. 2. 26.)", CODE),
        ]),
        ("발전기획위원회 규정", [
            ("", "① (시행일) 이 규정은 1987년 7월 7일부터 시행한다."),
            ("", RULE),
            ("(2001. 9. 1.)", RULE),
            ("", "이 규정은 2006년 3월 1일부터 시행한다."),
            ("(2008. 7. 31.)", RULE),
            ("(규정 제602호, 2016. 6. 2.)", RULE),
            ("(규정 제646호, 2018. 3. 1.) (한국교원대학교 학칙)", "이 규정은 2018년 3월 1일부터 시행한다."),
            ("(규정 제713호, 2020. 9. 10.)", RULE),
        ]),
        ("생명윤리위원회 규정", [("(2014. 6. 3.)", RULE)]),
        ("입학전형관리위원회 및 공정관리대책위원회 규정", [
            ("", "이 규정은 1996. 3. 26.부터 시행한다."),
            ("", "이 규정은 2006년 3월 1일부터 시행한다."),
            ("(2006. 9. 20.)", RULE),
            ("(규정 제461호, 2012. 5. 1.)", RULE),
            ("(규정 제483호, 2012. 11. 26.)", RULE),
            ("(규정 제600호, 2016. 6. 2.)", CODE),
            ("(규정 제646호, 2018. 3. 1.) (한국교원대학교 학칙)", "이 규정은 2018년 3월 1일부터 시행한다."),
            ("(규정 제705호, 2020. 6. 8.)", RULE),
        ]),
        ("부설미호중학교 학칙", [
            ("", "① 본 학칙은 서기 1988년 3월 1일부터 시행한다."),
            ("", "이 학칙은 서기 1997학년도부터 시행한다."),
            ("(2000. 3. 29.)", CODE),
            ("(2001. 9. 1.)", CODE),
            ("(2004. 2. 10.)", CODE),
            ("(2005. 9. 30.)", CODE),
            ("(2007. 9. 1.)", CODE),
            ("(2011. 12. 12.)", CODE),
        ]),
        ("부설고등학교 학칙", [
            ("(1994.3.1)", "① 이 학칙은 1994년 3월 1일부터 시행한다."),
            ("", "① 이 학칙은 1997년 9월 1일부터 시행한다."),
            ("(2000. 3. 29.)", CODE),
            ("(2001. 9. 1.)", CODE),
            ("(2004. 10. 1.)", CODE),
            ("(2007. 9. 1.)", CODE),
            ("(2008. 7. 31.)", CODE),
            ("(2011. 12. 12.)", CODE),
        ]),
        ("사도교육원 규정", [
            ("", "이 규정은 1985년 3월 1일부터 시행한다."),
            ("", RULE),
            ("", "이 규정은 1986년 4 월 28 일부터 시행한다."),
            ("", "이 규정은 1988년 3 월 1 일부터 시행한다."),
            ("", "이 규정은 1988년 9 월 23 일부터 시행한다."),
            ("(2000. 10. 12.)", RULE),
            ("(2001. 9. 1.)", RULE),
            ("(2002. 6. 26)", RULE),
            ("", "이 규정은 2006년 3월1일부터 시행한다."),
            ("(2008. 3. 1)", RULE),
            ("(2008. 7. 31.)", RULE),
            ("(규정 제381호, 2009. 3. 1.)", RULE),
            ("(규정 제460호, 2012. 5. 1.)", RULE),
            ("(규정 제524호, 2013. 9. 5.)", RULE),
            ("(규정 제616호, 2016. 12. 5.)", RULE),
            ("(규정 제652호, 2018. 4. 5.)", RULE),
            ("(규정 제664호, 2018. 12. 7.)", RULE),
            ("(규정 제714호, 2020. 9. 10.)", RULE + " 다만, 제9조제1항의 개정 규정은 2020년 3월 1일부터 적용한다."),
            ("(규정 제727호, 2021. 2. 23.)", "이 규정은 2021년 3월 1일부터 시행한다."),
        ]),
    ],
)
def test_stored_supplementary_provisions(name, expected):
    blocks = re.split(r"^#+ 부칙", _stored_text(name), flags=re.MULTILINE)[1:]
    found = []
    for block in blocks:
        heading, *body = block.splitlines()
        found.append((heading, next((ln.strip() for ln in body if ln.strip() and not ln.startswith("#")), "")))
    assert found == expected


@pytest.mark.parametrize(
    "name, lines",
    [
        ("설치령", [
            "② 제1항의 규정에 의한 단과대학ㆍ대학원 및 학과등에 장을 각각 두되, 단과대학 및 대학원의 장은 교수 또는 부교수로 겸하여 임명하고, 학과등의 장은 교수ㆍ부교수 또는 조교수로 겸하여 임명한다. <개정 2019. 7. 2., 2024. 3. 12.>",
        ]),
        # First supplementary provision, up to the heading of the next one
        ("교육대학원 전문상담교사 인성과정운영 규정", [
            "4. 기타 전문상담교사양성과정 운영에 관한 중요한 사항",
            "### 부칙",
            "### 제1조(시행일)",
            "이 규정은 공포한 날부터 시행한다.",
            "### 제2조(경과조치)",
            "1999학년도 전문상담교사양성과정에 입학하여 이수한 자는 이 규정에 의하여 이수한 것으로 본다.",
            "### 부칙(2003. 10. 1.)",
        ]),
        # Curriculum table and certificate form, up to the last line of the official text
        ("교육대학원 전문상담교사 인성과정운영 규정", [
            "### 별표",
            "전문상담교사양성과정 교육과정",
            "| 구 분 | 이수영역 또는 과목 / 과 목 | 이수영역 또는 과목 / 학 점 | 소요 최저 / 이수 학점 | 비 고 |",
            "|---|---|---|---|---|",
            "| 공통 필수 | 심리검사 / 성격심리 / 특수아 상담 / 집단상담 / 가족상담 / 진로상담 / 상담이론과 실제 | 2-2-0 / 2-2-0 / 2-2-0 / 3-3-0 / 2-2-0 / 2-2-0 / 3-3-0 | 14학점이상 / (6과목이상) |  |",
            "| 공통 필수 | 상담실습 및 사례 연구 |  | 2종이상 사례 및 20시간이상의 실습 |  |",
            "| 초 등 | 이상 심리 / 행동 수정 | 2-2-0 / 2-2-0 | 2과목 4학점 |  |",
            "| 중 등 | 이상 심리 / 행동 수정 | 2-2-0 / 2-2-0 | 2과목 4학점 |  |",
            "### 별지 서식",
            "수료증명서",
            "제 호",
            "| 성 명 |  |",
            "|---|---|",
            "| 주민등록번호 |  |",
            "| 과 정 |  |",
            "| 이 수 기 간 |  |",
            "| 취 득 학 점 |  |",
            "| 비 고 |  |",
            "위 사람은 본교 교육대학원 전문상담교사양성과정의 전과정을 이수하였음을 증명함.",
            "년 월 일",
            "한국교원대학교총장",
        ]),
        # Body paragraphs, with the line before each
        ("생명윤리위원회 규정", [
            "② 전문간사는 위원회의 안건 심의에 관한 사항을 지원한다.",
            "③ 행정간사는 위원회 행정업무 처리 등 관련 업무를 지원한다.",
        ]),
        ("입학전형관리위원회 및 공정관리대책위원회 규정", [
            "5. 대학 입학 정보의 개발과 홍보",
            "② (삭 제)<개정 2020. 6. 8.>",
        ]),
        # Supplementary provisions with more than one paragraph
        ("발전기획위원회 규정", [
            "② (폐지규정) 이 규정 시행과 동시에 종전의 한국교원대학교기획위원회규정은 이를 폐지한다.",
        ]),
        ("발전기획위원회 규정", [
            "①부터 ⑤까지 생략",
            "⑥ 한국교원대학교 발전기획위원회 규정 일부를 다음과 같이 개정한다.",
            "⑦부터 ㉗까지 생략",
        ]),
        ("생명윤리위원회 규정", [
            "이 규정 시행함에 따라 “생명윤리심의위원회 운영 지침”은 폐지하되, 위촉된 위원은 제4조에 의한 위원으로 위촉한 것으로 간주한다.",
        ]),
        ("입학전형관리위원회 및 공정관리대책위원회 규정", [
            "① 한국교원대학교 입학전형관리위원회 및 공정관리대책위원회 규정 일부를 다음과 같이 개정한다.",
            "제3조제2항 중 “입학관리본부장”을 “입학인재관리본부장”으로 한다.",
            "제8조제1항 중 “입학관리과장”을 “입학인재관리과장”으로 한다.",
            "② 생략",
        ]),
        ("입학전형관리위원회 및 공정관리대책위원회 규정", [
            "①부터 ④까지 생략",
            "⑤ 한국교원대학교 입학전형관리위원회 및 공정관리대책위원회 규정 일부를 다음과 같이 개정한다.",
            "제3조제2항 중 “입학인재관리본부장”을 “입학학생처장”으로 하고, “교학처장”을 “기획처장”으로 한다.",
            "⑥부터 ㉗까지 생략",
        ]),
        ("총장임용후보자 선정에 관한 규정", [
            "제14조제1항제3호의 개정 규정은 한국교원대 학교 제13대 총장임용후보자 선거시부터 적용한다.",
        ]),
        ("총장임용후보자 선정에 관한 규정", [
            "①부터 ⑩까지 생략",
            "⑪ 「한국교원대학교 총장임용후보자 선정에 관한 규정」 일부를 다음과 같이 개정한다.",
            "제1조 중 “「한국교원대학교 학칙」 제11조제2항”을 “「한국교원대학교 학칙」 제13조제2항”으로 한다.",
            "⑫부터 ⑭까지 생략",
        ]),
        ("부설미호중학교 학칙", [
            "② 본 학칙은 시행상 필요한 세칙은 학교장이 이를 정한다.",
            "③ 이 학칙 제정 당시의 재학생은 이 학칙을 적용받는 것으로 한다.",
        ]),
        ("사도교육원 규정", [
            "이 규정 시행 이전에 한국교원대학교 생활관 규정 및 사도교육원 규정에 의하여 수행한 행위는 이 규정에 의한 행위로 본다.",
        ]),
        ("사도교육원 규정", [
            "이 규정 시행일부터 한국교원대학교 생활관 규정 및 이 규정 시행 이전의 한국교원대학교 사도교육원 규정은 폐지한다.",
        ]),
    ],
)
def test_stored_paragraph_records(name, lines):
    stored = [ln.strip() for ln in _stored_text(name).splitlines() if ln.strip()]
    assert lines in [stored[i:i + len(lines)] for i in range(len(stored))]
