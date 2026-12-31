"""Do not accept a viewer that stops loading halfway through a document."""

import sys
from contextlib import nullcontext
from types import SimpleNamespace
from pathlib import Path

import pytest
from playwright.sync_api import TimeoutError, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import parse_preview  # noqa: E402


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    yield page
    page.close()


def test_stalled_partial_viewer_fails(page, monkeypatch):
    monkeypatch.setattr(parse_preview, "CONTENT_LOAD_TIMEOUT_MS", 100)
    page.set_content('''<iframe id="innerWrap" srcdoc="<div id=content_body>First page</div>"></iframe>''')
    with pytest.raises(TimeoutError):
        parse_preview._wait_for_completion(page)


def test_delayed_last_page_is_included(page):
    page.set_content('''<iframe id="innerWrap" srcdoc="<div id=content_body>First page</div>"></iframe>''')
    page.evaluate('''() => {
        const frame = document.querySelector('iframe').contentWindow;
        frame.localSynap = {completed: 0};
        setTimeout(() => {
            frame.document.querySelector('#content_body').append(' Last page');
            frame.localSynap.completed = 1;
        }, 200);
    }''')
    parse_preview._wait_for_completion(page)
    assert parse_preview._extract_blocks(page) == ["First page Last page"]


@pytest.mark.parametrize("file_no,expected", [
    (1693, "입학인재관리과"),
    (1590, "입학인재 / 관리과"),
    (None, "입학인재 / 관리과"),
])
def test_confirmed_labels_are_document_scoped(page, file_no, expected):
    page.set_content('''<iframe id="innerWrap" srcdoc="<div id=content_body>
    <table><tr><td><p>입학인재</p><p>관리과</p></td><td>구 분</td></tr>
    <tr><td>가</td><td>나</td></tr></table></div>"></iframe>''')
    [table] = parse_preview._extract_blocks(page, file_no=file_no)
    assert table[0] == f"| {expected} | 구 분 |"


@pytest.fixture
def parser_page(page, monkeypatch):
    browser = SimpleNamespace(new_page=lambda: page, close=lambda: None)
    pw = SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kw: browser))
    monkeypatch.setattr(parse_preview, "sync_playwright", lambda: nullcontext(pw))
    return page


def test_incomplete_preview_uses_official_hwp(parser_page, hwp_download, monkeypatch):
    page = parser_page
    monkeypatch.setattr(parse_preview, "CONTENT_LOAD_TIMEOUT_MS", 100)
    monkeypatch.setattr(parse_preview, "POST_LOAD_WAIT_MS", 0)
    monkeypatch.setattr(type(page), "goto", lambda self, *a, **kw: self.set_content(
        '<iframe id="innerWrap" srcdoc="<div id=content_body>Partial</div>"></iframe>'
    ))
    markdown = parse_preview.parse_preview(1598)
    assert markdown == "Official title\n\n| Header |\n|---|\n| Final cell |\n\nLast article\n"
    assert hwp_download["urls"] == [parse_preview.DOWNLOAD_URL.format(file_no=1598)]


def test_complete_preview_does_not_download_hwp(parser_page, monkeypatch):
    page = parser_page
    monkeypatch.setattr(parse_preview, "POST_LOAD_WAIT_MS", 0)

    def navigate(self, *a, **kw):
        self.set_content('<iframe id="innerWrap" srcdoc="<div id=content_body>Complete</div>"></iframe>')
        self.evaluate("() => document.querySelector('iframe').contentWindow.localSynap = {completed: 1}")

    monkeypatch.setattr(type(page), "goto", navigate)
    monkeypatch.setattr(parse_preview, "_recover_hwp", lambda *a: pytest.fail("Unexpected download"), raising=False)
    assert parse_preview.parse_preview(1) == "Complete\n"


def test_failed_recovery_never_returns_partial_preview(parser_page, monkeypatch):
    page = parser_page
    monkeypatch.setattr(parse_preview, "POST_LOAD_WAIT_MS", 0)
    monkeypatch.setattr(parse_preview, "CONTENT_LOAD_TIMEOUT_MS", 100)
    monkeypatch.setattr(type(page), "goto", lambda self, *a, **kw: self.set_content(
        '<iframe id="innerWrap" srcdoc="<div id=content_body>Partial</div>"></iframe>'
    ))

    def fail(*a):
        raise RuntimeError("HWP recovery failed")

    monkeypatch.setattr(parse_preview, "_recover_hwp", fail, raising=False)
    with pytest.raises(RuntimeError, match="HWP recovery failed"):
        parse_preview.parse_preview(1)


def test_hwp_source_text_loss_is_rejected():
    with pytest.raises(RuntimeError, match="missing"):
        parse_preview._verify_hwp_text(["First", "Last"], "First")


@pytest.fixture
def hwp_download(page, monkeypatch):
    import json

    state = {
        "data": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1fake",
        "status": 200,
        "html": "<html><body><p>Official title</p><table><tr><td>Header</td></tr>"
                "<tr><td>Final cell</td></tr></table><p>Last article</p></body></html>",
        "paragraphs": ["Official title", "Header", "Final cell", "Last article"],
        "disposed": False,
        "urls": [],
    }

    def get(self, url, **kw):
        state["urls"].append(url)
        return SimpleNamespace(
            ok=state["status"] == 200, status=state["status"], body=lambda: state["data"],
            dispose=lambda: state.update(disposed=True),
        )

    def convert(*a, **kw):
        return SimpleNamespace(stdout=json.dumps({"html": state["html"], "paragraphs": state["paragraphs"]}))

    monkeypatch.setattr(type(page.request), "get", get)
    monkeypatch.setattr(parse_preview.subprocess, "run", convert)
    return state


def test_hwp_recovery_preserves_final_table_and_article(page, hwp_download):
    markdown = parse_preview._recover_hwp(page, 1598)
    assert "| Final cell |" in markdown.splitlines()
    assert markdown.endswith("Last article\n")
    assert hwp_download["urls"] == [parse_preview.DOWNLOAD_URL.format(file_no=1598)]
    assert hwp_download["disposed"]
    assert len(page.context.pages) == 1


@pytest.mark.parametrize("failure", ["http", "not_hwp", "conversion", "html_loss", "markdown_loss", "image"])
def test_unrecoverable_hwp_is_rejected(page, hwp_download, monkeypatch, failure):
    if failure == "http":
        hwp_download["status"] = 404
    elif failure == "not_hwp":
        hwp_download["data"] = b"<html>Download error</html>"
    elif failure == "conversion":
        def fail(*a, **kw):
            raise parse_preview.subprocess.TimeoutExpired("converter", 120)
        monkeypatch.setattr(parse_preview.subprocess, "run", fail)
    elif failure == "html_loss":
        hwp_download["paragraphs"].append("Missing appendix")
    elif failure == "markdown_loss":
        hwp_download["html"] = hwp_download["html"].replace(
            "Last article", "<script>Last article</script>"
        )
    else:
        hwp_download["html"] = hwp_download["html"].replace("</body>", "<img src='missing.png'></body>")
    with pytest.raises(RuntimeError):
        parse_preview._recover_hwp(page, 1598)
    assert hwp_download["disposed"]
    assert len(page.context.pages) == 1


def test_pdf_only_source_says_what_is_missing(page, hwp_download):
    # fileNo 1711: the preview page redirects to a PDF and the download is the same PDF.
    hwp_download["data"] = b"%PDF-1.4\n"
    with pytest.raises(RuntimeError, match=r"source is a PDF.*no text or tables.*fileNo=1711.*PDF 원본"):
        parse_preview._recover_hwp(page, 1711)
    assert hwp_download["disposed"]


def test_repeated_source_cell_loss_is_rejected():
    with pytest.raises(RuntimeError, match="missing"):
        parse_preview._verify_hwp_text(["Same cell", "Same cell"], "Same cell")


def test_converter_rejects_invalid_compound_file(tmp_path):
    from olefile.olefile import NotOleFileError

    from hwp_fallback import convert
    source = tmp_path / "corrupt.hwp"
    source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1broken")
    with pytest.raises(NotOleFileError):
        convert(source)


def test_hwp_prose_spacing_does_not_invent_tables(page, hwp_download):
    hwp_download["html"] = "<body><p>First sentence  revision.</p><p>Last sentence  revision.</p></body>"
    hwp_download["paragraphs"] = ["First sentence  revision.", "Last sentence  revision."]
    markdown = parse_preview._recover_hwp(page, 1598)
    assert markdown == "First sentence revision.\nLast sentence revision.\n"


def test_missing_short_paragraphs_cannot_reuse_long_paragraph_text():
    with pytest.raises(RuntimeError, match="missing"):
        parse_preview._verify_hwp_text(["성명", "성명", "성명 : 성명"], "성명 : 성명")


def test_hwp_table_bullets_keep_their_source_form(page, hwp_download):
    hwp_download["html"] = "<body><table><tr><td>□ 신청</td></tr><tr><td>완료</td></tr></table></body>"
    hwp_download["paragraphs"] = ["□ 신청", "완료"]
    assert "| □ 신청 |" in parse_preview._recover_hwp(page, 1598).splitlines()


def test_hwp_blank_table_cells_keep_single_spaces(page, hwp_download):
    hwp_download["html"] = ("<body><p>앞</p><table><tr><td colspan=2>구 분</td></tr>"
                            "<tr><td>가</td><td>나</td></tr></table><p>뒤</p></body>")
    hwp_download["paragraphs"] = ["앞", "구 분", "가", "나", "뒤"]
    assert parse_preview._recover_hwp(page, 1598) == "앞\n\n| 구 분 | |\n|---|---|\n| 가 | 나 |\n\n뒤\n"


def test_repeated_numeric_paragraphs_preserve_boundaries():
    parse_preview._verify_hwp_text(["121", "212", "121"], "121\n212\n121")


def test_html_numeric_paragraphs_preserve_boundaries(page, hwp_download):
    hwp_download["html"] = "<body><p>121</p><p>212</p><p>121</p></body>"
    hwp_download["paragraphs"] = ["121", "212", "121"]
    assert parse_preview._recover_hwp(page, 1598) == "121\n212\n121\n"


def test_adjacent_paragraphs_cannot_prove_a_missing_combined_paragraph():
    with pytest.raises(RuntimeError, match="missing"):
        parse_preview._verify_hwp_text(["121212"], "121\n212")


def test_hwp_explicit_line_breaks_preserve_source_units(page, hwp_download):
    hwp_download["html"] = "<body><p>First clause\nSecond clause</p></body>"
    hwp_download["paragraphs"] = ["First clause", "Second clause"]
    assert parse_preview._recover_hwp(page, 1598) == "First clause\nSecond clause\n"


@pytest.mark.parametrize("blocks", [
    [["| 가 | 나 |", "|---|---|", "| 1 | 2 |"], ["| 다 | 라 |", "|---|---|", "| 3 | 4 |"]],
    # Space-aligned text becomes a table too, on either side of an extracted one.
    ["가  나", "1  2", ["| 다 | 라 |", "|---|---|", "| 3 | 4 |"]],
    [["| 가 | 나 |", "|---|---|", "| 1 | 2 |"], "다  라", "3  4"],
])
def test_adjacent_tables_are_separated_by_a_blank_line(blocks):
    assert parse_preview.convert_to_markdown(blocks) == (
        "| 가 | 나 |\n|---|---|\n| 1 | 2 |\n\n| 다 | 라 |\n|---|---|\n| 3 | 4 |\n"
    )


TABLE = ["| 가 | 나 |", "|---|---|", "| 1 | 2 |"]


@pytest.mark.parametrize(("text", "line"), [
    ("② 다음 항", "② 다음 항"),
    ("ㆍ항목", "- 항목"),
    ("【별표】", "# 별표"),
    ("１ 총칙", "## 총칙"),
    ("====", "---"),
    # One space-aligned line is not a table and goes out as plain text.
    ("성명  날짜", "성명 날짜"),
])
def test_text_after_a_table_is_separated_by_a_blank_line(text, line):
    assert parse_preview.convert_to_markdown([TABLE, text]) == "\n".join([*TABLE, "", line]) + "\n"


def test_space_aligned_table_is_separated_from_following_text():
    assert parse_preview.convert_to_markdown(["가  나", "1  2", "② 다음 항"]) == (
        "\n".join(TABLE) + "\n\n② 다음 항\n"
    )


def test_table_after_a_list_item_is_separated_by_a_blank_line():
    # Without it Markdown reads the rows as the rest of the list item, not as a table.
    assert parse_preview.convert_to_markdown([TABLE, "2. 학력", TABLE]) == (
        "\n".join(TABLE) + "\n\n2. 학력\n\n" + "\n".join(TABLE) + "\n"
    )


def test_navigation_timeout_uses_verified_hwp(parser_page, hwp_download, monkeypatch):
    def stalled(self, *args, **kwargs):
        raise TimeoutError("networkidle timed out")

    monkeypatch.setattr(type(parser_page), "goto", stalled)
    markdown = parse_preview.parse_preview(1598)
    assert markdown.endswith("Last article\n")
    assert hwp_download["urls"] == [parse_preview.DOWNLOAD_URL.format(file_no=1598)]


def test_space_aligned_table_keeps_literal_pipes_inside_cells():
    assert parse_preview.convert_to_markdown(["등급  구분", "A|B  가"]) == (
        "| 등급 | 구분 |\n|---|---|\n| A\\|B | 가 |\n"
    )
