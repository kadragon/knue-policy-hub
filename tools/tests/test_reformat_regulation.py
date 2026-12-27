"""Source identity and table preservation at the RAW-to-Markdown boundary."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reformat_regulation import main, personal_data_lines, reformat  # noqa: E402

NAME = "한국교원대학교 자체행정감사 규정"


def test_title_spacing_keeps_history_and_discards_repeated_title():
    title = NAME.replace(" ", "")
    result = reformat(f"{title}\n제정 2020. 1. 1.\n{title}\n제1조(목적) 시험\n", NAME)
    assert "제정 2020. 1. 1.\n\n---" in result
    assert result.count(title) == 0
    assert "## 제1조(목적)" in result


@pytest.mark.parametrize("title", ["다른 규정", f"{NAME} 시행세칙", "", "제1조(목적) 시험"])
def test_wrong_or_missing_source_title_fails(title):
    with pytest.raises(ValueError, match="Source title mismatch"):
        reformat(title, NAME)


def test_official_title_is_validated_and_preserved():
    official = "한국교원대학교 정보전산원 규정"
    result = reformat(f"{official}\n제정 2001. 9. 1.\n제1조(목적) 시험", "한국교원대학교 교육정보원 규정", official)
    assert result.startswith("# 한국교원대학교 교육정보원 규정\n\n" + official)
    with pytest.raises(ValueError):
        reformat("한국교원대학교 다른 규정\n제1조(목적) 시험", NAME, official)


def test_appendix_table_passes_through_with_normalized_units():
    table = "| 이름 | 면적 |\n|---|---|\n| 가 | 25m² |"
    result = reformat(f"{NAME}\n제정 2020. 1. 1.\n제1조(목적) 시험\n[별지 제1호 서식]\n{table}\n", NAME)
    assert "## 별지 제1호 서식" in result
    assert table.replace("m²", "㎡") in result


def test_numbered_appendix_suffix_is_not_split_into_a_wrong_heading():
    result = reformat(f"{NAME}\n제1조(목적) 시험\n[별지 제2의2호] 삭제\n", NAME)
    assert "## 별지 제2의2호\n\n삭제" in result
    assert "\n의2호" not in result


def test_history_labeled_as_change_is_preserved():
    result = reformat(f"# {NAME}\n변경 1987. 12. 21.\n제1조(목적) 시험\n", NAME)
    assert "변경 1987. 12. 21.\n\n---" in result


def test_blank_line_between_adjacent_tables_is_kept():
    tables = "| 가 | 나 |\n|---|---|\n| 1 | 2 |\n\n| 다 | 라 |\n|---|---|\n| 3 | 4 |"
    result = reformat(f"{NAME}\n제1조(목적) 시험\n[별표 1]\n{tables}\n", NAME)
    assert tables in result


def test_blank_lines_around_a_table_are_kept():
    body = "1. 학력\n\n| 가 | 나 |\n|---|---|\n| 1 | 2 |\n\n② 다음 항"
    result = reformat(f"{NAME}\n제1조(목적) 시험\n{body}\n", NAME)
    assert body in result


@pytest.mark.parametrize("line", [
    "제2조 <삭제>",
    "제2조 <삭제> <2008. 3. 1.>",
    "제2조 삭제 <개정 2013. 6. 4., 삭제 2019. 8. 7.>",
    "제2조의4 삭제 <신설 2012. 12. 11.><삭제 2021. 4. 21.>",
    "제2조 삭제〈2022. 6. 30〉",
])
def test_deleted_article_without_a_title_gets_its_own_heading(line):
    result = reformat(f"{NAME}\n제1조(목적) 시험\n{line}\n제3조(정의) 시험\n", NAME)
    assert f"\n시험\n\n## {line}\n\n## 제3조(정의)\n" in result


@pytest.mark.parametrize("line", [
    "제5조제1항제4호를 삭제한다.",
    "제4조제1항 중 “시험센터”를 삭제한다.",
    "제2조 삭제에 따른 경과조치는 총장이 정한다.",
    "제5조의 사업근로자에게는 여비를 지급할 수 있다.",
])
def test_body_sentence_that_starts_with_an_article_number_stays_text(line):
    assert f"\n시험\n{line}\n" in reformat(f"{NAME}\n제1조(목적) 시험\n{line}\n", NAME)


def test_chapter_with_spaces_inside_its_number_is_a_chapter_heading():
    # Layout of the live previews of fileNo 872, 882, 930 and 944. Letter spacing in the title stays
    # (docs/editorial-conventions.md).
    result = reformat(f"{NAME}\n제 1 장 총 칙\n제1조(목적) 시험\n제 2 장 재산과 회계\n제2조(재산) 시험\n", NAME)
    assert [ln for ln in result.splitlines() if ln.startswith("#")][1:] == [
        "## 제1장 총 칙", "### 제1조(목적)", "## 제2장 재산과 회계", "### 제2조(재산)",
    ]


@pytest.mark.parametrize(("line", "heading"), [
    ("제7조 (수학의 허가) 시험", "## 제7조(수학의 허가)"),  # fileNo 872, 901, 930, 937
    ("제4조2(연구소) 시험", "## 제4조2(연구소)"),  # fileNo 1599, 895
])
def test_other_article_layouts_of_the_sources_get_a_heading(line, heading):
    result = reformat(f"{NAME}\n제1조(목적) 시험\n{line}\n", NAME)
    assert result.endswith(f"\n시험\n\n{heading}\n\n시험\n")


def test_articles_laid_out_in_a_table_get_headings():
    # Layouts of the live previews of fileNo 875 and 930.
    raw = """제1조(목적) 시험

| 제 2 장 | 입학 |
|---|---|
| 제2조(선발기준) | 서류전형으로 한다. |
| 제3조 (사용) | 다음 각호에 사용한다. |
| 1. | 인력 |

2. 연구
부칙

| 제1조(시행일) | 공포한 날부터 시행한다. |
|---|---|
"""
    assert reformat(f"{NAME}\n{raw}", NAME) == f"""# {NAME}

### 제1조(목적)

시험

## 제2장 입학

### 제2조(선발기준)

서류전형으로 한다.

### 제3조(사용)

다음 각호에 사용한다.
1. 인력

2. 연구

### 부칙

### 제1조(시행일)

공포한 날부터 시행한다.
"""


@pytest.mark.parametrize("header", ["[별표 1]", "## 별표 1", "<별지 제1호 서식>"])
def test_table_of_articles_in_an_attachment_is_content(header):
    table = "| 제5조(신고) | 10만원 |\n|---|---|\n| 제6조(보고) | 20만원 |"
    assert table in reformat(f"{NAME}\n제1조(목적) 시험\n{header}\n과태료\n\n{table}\n", NAME)


def test_sentence_split_into_a_table_is_joined_again():
    # The spacing heuristic makes these from padded prose (fileNo 1605, 1597).
    raw = """| 제2조(변상) ① 소장품을 파손하였을 | 때에는 변상한다. |
|---|---|
| ② 직원이 파손하였을 | 때에도 같다. |
| 부 | 칙(제정 2021. 6. 23.) |
"""
    result = reformat(f"{NAME}\n제1조(목적) 시험\n\n{raw}\n이 규정은 공포한 날부터 시행한다.\n", NAME)
    assert result.endswith(
        "\n## 제2조(변상)\n\n① 소장품을 파손하였을 때에는 변상한다.\n② 직원이 파손하였을 때에도 같다.\n\n"
        "## 부칙(제정 2021. 6. 23.)\n\n이 규정은 공포한 날부터 시행한다.\n"
    )


@pytest.mark.parametrize("table", [
    "| 조문 | 과태료 |\n|---|---|\n| 제5조(신고) | 10만원 |",
    "| 제5조(신고) | 10만원 |\n|---|---|\n| 합계 | 10만원 |",
    "| 제5조(신고) | 1회 | 10만원 |\n|---|---|---|",
    "| 1. | 학사 |\n|---|---|\n| 2. | 석사 |",
])
def test_ordinary_tables_that_mention_articles_are_kept(table):
    assert table in reformat(f"{NAME}\n제1조(목적) 시험\n\n{table}\n", NAME)


LAW_NAME = "한국교원대학교 설치령"


def law_page_header(page):
    return f"| 법제처 | - {page} / 2 - | 국가법령정보센터 |\n|---|---|---|\n\n| {LAW_NAME} |\n|---|\n"


def test_law_site_page_headers_are_dropped():
    # Layout of the live preview of fileNo 868.
    raw = (f"{law_page_header(1)}\n{LAW_NAME}\n[시행 2024. 3. 12.] [대통령령 제34299호]\n"
           f"제1조(목적) 시험\n\n{law_page_header(2)}\n제10조(하부조직) 시험\n")
    assert reformat(raw, LAW_NAME) == (
        f"# {LAW_NAME}\n\n[시행 2024. 3. 12.] [대통령령 제34299호]\n\n---\n\n"
        "## 제1조(목적)\n\n시험\n\n## 제10조(하부조직)\n\n시험\n"
    )


def test_running_title_with_a_full_text_label_is_dropped():
    header = law_page_header(1).replace(f"| {LAW_NAME} |", f"| {LAW_NAME} 전문 |")
    result = reformat(f"{header}\n{LAW_NAME}\n제1조(목적) 시험\n", LAW_NAME)
    assert result == f"# {LAW_NAME}\n\n## 제1조(목적)\n\n시험\n"


def test_wider_table_after_a_page_header_is_kept():
    header = law_page_header(2).split("\n\n")[0]
    table = f"| {LAW_NAME} |  |\n|---|---|"
    result = reformat(f"{LAW_NAME}\n제1조(목적) 시험\n\n{header}\n\n{table}\n", LAW_NAME)
    assert table in result
    assert "법제처" not in result


def test_page_header_does_not_stand_in_for_the_source_title():
    with pytest.raises(ValueError, match="Source title mismatch"):
        reformat(f"{law_page_header(1)}\n한국교원대학교 다른 규정\n제1조(목적) 시험\n", LAW_NAME)


@pytest.mark.parametrize("table", [
    f"| {NAME} |\n|---|",
    "| 043-230-3114 | - 1 / 2 - |\n|---|---|",
    "| 법제처 | - 1 / 2 - | 국가법령정보센터 |\n|---|---|---|\n| 가 | 나 | 다 |",
])
def test_body_tables_that_resemble_a_page_header_are_kept(table):
    assert table in reformat(f"{NAME}\n제1조(목적) 시험\n\n{table}\n", NAME)


@pytest.mark.parametrize(("name", "source_title"), [
    (LAW_NAME, LAW_NAME),
    ("한국교원대학교 교육대학원 전문상담교사 인성과정운영 규정", "한국교원대학교 교육대학원 전문상담교사 양성 과정 운영 규정"),
    ("한국교원대학교 발전기금재단 정관", "定 款"),
])
def test_index_accepts_the_title_of_the_official_document(name, source_title):
    index = Path(__file__).resolve().parents[1] / "regulations.json"
    [entry] = [r for r in json.loads(index.read_text(encoding="utf-8"))["regulations"] if r["name"] == name]
    result = reformat(f"{source_title}\n제1조(목적) 시험\n", entry["name"], entry.get("official_name"))
    assert result.startswith(f"# {entry['name']}\n")


# Every value below is invented.
@pytest.mark.parametrize(("line", "kind"), [
    ("| 이사 | 홍길동 | 가상시 나라구 다라동 12번지의3 |", "주소"),
    ("| 이사 | 홍길동 | 가상시 나라구 마바아파트 101동 202호 |", "주소"),
    ("가상시 나라구 다라로12번길 34", "주소"),
    ("가상특별시 중구 다라대로 34", "주소"),
    ("가상시 나라구 9순환로 1234", "주소"),
    ("가상군 강내면 다라로 34", "주소"),
    ("가상시 나라구 다라동 123", "주소"),
    ("가상시 나라구 다라동 123. 홍길동", "주소"),
    ("가상시 나라면 처리 123", "주소"),
    ("가상시 나라구 다라동 123-4", "주소"),
    ("| 이사 | 가상시 중구 | 다라대로 34 |", "주소"),
    ("주민등록번호 990230-1000000", "주민등록번호"),
    ("주민등록번호 9902301000000", "주민등록번호"),
])
def test_source_with_personal_data_is_written_only_after_confirmation(tmp_path, monkeypatch, capsys, line, kind):
    raw, out = tmp_path / "raw.md", tmp_path / "out.md"
    raw.write_text(f"{NAME}\n제1조(목적) 시험\n{line}\n", encoding="utf-8")
    command = ["reformat_regulation.py", "--raw", str(raw), "--reg-name", NAME, "--out", str(out)]
    monkeypatch.setattr(sys, "argv", command)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2 and not out.exists()
    message = capsys.readouterr().err
    assert f"3행 {kind}" in message and line not in message

    monkeypatch.setattr(sys, "argv", [*command, "--personal-data-confirmed"])
    main()
    assert line in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("raw", [
    "시험\n주민등록번호 990230-\n1000000\n",
    "시험\n주민등록번호 990230-\n1000000. 홍길동\n",
    "시험\n홍길동 가상시 나라구\n다라대로 34\n",
    "시험\n가상시 나라구 다라동\n12. 홍길동\n",
    "시험\n가상시 나라면 처리\n12. 홍길동\n",
])
def test_personal_data_split_over_two_lines_is_found(raw):
    [found] = personal_data_lines(raw)
    assert found.startswith("2~3행 ")


@pytest.mark.parametrize("line", [
    "사무소는 충청북도 청주시 흥덕구 강내면 태성탑연로 250 한국교원대학교에 둔다.",
    "| 주민등록번호 |  |",
    "제19조제2항 및 [별지 제1호 서식]에 따른다.",
    "3. 교재연구를 포함하는 연구 활동\n4. 교육과정에 관한 사항",
])
def test_institution_address_and_blank_form_are_not_personal_data(line):
    assert personal_data_lines(line) == []


@pytest.mark.parametrize("second", [
    "| 제3조(범위) | 둘 |", "|  |  |", "|---|---|\n| 제3조(범위) | 둘", "|---|---|\n| 제3조(범위) | 둘\\|",
])
def test_pipe_lines_without_a_separator_are_not_unwrapped(second):
    lines = f"| 제2조(예시) | 하나 |\n{second}"
    assert lines in reformat(f"{NAME}\n제1조(목적) 시험\n{lines}\n", NAME)


def test_nested_and_unbalanced_titles_keep_their_article_numbers():
    raw = f"{NAME}\n제1조(목적) 시험\n제2조(위원회(이하 위원회) 구성한다\n제3조(가(나(다))) 본문"
    result = reformat(raw, NAME)
    assert "## 제2조(위원회(이하 위원회)\n\n구성한다" in result
    assert "## 제3조(가(나(다)))\n\n본문" in result


def test_raw_cell_boundaries_are_consistent_across_table_formats():
    from reformat_regulation import _flatten_separators

    for row in ("가 | 나", "가 / 나", r"가\|나"):
        assert _flatten_separators(row) == "가 나"


@pytest.mark.parametrize("body", ["같다.1) 첫째", "같다:가) 첫째", "다음 별표 1) 첫째"])
def test_punctuation_before_list_marker_keeps_body_intact(body):
    title = "제2조(위원회(이하 위원회)"
    result = reformat(f"{NAME}\n제1조(목적) 시험\n{title} {body}", NAME)
    assert f"## {title}\n\n{body}" in result


def test_literal_pipe_survives_preview_table_conversion():
    from parse_preview import convert_to_markdown

    raw = convert_to_markdown([
        NAME, "개정 2024. 1. 1.  A|B", "개정 2025. 1. 1.  C|D", "",
        "제1조(목적)  A|B", "제2조(범위)  C|D",
    ])
    result = reformat(raw, NAME)
    assert "## 제1조(목적)\n\nA|B\n\n## 제2조(범위)\n\nC|D" in result
    assert "개정 2024. 1. 1. A|B  \n개정 2025. 1. 1. C|D" in result
