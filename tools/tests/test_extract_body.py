"""extract_body.js 표 추출 로직 검증.

실제 사이트 대신 로컬 HTML fixture 를 chromium 에 올려 같은 JS 를 돌린다. fixture 는 KNUE
미리보기(HWP 내보내기) 형태를 따른다 — TH 없이 TD 만 쓰고, 셀 안 줄바꿈은 블록/<br> 로 온다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from parse_preview import Block, _run_extractor  # noqa: E402


@pytest.fixture(scope="module")
def extract():
    """(html, file_no) -> extract_body.js 가 뽑은 본문 줄과 표."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()

        def run(html: str, file_no: int | None = None) -> list[Block]:
            page.set_content(html)
            return _run_extractor(page, "document.body", file_no)

        yield run
        browser.close()


def table_lines(blocks: list[Block]) -> list[str]:
    return next(block for block in blocks if isinstance(block, list))


def test_text_and_tables_keep_document_order(extract):
    html = """앞<table><tr><td>가</td><td>나</td></tr></table>뒤
    <table><tr><td> </td></tr><tr></tr></table><p>끝  문단</p>"""
    assert extract(html) == ["앞", ["| 가 | 나 |", "|---|---|"], "뒤", ["|  |", "|---|"], "끝  문단"]


def test_empty_table_does_not_split_text(extract):
    assert extract("<span>앞</span><table></table><span>뒤</span>") == ["앞뒤"]


CASES = [
    pytest.param(
        """<table><tr><td>하 사 관</td><td><span>조</span> <span>직</span></td>
        <td>구  분</td></tr><tr><td>상사</td><td>교수부</td><td>가</td></tr></table>""",
        ["| 하 사 관 | 조 직 | 구 분 |", "|---|---|---|", "| 상사 | 교수부 | 가 |"],
        id="source-inline-letter-spacing-preserved",
    ),
    pytest.param(
        """<table><tr><td>Number</td><td>Letter</td></tr>
        <tr><td><p>2</p><p>3</p><p>4</p></td>
        <td><p>A</p><p>B</p><p>C</p></td></tr></table>""",
        ["| Number | Letter |", "|---|---|", "| 2 / 3 / 4 | A / B / C |"],
        id="single-character-values-not-vertical-labels",
    ),
    pytest.param(
        # 조직 설치 규정 형태: 가로 스팬이 덮은 열은 원점에서 한 번만 찍는다.
        """<table>
          <tr><td colspan="3">조 직</td><td>직 위</td></tr>
          <tr><td colspan="3">교수부</td><td>부장</td></tr>
          <tr><td></td><td colspan="2">교수지원과</td><td>과장</td></tr>
        </table>""",
        [
            "| 조 직 |  |  | 직 위 |",
            "|---|---|---|---|",
            "| 교수부 |  |  | 부장 |",
            "|  | 교수지원과 |  | 과장 |",
        ],
        id="colspan-origin-only",
    ),
    pytest.param(
        # 세로 스팬은 행을 self-contained 하게 두기 위해 반복을 유지한다.
        """<table>
          <tr><td>구분</td><td>값</td></tr>
          <tr><td rowspan="2">가</td><td>1</td></tr>
          <tr><td>2</td></tr>
        </table>""",
        ["| 구분 | 값 |", "|---|---|", "| 가 | 1 |", "| 가 | 2 |"],
        id="rowspan-repeat-kept",
    ),
    pytest.param(
        # 한 셀에 쌓인 값은 textContent 로는 붙어버리므로 ' / ' 로 나눈다.
        """<table>
          <tr><td>등급</td><td>점수</td></tr>
          <tr><td>A</td><td><p>4.50</p><p>4.40-4.49</p></td></tr>
        </table>""",
        ["| 등급 | 점수 |", "|---|---|", "| A | 4.50 / 4.40-4.49 |"],
        id="stacked-values-separated",
    ),
    pytest.param(
        # 단일 문자 런은 세로쓰기이므로 구분자 없이 붙인다.
        """<table>
          <tr><td><p>계</p><p>급</p><p>별</p></td><td>수당</td></tr>
          <tr><td>1호</td><td>100</td></tr>
        </table>""",
        ["| 계급별 | 수당 |", "|---|---|", "| 1호 | 100 |"],
        id="vertical-label-merged",
    ),
    pytest.param(
        # 원문이 이미 쓴 슬래시는 겹치지 않는다.
        """<table>
          <tr><td><p>학술지</p><p>/출판사</p></td><td>비고</td></tr>
          <tr><td>가</td><td>나</td></tr>
        </table>""",
        ["| 학술지/출판사 | 비고 |", "|---|---|", "| 가 | 나 |"],
        id="literal-slash-not-doubled",
    ),
    pytest.param(
        # A punctuation-only piece connects a wrapped label.
        """<table>
          <tr><td><p>대위</p><p>․</p><p>소위</p></td><td>수당</td></tr>
          <tr><td>가</td><td>1</td></tr>
        </table>""",
        ["| 대위․소위 | 수당 |", "|---|---|", "| 가 | 1 |"],
        id="punctuation-piece-glued",
    ),
    pytest.param(
        # 서식의 빈 기입란 스무 줄은 빈 행 한 줄로 축약한다.
        """<table>
          <tr><td>성명</td><td>서명</td></tr>
          <tr><td></td><td></td></tr>
          <tr><td></td><td></td></tr>
          <tr><td></td><td></td></tr>
        </table>""",
        ["| 성명 | 서명 |", "|---|---|", "|  |  |"],
        id="blank-form-rows-collapsed",
    ),
    pytest.param(
        # 그룹 헤더 밴드는 한 행으로 접고, 그룹 라벨은 자식 열마다 남긴다.
        """<table>
          <tr><td rowspan="2">계 급</td><td colspan="3">하사관</td></tr>
          <tr><td>상사</td><td>중사</td><td>하사</td></tr>
          <tr><td>수당</td><td>1</td><td>2</td><td>3</td></tr>
        </table>""",
        [
            "| 계 급 | 하사관 / 상사 | 하사관 / 중사 | 하사관 / 하사 |",
            "|---|---|---|---|",
            "| 수당 | 1 | 2 | 3 |",
        ],
        id="header-band-folded",
    ),
    pytest.param(
        # 밴드 전체를 덮은 row-0 셀은 자식 라벨이 없으므로 원점 열에서만 찍는다
        # (시설 사용료 종합운동장 표의 `구 분` ×4).
        """<table>
          <tr><td rowspan="2" colspan="2">구 분</td><td colspan="2">사용료</td></tr>
          <tr><td>주간</td><td>야간</td></tr>
          <tr><td>운동장</td><td>A</td><td>1</td><td>2</td></tr>
        </table>""",
        [
            "| 구 분 |  | 사용료 / 주간 | 사용료 / 야간 |",
            "|---|---|---|---|",
            "| 운동장 | A | 1 | 2 |",
        ],
        id="full-band-span-origin-only",
    ),
    pytest.param(
        # 데이터 행을 묶는 row-0 rowspan 라벨은 헤더로 접히지 않아야 한다
        # (「1학년」이 헤더에 삼켜지면 데이터 행이 사라진다).
        """<table>
          <tr><td rowspan="2">1학년</td><td>국어</td></tr>
          <tr><td>수학</td></tr>
          <tr><td>2학년</td><td>영어</td></tr>
        </table>""",
        ["| 1학년 | 국어 |", "|---|---|", "| 1학년 | 수학 |", "| 2학년 | 영어 |"],
        id="rowspan-label-not-folded",
    ),
    pytest.param(
        # 위에서 스팬을 받은 열이 섞인 빈 행은 HWP 레이아웃 스페이서이므로 버린다
        # (남기면 스팬 데이터 행이 한 번 더 찍힌다).
        """<table>
          <tr><td>항목</td><td>값</td></tr>
          <tr><td rowspan="2">가</td><td>1</td></tr>
          <tr><td></td></tr>
        </table>""",
        ["| 항목 | 값 |", "|---|---|", "| 가 | 1 |"],
        id="spacer-row-dropped",
    ),
    pytest.param(
        # An overlapping colspan must not erase the rowspan value B.
        """<table>
          <tr><td>구분</td><td>값</td></tr>
          <tr><td>A</td><td rowspan="2">B</td></tr>
          <tr><td colspan="2">C</td></tr>
        </table>""",
        ["| 구분 | 값 |", "|---|---|", "| A | B |", "| C | B |"],
        id="colspan-skips-rowspan-slot",
    ),
    pytest.param(
        # 셀 안 파이프는 표 구조를 깨지 않도록 이스케이프한다.
        """<table>
          <tr><td>구분</td><td>값</td></tr>
          <tr><td>가|나</td><td>다</td></tr>
        </table>""",
        ["| 구분 | 값 |", "|---|---|", r"| 가\|나 | 다 |"],
        id="pipe-escaped",
    ),
]


@pytest.mark.parametrize("html,expected", CASES)
def test_table_markdown(extract, html: str, expected: list[str]):
    assert table_lines(extract(html)) == expected


@pytest.mark.parametrize("tag", ["p", "div"])
def test_confirmed_header_label_only(extract, tag):
    pieces = f"<{tag}>입학인재</{tag}><{tag}>관리과</{tag}>"
    html = f"""<table><tr><td>{pieces}</td><td><p>합격</p><p>불합격</p></td></tr>
    <tr><td>{pieces}</td><td><p>4.50</p><p>4.40-4.49</p></td></tr></table>"""
    assert table_lines(extract(html, 1693)) == [
        "| 입학인재관리과 | 합격 / 불합격 |", "|---|---|",
        "| 입학인재 / 관리과 | 4.50 / 4.40-4.49 |",
    ]


def test_unconfirmed_or_changed_label_keeps_separator(extract):
    html = """<table><tr><td><p>입학인재</p><p>관리과</p></td>
    <td><p>입학인재</p><p>관리과장</p></td></tr></table>"""
    assert table_lines(extract(html))[0] == "| 입학인재 / 관리과 | 입학인재 / 관리과장 |"
    assert table_lines(extract(html, 1693))[0] == (
        "| 입학인재관리과 | 입학인재 / 관리과장 |"
    )
