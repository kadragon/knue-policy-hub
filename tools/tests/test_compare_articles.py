"""Article-by-article comparison of two regulation Markdown versions."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import compare_articles  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
OLD = FIXTURES / "article_diff_old.md"
NEW = FIXTURES / "article_diff_new.md"


def _rows(page: str) -> list[str]:
    return re.findall(r'<tr class="(added|deleted|modified)">', page)


def _md(*articles: str, appendix: str = "") -> str:
    return "# 규정\n\n---\n\n" + "\n".join(articles) + appendix


def _compare(old: str, new: str, tmp_path: Path) -> str:
    (tmp_path / "old.md").write_text(old, encoding="utf-8")
    (tmp_path / "new.md").write_text(new, encoding="utf-8")
    return compare_articles.compare_files(tmp_path / "old.md", tmp_path / "new.md")


def test_fixture_pair_shows_only_modified_and_added():
    page = compare_articles.compare_files(OLD, NEW)
    assert _rows(page) == ["modified", "added"]
    assert "4년으로 한다" in page and "5년으로 한다" in page
    assert "제3조의2" in page and "복학하여야" in page


def test_unchanged_articles_and_appendix_are_not_listed():
    page = compare_articles.compare_files(OLD, NEW)
    for unchanged in ("시험용 조문 비교", "일반휴학", "총장이 따로 정한다"):
        assert unchanged not in page
    # 부칙 reuses 제1조/제2조 and its 제1조 text differs between the versions.
    assert "시행일" not in page and "경과조치" not in page
    assert "2024년 3월 1일" not in page
    assert "부칙·별표·별지는 비교 대상에서 제외" in page


def test_page_states_it_is_a_review_aid():
    page = compare_articles.compare_files(OLD, NEW)
    assert "공식 신구조문대비표를 대체하지 않습니다" in page


def test_article_with_branch_number_is_paired(tmp_path):
    old = _md("### 제3조(휴학)\n\n휴학한다.\n", "### 제3조의2(복학)\n\n복학한다.\n")
    new = _md("### 제3조(휴학)\n\n휴학한다.\n", "### 제3조의2(복학)\n\n복학하여야 한다.\n")
    page = _compare(old, new, tmp_path)
    assert _rows(page) == ["modified"]
    assert "제3조의2" in page


def test_spaced_branch_number_matches_compact_one(tmp_path):
    old = _md("### 제3조의 2(복학)\n\n복학한다.\n")
    new = _md("### 제3조의2(복학)\n\n복학한다.\n")
    assert _rows(_compare(old, new, tmp_path)) == []


@pytest.mark.parametrize("number", [6, 10])
def test_renumbered_article_is_delete_plus_add(tmp_path, number):
    old = _md("### 제5조(위임)\n\n총장이 정한다.\n")
    new = _md(f"### 제{number}조(위임)\n\n총장이 정한다.\n")
    assert _rows(_compare(old, new, tmp_path)) == ["deleted", "added"]


def test_deleted_article(tmp_path):
    old = _md("### 제1조(목적)\n\n목적이다.\n", "### 제2조(정의)\n\n정의한다.\n")
    new = _md("### 제1조(목적)\n\n목적이다.\n")
    page = _compare(old, new, tmp_path)
    assert _rows(page) == ["deleted"]
    row = re.findall(r'<tr class="deleted">.*?</tr>', page, re.S)[0]
    assert "(정의)" in row and row.endswith('<td class="text"></td></tr>')


def test_whitespace_only_difference_is_not_a_change(tmp_path):
    old = _md("### 제1조(목적)\n\n이 규정은   목적이다.  \n")
    new = _md("### 제1조(목적)\n\n\n이 규정은 목적이다.\n")
    assert _rows(_compare(old, new, tmp_path)) == []


def test_title_change_is_a_modification(tmp_path):
    old = _md("### 제1조(목적)\n\n같은 본문이다.\n")
    new = _md("### 제1조(취지)\n\n같은 본문이다.\n")
    assert _rows(_compare(old, new, tmp_path)) == ["modified"]


def test_articles_after_appendix_are_skipped_until_next_chapter(tmp_path):
    old = _md("### 제1조(목적)\n\n본문.\n", appendix="\n### 부칙\n\n#### 제9조(경과)\n\n옛 문구.\n")
    new = _md("### 제1조(목적)\n\n본문.\n", appendix="\n### 부칙\n\n#### 제9조(경과)\n\n새 문구.\n")
    assert _rows(_compare(old, new, tmp_path)) == []


def test_html_escapes_source_text(tmp_path):
    old = _md("### 제1조(목적)\n\n본문.\n")
    new = _md("### 제1조(목적)\n\n<script>alert(1)</script> & <b>굵게</b>\n")
    page = _compare(old, new, tmp_path)
    assert "<script>" not in page and "<b>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;" in page


def test_duplicate_number_is_reported_and_other_articles_still_compared(tmp_path):
    dup = ("### 제1조(목적)\n\n가.\n", "### 제1조(삭제)\n\n삭제\n")
    old = _md(*dup, "### 제2조(정의)\n\n옛 정의.\n")
    new = _md(*dup, "### 제2조(정의)\n\n새 정의.\n")
    page = _compare(old, new, tmp_path)
    assert _rows(page) == ["modified"]
    assert "번호가 중복되어 짝을 맞출 수 없는 조문은 비교하지 않았습니다: 제1조" in page


@pytest.mark.parametrize("duplicated_in", ["이전", "이후"])
def test_number_duplicated_in_one_file_is_left_out_on_both_sides(tmp_path, duplicated_in):
    # 제1조 heads two articles in one file and one in the other.
    twice = ("### 제1조(목적)\n\n가.\n", "### 제1조(정의)\n\n나.\n")
    once = twice[:1]
    old_dup, new_dup = (twice, once) if duplicated_in == "이전" else (once, twice)
    old = _md(*old_dup, "### 제2조(위임)\n\n옛 위임.\n")
    new = _md(*new_dup, "### 제2조(위임)\n\n새 위임.\n")
    page = _compare(old, new, tmp_path)
    assert _rows(page) == ["modified"]
    assert (
        f"{duplicated_in} 파일에서 번호가 중복되어 짝을 맞출 수 없는 조문은 비교하지 않았습니다: 제1조"
        in page
    )


@pytest.mark.parametrize("duplicated_in", ["old", "new", "both"])
def test_empty_table_does_not_claim_uncompared_articles_are_unchanged(tmp_path, duplicated_in):
    once = _md("### 제1조(목적)\n\n가.\n", "### 제2조(위임)\n\n같다.\n")
    twice = _md("### 제1조(목적)\n\n나.\n", "### 제1조(정의)\n\n다.\n", "### 제2조(위임)\n\n같다.\n")
    old = once if duplicated_in == "new" else twice
    new = once if duplicated_in == "old" else twice
    page = _compare(old, new, tmp_path)
    assert _rows(page) == []
    assert "바뀐 조문이 없습니다." not in page
    assert "비교한 조문에는 바뀐 내용이 없습니다. 번호가 중복된 조문은 비교하지 않았습니다." in page
    assert "바뀐 조문이 없습니다." in _compare(once, once, tmp_path)


def test_unformatted_input_is_rejected():
    with pytest.raises(ValueError, match="no body articles found"):
        compare_articles.parse_articles("제1조(목적) 이 규정은...\n", "raw.md")


@pytest.mark.parametrize(("legacy", "number"), [
    ("제2조2(예시) ① 이전 내용", "제2조2"),
    ("| 제3조(예시) ① 이전 | 내용 |\n|---|---|\n| ② 다음 | 내용 |", "제3조"),
    ("| 제3조(예시) | 이전 내용 |\n|---|---|\n| 부 | 칙 |\n시행 문구", "제3조"),
])
def test_legacy_article_change(legacy, number):
    before = "### 제2조(항목)\n본문\n"
    if "부 | 칙" in legacy:
        before *= 2  # A duplicated predecessor must not hide this edit.
    old = _md(before, legacy)
    new = old.replace("이전", "이후").replace("시행 문구", "다른 시행 문구")
    [change] = compare_articles.diff_articles(
        compare_articles.parse_articles(old, "old"), compare_articles.parse_articles(new, "new")
    )
    assert (change.kind, change.number) == ("수정", number)
    assert "시행 문구" not in change.old


@pytest.mark.parametrize(("legacy", "formatted"), [
    ("| 제2장 | 예시 |\n|---|---|\n| 제3조(예시) | 내용 |", "## 제2장 예시\n### 제3조(예시)\n내용"),
    ("## 제2장 예시\n제3조(가(나)) ① 내용\n#### 세부\n상세",
     "## 제2장 예시\n### 제3조(가(나))\n① 내용\n#### 세부\n상세"),
    ("## 제2장 예시\n| 제3조(가(나)) | 내용 |\n|---|---|\n#### 세부\n상세",
     "## 제2장 예시\n### 제3조(가(나))\n내용\n#### 세부\n상세"),
    ("제2조2(예시) ① 내용", "### 제2조2(예시)\n① 내용"),
    ("| 제3조(예시) ① 첫 | 내용 |\n|---|---|\n| ② 다음 | 내용 |", "### 제3조(예시)\n① 첫 내용\n② 다음 내용"),
    ("| 제3조(예시) | 내용 |\n|---|---|\n| 부 | 칙 |\n시행 문구", "### 제3조(예시)\n내용\n### 부칙"),
])
def test_legacy_article_matches_heading(legacy, formatted, tmp_path):
    before = "### 제2조(항목)\n본문\n"
    assert _rows(_compare(_md(before, legacy), _md(before, formatted), tmp_path)) == []


def test_amendment_in_layout_table_does_not_start_appendix():
    text = _md("### 제1조(항목)", "| 제2조(가) | 내용 |\n|---|---|\n"
               "| [별표 1] 중 | 문구를 바꾼다. |\n| 제3조(나) | 내용 |", "### 제4조(다)")
    version = compare_articles.parse_articles(text, "sample")
    assert list(version.articles) == ["제1조", "제2조", "제3조", "제4조"]
    assert "[별표 1] 중 문구를 바꾼다." in version.articles["제2조"].text


def test_citations_to_headed_articles_preserve_the_whole_table():
    body = ("제2조(정의) ①에 따른 자\n제5조(예시) ①에 따른 자\n"
            "| 제1조(가) | 설명 |\n|---|---|\n| 제2조(정의) | 설명 |\n뒤")
    text = _md("### 제1조(가)", "### 제3조(대비)", body, "### 제2조(정의)")
    version = compare_articles.parse_articles(text, "sample")
    assert list(version.articles) == ["제1조", "제3조", "제2조"]
    assert version.articles["제3조"].text.endswith(body)


def test_pipe_lines_without_a_table_separator_keep_both_lines():
    lines = "| 제2조(예시) | 하나 |\n| 제3조(예시) | 둘 |"
    version = compare_articles.parse_articles(_md("### 제1조(항목)", lines), "sample")
    assert version.articles["제1조"].text.endswith(lines)


def test_references_and_content_tables_stay_in_their_article():
    text = _md("### 제1조(항목)\n제2조(정의)에 따른다.\n제1조(항목) ① 반복\n"
               "| 조문 | 내용 |\n|---|---|\n| 제2조(정의) | 예시 |\n"
               "### 부칙\n제1조2(예시) ① 부록")
    version = compare_articles.parse_articles(text, "sample")
    assert list(version.articles) == ["제1조"]
    assert version.articles["제1조"].text.endswith("| 제2조(정의) | 예시 |")


def test_deleted_article_without_a_title_is_its_own_article(tmp_path):
    before = "### 제50조(휴학)\n\n휴학한다.\n"
    old = _md(before, "제51조 <삭제>\n", "### 제52조(복학)\n\n복학한다.\n")
    new = _md(before, "제51조 <삭제> <2008. 3. 1.>\n", "### 제52조(복학)\n\n복학한다.\n")
    [change] = compare_articles.diff_articles(
        compare_articles.parse_articles(old, "old"), compare_articles.parse_articles(new, "new")
    )
    assert (change.kind, change.number) == ("수정", "제51조")
    assert (change.old, change.new) == ("<삭제>", "<삭제> <2008. 3. 1.>")


def test_deleted_article_pairs_across_plain_line_and_heading(tmp_path):
    old = _md("### 제8조(휴학)\n\n휴학한다.\n", "제9조 삭제<2019. 8. 29.>\n")
    new = _md("### 제8조(휴학)\n\n휴학한다.\n", "### 제9조 삭제<2019. 8. 29.>\n")
    assert _rows(_compare(old, new, tmp_path)) == []


def test_deletion_sentence_stays_in_its_article(tmp_path):
    old = _md("### 제8조(휴학)\n\n휴학한다.\n")
    new = _md("### 제8조(휴학)\n\n휴학한다.\n제5조제1항제4호를 삭제한다.\n")
    assert _rows(_compare(old, new, tmp_path)) == ["modified"]


def test_unformatted_input_with_a_deleted_article_is_rejected():
    with pytest.raises(ValueError, match="no body articles found"):
        compare_articles.parse_articles("제1조(목적) 시험\n제2조 삭제\n제3조(정의) 시험\n", "raw.md")


def test_malformed_number_is_not_truncated_to_the_article_before_it(tmp_path):
    old = _md("### 제10조(위원회)\n\n같다.\n", "### 제10조2(소위원회)\n\n소위원회 본문.\n")
    new = _md("### 제10조(위원회)\n\n같다.\n", "### 제10조의2(소위원회)\n\n소위원회 본문.\n")
    # 제10조2 neither collides with 제10조 nor leaks into it, and the corrected number
    # is not presumed to be the same article.
    assert _rows(_compare(old, new, tmp_path)) == ["deleted", "added"]


def test_trailing_attachment_does_not_modify_last_article(tmp_path):
    old = _md("### 제1조(목적)\n\n본문.\n", appendix="\n## [붙임] 목록\n\n옛 표\n")
    new = _md("### 제1조(목적)\n\n본문.\n", appendix="\n## [붙임] 목록\n\n새 표\n")
    assert _rows(_compare(old, new, tmp_path)) == []


def test_deeper_subheading_stays_inside_its_article(tmp_path):
    old = _md("### 제1조(요금)\n\n#### 가. 기본\n\n1000원\n")
    new = _md("### 제1조(요금)\n\n#### 가. 기본\n\n2000원\n")
    assert _rows(_compare(old, new, tmp_path)) == ["modified"]


def test_ignore_whitespace_skips_rewrapped_article_only_when_enabled(tmp_path):
    old = _md("### 제3조(휴학)\n\n학생은 질병으로 인하여\n휴학할 수 있다.\n")
    new = _md("### 제3조(휴학)\n\n학생은 질병으로\n인하여 휴학할 수 있다.\n")
    (tmp_path / "old.md").write_text(old, encoding="utf-8")
    (tmp_path / "new.md").write_text(new, encoding="utf-8")
    default = compare_articles.compare_files(tmp_path / "old.md", tmp_path / "new.md")
    assert _rows(default) == ["modified"]
    assert "줄바꿈·띄어쓰기 차이는 무시했습니다" not in default
    ignored = compare_articles.compare_files(tmp_path / "old.md", tmp_path / "new.md", True)
    assert _rows(ignored) == []
    assert "줄바꿈·띄어쓰기 차이는 무시했습니다(띄어쓰기나 항·호 구분 줄바꿈만 바뀐 개정은 표시되지 않음)" in ignored


def test_ignore_whitespace_still_catches_text_change_and_keeps_original_lines(tmp_path):
    old = _md("### 제3조(휴학)\n\n학생은 질병으로 인하여\n휴학할 수 있다.\n")
    new = _md("### 제3조(휴학)\n\n학생은 질병으로\n인하여 휴학하여야 한다.\n")
    (tmp_path / "old.md").write_text(old, encoding="utf-8")
    (tmp_path / "new.md").write_text(new, encoding="utf-8")
    ignored = compare_articles.compare_files(tmp_path / "old.md", tmp_path / "new.md", True)
    assert _rows(ignored) == ["modified"]
    assert "학생은 질병으로 인하여\n휴학할 수 있다." in ignored
    assert "학생은 질병으로\n인하여 휴학하여야 한다." in ignored


def test_cli_ignore_whitespace_flag(tmp_path, capsys):
    (tmp_path / "old.md").write_text(_md("### 제3조(휴학)\n\n가 나\n다 라\n"), encoding="utf-8")
    (tmp_path / "new.md").write_text(_md("### 제3조(휴학)\n\n가\n나 다 라\n"), encoding="utf-8")
    args = [str(tmp_path / "old.md"), str(tmp_path / "new.md")]
    assert compare_articles.main(args + ["--ignore-whitespace"]) == 0
    assert _rows(capsys.readouterr().out) == []
    assert compare_articles.main(args) == 0
    assert _rows(capsys.readouterr().out) == ["modified"]


def test_ignore_whitespace_skips_spacing_only_change(tmp_path):
    old = _md("### 제3조(휴학)\n\n휴학한다.<개정 2020.1.1.>\n")
    new = _md("### 제3조(휴학)\n\n휴학한다. <개정 2020.1.1.>\n")
    (tmp_path / "old.md").write_text(old, encoding="utf-8")
    (tmp_path / "new.md").write_text(new, encoding="utf-8")
    paths = (tmp_path / "old.md", tmp_path / "new.md")
    assert _rows(compare_articles.compare_files(*paths)) == ["modified"]
    assert _rows(compare_articles.compare_files(*paths, True)) == []


def test_cli_writes_utf8_html(tmp_path, capsys):
    out = tmp_path / "diff.html"
    assert compare_articles.main([str(OLD), str(NEW), "--out", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert _rows(page) == ["modified", "added"]
    assert capsys.readouterr().out == ""


def test_cli_missing_file_exits_nonzero(tmp_path, capsys):
    assert compare_articles.main([str(tmp_path / "nope.md"), str(NEW)]) == 1
    assert "error:" in capsys.readouterr().err


def test_cli_unformatted_input_exits_nonzero(tmp_path, capsys):
    raw = tmp_path / "raw.md"
    raw.write_text("제1조(목적) 이 규정은...\n", encoding="utf-8")
    assert compare_articles.main([str(raw), str(NEW)]) == 1
    assert "no body articles found" in capsys.readouterr().err


def test_cli_refuses_to_overwrite_an_input(tmp_path, capsys):
    new = tmp_path / "new.md"
    original = NEW.read_text(encoding="utf-8")
    new.write_text(original, encoding="utf-8")
    assert compare_articles.main([str(OLD), str(new), "--out", str(new)]) == 1
    assert new.read_text(encoding="utf-8") == original
    assert "refusing to overwrite" in capsys.readouterr().err


def test_cli_unwritable_out_exits_nonzero(tmp_path, capsys):
    out = tmp_path / "missing-dir" / "diff.html"
    assert compare_articles.main([str(OLD), str(NEW), "--out", str(out)]) == 1
    assert "error:" in capsys.readouterr().err


def test_regenerating_nested_article_titles_does_not_create_a_body_change():
    from reformat_regulation import reformat

    article = "제2조(대상(학생) 및 기간) ① 본문"
    legacy = _md("## 제1조(목적)\n시험", article)
    regenerated = reformat(f"규정\n제1조(목적) 시험\n{article}", "규정")
    assert compare_articles.diff_articles(
        compare_articles.parse_articles(legacy, "old"),
        compare_articles.parse_articles(regenerated, "new"),
    ) == []


@pytest.mark.parametrize("marker", ["1)", "가)"])
def test_list_markers_do_not_complete_an_unbalanced_article_title(marker):
    from reformat_regulation import reformat

    title = "제2조(위원회(이하 위원회)"
    body = f"다음 각 호와 같다. {marker} 첫째"
    legacy = _md("## 제1조(목적)\n시험", f"{title} ① {body}")
    version = compare_articles.parse_articles(legacy, "old")
    assert version.articles["제2조"].text == f"(위원회(이하 위원회)\n① {body}"
    result = reformat(f"규정\n제1조(목적) 시험\n{title} {body}", "규정")
    assert f"## {title}\n\n{body}" in result


@pytest.mark.parametrize("reference", ["별표 1", "별지 12", "별표 1·2", "별표 1-2", "별표 1, 2", "가·나",
                                        "별표 1, 별지 2", "별표 1 및 별표 2"])
def test_nested_title_ending_in_attachment_number(reference):
    from reformat_regulation import reformat

    title = f"(대상(학생) 및 {reference})"
    result = reformat(f"규정\n제1조(목적) 시험\n제2조{title} 본문", "규정")
    assert f"## 제2조{title}\n\n본문" in result

    legacy = _md("## 제1조(목적)\n시험", f"제2조{title} ① 본문")
    assert compare_articles.parse_articles(legacy, "old").articles["제2조"].text == f"{title}\n① 본문"


def test_identical_articles_in_different_regulations_warn_the_reader(tmp_path):
    old = _md("### 제1조(목적)\n\n같은 내용이다.\n")
    new = old.replace("# 규정", "# 다른 규정")
    page = _compare(old, new, tmp_path)
    assert "두 파일의 규정명이 다릅니다" in page
    assert "규정 / 다른 규정" in page


def test_multiple_attachments_keep_legacy_edits_under_their_own_number():
    title = "제2조(대상(학생) 및 별표 1, 별지 2)"
    legacy = _md("## 제1조(목적)\n시험", f"{title} ① 이전")
    updated = legacy.replace("이전", "이후")
    [change] = compare_articles.diff_articles(
        compare_articles.parse_articles(legacy, "old"),
        compare_articles.parse_articles(updated, "new"),
    )
    assert change.number == "제2조"


def test_literal_pipe_does_not_merge_a_layout_table_into_the_previous_article():
    old = _md("## 제1조(목적)\n시험", "| 제2조(선택) | A\\|B |\n|---|---|\n| 제3조(범위) | 내용 |")
    new = _md("## 제1조(목적)\n시험", "## 제2조(선택)\nA|B\n## 제3조(범위)\n내용")
    assert compare_articles.diff_articles(
        compare_articles.parse_articles(old, "old"),
        compare_articles.parse_articles(new, "new"),
    ) == []


def test_deleted_citations(tmp_path, monkeypatch, capsys):
    old = tmp_path / "old.md"
    new = tmp_path / "new.md"
    hit = "「규정」 제12조의2제1항에 따른다."
    retained = f"### 제12조(대상)\n{hit}"
    old.write_text(_md(retained, "### 제12조의2(절차)"), encoding="utf-8")
    new.write_text(_md(retained), encoding="utf-8")
    (tmp_path / "other.md").write_text(
        f"# 지침\n「규정」 제12조\n「다른 규정」 제12조의2\n{hit}\n「규정」제12조의20\n",
        encoding="utf-8",
    )
    (tmp_path / "unlisted.md").write_text(hit, encoding="utf-8")
    monkeypatch.setattr(compare_articles, "ROOT", tmp_path)
    (tmp_path / "tools").mkdir()
    # Different index names ensure only file identity excludes the two inputs.
    entries = [
        {"name": "이전 규정", "local_path": "old.md"},
        {"name": "이후 규정", "local_path": "new.md"},
        {"name": "지침", "local_path": "other.md"},
    ]
    (tmp_path / "tools/regulations.json").write_text(json.dumps({"regulations": entries}), encoding="utf-8")
    assert compare_articles.main([str(old), str(new), "--check-citations"]) == 0
    report = capsys.readouterr().out
    assert report.splitlines()[1:] == ["제12조의2", f"  other.md:4: {hit}"]


@pytest.mark.parametrize("remaining", ["내용", "(단서 내용은 유지한다)"])
def test_citation_stubs(tmp_path, monkeypatch, remaining):
    old = _md("### 제25조(보증인)\n내용", "### 제26조(기타)\n내용",
              "### 제5조의2(내용)", "### 제27조(내용)", "### 제28조(과목)", "### 제38조(전과)\n전과한다.", "### 제51조(내용)",
              "### 제52조(삭제)", "### 제53조", "### 제53조", "### 제54조")
    new = _md("### 제25조(보증인)\n(삭제 2000. 3. 29.)", f"### 제26조(기타)\n(삭제 2000. 3. 29.)\n{remaining}",
              "### 제5조의2 삭제 <개정 2023. 9. 14.>", "### 제27조(삭제)",
              "### 제28조(초과 신청 과목의 삭제)", "### 제38조(전과)\n<삭제 2019. 3. 1.>", "제51조 <삭제>", "### 제52조 삭제",
              "### 제54조", "### 제54조")
    assert _rows(_compare(old, new, tmp_path)) == ["modified"] * 8
    monkeypatch.setattr(compare_articles, "ROOT", tmp_path)
    (tmp_path / "tools").mkdir()
    entries = [{"name": "가ㆍ나", "local_path": "self.md"}, {"name": "지침", "local_path": "other.md"}]
    (tmp_path / "tools/regulations.json").write_text(json.dumps({"regulations": entries}), encoding="utf-8")
    (tmp_path / "self.md").write_text("「가·나」제51조", encoding="utf-8")
    (tmp_path / "other.md").write_text("「가ㆍ나」제5조의2\n「가‧나」 제27조 및 제38조", encoding="utf-8")
    report = compare_articles.citation_report(
        compare_articles.parse_articles(old.replace("# 규정", "# 가·나"), "old"),
        compare_articles.parse_articles(new.replace("# 규정", "# 가·나"), "new"),
    )
    assert report.splitlines()[1:] == [
        "미검사 (번호 중복): 제53조, 제54조",
        "제5조의2", "  other.md:1: 「가ㆍ나」제5조의2",
        "제25조", "  직접 인용 후보 없음",
        "제27조", "  other.md:2: 「가‧나」 제27조 및 제38조",
        "제38조", "  other.md:2: 「가‧나」 제27조 및 제38조",
        "제51조", "  직접 인용 후보 없음",
    ]


def _citation_hits(tmp_path, monkeypatch, title, number, lines, *other_titles):
    monkeypatch.setattr(compare_articles, "ROOT", tmp_path)
    (tmp_path / "tools").mkdir(exist_ok=True)
    entries = [{"name": name} for name in (title, *other_titles)]
    entries.append({"name": "지침", "local_path": "other.md"})
    (tmp_path / "tools/regulations.json").write_text(json.dumps({"regulations": entries}), encoding="utf-8")
    (tmp_path / "other.md").write_text("\n".join(lines), encoding="utf-8")
    report = compare_articles.citation_report(
        compare_articles.parse_articles(_md(f"### {number}(내용)", "### 제99조(기타)").replace("# 규정", f"# {title}"), "old"),
        compare_articles.parse_articles(_md("### 제99조(기타)").replace("# 규정", f"# {title}"), "new"),
    )
    return report.splitlines()[2:]


def test_citation_spacing(tmp_path, monkeypatch):
    title = "한국교원대학교 대학원 학칙"
    variant = "한국교원대학교대학원 학칙"
    lines = [f"「{variant}」 제22조제4항", f"「{title}」 제22조", "「한국교원대학교대학원학칙」 제22조"]
    args = tmp_path, monkeypatch, title, "제22조", lines
    assert _citation_hits(*args) == [f"  other.md:{i}: {line}" for i, line in enumerate(lines, 1)]
    assert _citation_hits(*args, variant) == [f"  other.md:2: {lines[1]}"]


@pytest.mark.parametrize("left,right", ["『』", "｢｣"])
def test_citation_quotes(tmp_path, monkeypatch, left, right):
    title = "한국교원대학교 학칙"
    quoted = f"{left}{title}{right}"
    lines = [f"{quoted} 제88조", f"{quoted} 제88조의2", f"{left}다른 학칙{right} 제88조", f"{left}{title}」 제88조"]
    assert _citation_hits(tmp_path, monkeypatch, title, "제88조", lines) == [f"  other.md:1: {lines[0]}"]


def test_citation_dots(tmp_path, monkeypatch):
    lines = ["「규정」 제18조ㆍ제19조", "「규정」 제18조‧제19조"]
    assert _citation_hits(tmp_path, monkeypatch, "규정", "제19조", lines) == [
        f"  other.md:{i}: {line}" for i, line in enumerate(lines, 1)
    ]


@pytest.mark.parametrize("separator", [" 또는 ", ", "])
def test_citation_after_separator(tmp_path, monkeypatch, separator):
    line = f"「규정」 제18조{separator}제19조"
    assert _citation_hits(tmp_path, monkeypatch, "규정", "제19조", [line]) == [f"  other.md:1: {line}"]


def test_citation_ranges(tmp_path, monkeypatch):
    lines = ["『규정』 제88조부터 제90조", "「규정」 제88조부터 제90조까지", "「규정」 제24조의2제1항부터 제3항까지"]
    expected = [f"  other.md:{i}: {line}" for i, line in enumerate(lines[:2], 1)]
    for number in ("제88조", "제89조", "제89조의2", "제90조"):
        assert _citation_hits(tmp_path, monkeypatch, "규정", number, lines) == expected
    for number in ("제87조", "제90조의2", "제3조"):
        assert _citation_hits(tmp_path, monkeypatch, "규정", number, lines) == ["  직접 인용 후보 없음"]
    assert _citation_hits(tmp_path, monkeypatch, "규정", "제24조의2", lines) == [f"  other.md:3: {lines[2]}"]
