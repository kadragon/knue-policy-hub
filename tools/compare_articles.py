"""Compare two versions of one regulation Markdown file article by article.

Pairs articles by the article number in the body headings (제3조, 제3조의2) and
writes a local HTML table of the added, deleted and modified articles only.
부칙·별표·별지 are not compared, and an article whose number changed is never
presumed to be the same article: it shows up as one deletion plus one addition.
This is a review aid, not the official 신구조문대비표.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from reformat_regulation import (
    _AMENDMENT_REST_RE,
    _APPENDIX_RE,
    _ARTICLE_NO,
    _CHAPTER_RE,
    _DELETED_ARTICLE_RE,
    _SECTION_RE,
    _article_parts,
    _layout_rows,
)

ROOT = Path(__file__).resolve().parents[1]
_HEADER_RE = re.compile(r"^#{1,6}\s+(.*?)\s*$")
# "제10조2(소위원회)" is an article of its own, neither 제10조 nor 제10조의2.
_ARTICLE_HEAD_RE = re.compile(rf"^({_ARTICLE_NO})(?=[\s(<〈]|$)(.*)$")
_EXTRA_APPENDIX_RE = re.compile(r"^[\[<]?(?:붙임|별첨)")

ADDED, DELETED, MODIFIED = "추가", "삭제", "수정"


@dataclass(frozen=True)
class Article:
    number: str
    text: str  # normalized: heading remainder + body lines, one per line


@dataclass(frozen=True)
class Change:
    kind: str
    number: str
    old: str
    new: str


@dataclass(frozen=True)
class Version:
    """One parsed regulation file."""

    source: str  # shown to the reader, normally the file path
    title: str  # H1
    articles: dict[str, Article]  # by number, in document order
    ambiguous: list[str]  # numbers that head more than one body article


def _normalize_number(raw: str) -> str:
    return re.sub(r"\s+", "", raw)


def _normalize_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip()


def _comparison_lines(lines: list[str], headed: set[str]) -> Iterator[tuple[str, bool]]:
    """Keep a table intact if it lists articles already identified by headings."""
    for table, group in groupby(lines, key=lambda line: line.strip().startswith("|")):
        block = list(group)
        rows = []
        if table:
            rows = _layout_rows(block)
            if any(_normalize_number(m[1]) in headed for row in rows if (m := _ARTICLE_HEAD_RE.match(row))):
                rows = []
        for line in rows or block:
            yield line, bool(rows)


def parse_articles(text: str, source: str) -> Version:
    """Split one regulation file into its body articles.

    A number that heads more than one body article cannot be paired safely, so it
    is left out of the articles and reported as ambiguous instead.
    Raises ValueError when no body article is found (e.g. unformatted input).
    """
    title = ""
    articles: dict[str, Article] = {}
    ambiguous: list[str] = []
    # (number, heading level, lines)
    current: tuple[str, int, list[str]] | None = None
    in_appendix = False
    has_heading = False

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        number, _, lines = current
        current = None
        if number in ambiguous:
            return
        if number in articles:
            del articles[number]
            ambiguous.append(number)
            return
        body = [ln for ln in (_normalize_line(x) for x in lines) if ln]
        articles[number] = Article(number, "\n".join(body))

    lines = text.splitlines()
    # A citation can point forward. Reserve body headings before reading legacy text.
    headed = set()
    article_level = 3
    for raw in lines:
        header = _HEADER_RE.match(raw)
        if not header:
            continue
        if _APPENDIX_RE.match(header[1]) or _EXTRA_APPENDIX_RE.match(header[1]):
            break
        match = _ARTICLE_HEAD_RE.match(header[1])
        if match:
            headed.add(_normalize_number(match[1]))
            article_level = len(raw) - len(raw.lstrip("#"))

    for raw, layout in _comparison_lines(lines, headed):
        header = _HEADER_RE.match(raw)
        if header is None:
            if in_appendix:
                continue
            line = raw.strip()
            appendix = _APPENDIX_RE.match(line) if layout else None
            if appendix and not _AMENDMENT_REST_RE.search(appendix[2].strip()):
                flush()
                in_appendix = True
                continue
            if layout and _CHAPTER_RE.match(line):
                flush()
                continue
            # A plain article needs a separate paragraph marker, not a citation like ①에.
            article = _article_parts(line)
            deleted = _DELETED_ARTICLE_RE.match(line)
            level = current[1] if current is not None else article_level
            if (article and _normalize_number(article[0]) not in headed
                    and (layout or re.match(r"①(?:\s|$)", article[2]))):
                flush()
                current = (_normalize_number(article[0]), level, [article[1], article[2]])
            elif deleted:
                flush()
                current = (_normalize_number(deleted[1]), level, [deleted[2]])
            elif current is not None:
                current[2].append(raw)
            continue
        head = header.group(1)
        if raw.startswith("# ") and not title:
            title = head
            continue
        if _APPENDIX_RE.match(head) or _EXTRA_APPENDIX_RE.match(head):
            flush()
            in_appendix = True
            continue
        if _CHAPTER_RE.match(head) or _SECTION_RE.match(head):
            flush()
            in_appendix = False
            continue
        level = len(raw) - len(raw.lstrip("#"))
        match = _ARTICLE_HEAD_RE.match(head)
        if match is None or in_appendix:
            # Inside an appendix everything is skipped, article-like headings
            # included. Elsewhere a sub-heading deeper than the article belongs to
            # it; a heading at its level or above ends it without joining it.
            if in_appendix:
                continue
            if current is not None and level > current[1]:
                current[2].append(raw)
            else:
                flush()
            continue
        flush()
        has_heading = True
        current = (_normalize_number(match.group(1)), level, [match.group(2)])
    flush()
    if not has_heading:
        raise ValueError(f"{source}: no body articles found (expects reformatted markdown headings)")
    return Version(source, title, articles, ambiguous)


def diff_articles(old: Version, new: Version, ignore_whitespace: bool = False) -> list[Change]:
    """Added, deleted and modified articles; unchanged ones are omitted.

    A number that is ambiguous in either file is left out on both sides.
    With ignore_whitespace, all whitespace (line breaks included) is dropped when deciding
    whether an article changed; the displayed text keeps its original lines.
    """

    def key(article: Article) -> str:
        return re.sub(r"\s+", "", article.text) if ignore_whitespace else article.text

    ambiguous = {*old.ambiguous, *new.ambiguous}
    changes: list[Change] = []
    for number, article in old.articles.items():
        if number in ambiguous:
            continue
        other = new.articles.get(number)
        if other is None:
            changes.append(Change(DELETED, number, article.text, ""))
        elif key(other) != key(article):
            changes.append(Change(MODIFIED, number, article.text, other.text))
    for number, article in new.articles.items():
        if number not in old.articles and number not in ambiguous:
            changes.append(Change(ADDED, number, "", article.text))
    return sorted(changes, key=lambda c: _sort_key(c.number))


def _sort_key(number: str) -> tuple[int, int]:
    m = re.match(r"제(\d+)조(?:의?(\d+))?", number)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)


_CSS = """
body{font-family:'Malgun Gothic',sans-serif;margin:2rem;color:#222}
table{border-collapse:collapse;width:100%;table-layout:fixed}
th,td{border:1px solid #bbb;padding:.5rem;vertical-align:top;text-align:left}
th{background:#f0f0f0}
th.kind,td.kind{width:5rem}th.num,td.num{width:8rem}
td.text{white-space:pre-wrap;word-break:break-word}
tr.added td.kind{background:#e6f4ea}tr.deleted td.kind{background:#fce8e6}
tr.modified td.kind{background:#fef7e0}
.notice{background:#f6f6f6;border-left:4px solid #888;padding:.5rem 1rem;margin:1rem 0}
"""

_KIND_CLASS = {ADDED: "added", DELETED: "deleted", MODIFIED: "modified"}


def render_html(
    changes: list[Change], old: Version, new: Version, ignore_whitespace: bool = False
) -> str:
    e = html.escape
    counts = {k: sum(1 for c in changes if c.kind == k) for k in (MODIFIED, ADDED, DELETED)}
    rows = []
    for c in changes:
        rows.append(
            f'<tr class="{_KIND_CLASS[c.kind]}"><td class="kind">{e(c.kind)}</td>'
            f'<td class="num">{e(c.number)}</td>'
            f'<td class="text">{e(c.old)}</td><td class="text">{e(c.new)}</td></tr>'
        )
    if not rows:
        message = (
            "비교한 조문에는 바뀐 내용이 없습니다. 번호가 중복된 조문은 비교하지 않았습니다."
            if old.ambiguous or new.ambiguous
            else "바뀐 조문이 없습니다."
        )
        rows.append(f'<tr><td colspan="4">{message}</td></tr>')
    notices = [
        "이 표는 검토 보조용이며 공식 신구조문대비표를 대체하지 않습니다.",
        "본문 조문 번호로만 짝을 맞춥니다. 조문 번호가 바뀐 경우 같은 조문으로 추정하지 않고 "
        "삭제와 추가로 각각 표시합니다.",
        "부칙·별표·별지는 비교 대상에서 제외했습니다. 미변경 조문은 표시하지 않습니다.",
    ]
    if ignore_whitespace:
        notices.append("줄바꿈·띄어쓰기 차이는 무시했습니다(띄어쓰기나 항·호 구분 줄바꿈만 바뀐 개정은 표시되지 않음)")
    if old.title and new.title and old.title != new.title:
        notices.append(f"주의: 두 파일의 규정명이 다릅니다 ({old.title} / {new.title}).")
    for label, numbers in (("이전", old.ambiguous), ("이후", new.ambiguous)):
        if numbers:
            notices.append(
                f"주의: {label} 파일에서 번호가 중복되어 짝을 맞출 수 없는 조문은 비교하지 않았습니다: "
                + ", ".join(numbers)
            )
    return (
        '<!DOCTYPE html>\n<html lang="ko"><head><meta charset="utf-8">'
        "<title>조문별 신구 검토표</title>"
        f"<style>{_CSS}</style></head><body>\n"
        f"<h1>{e(new.title or old.title or '규정')} 조문별 신구 검토표</h1>\n"
        f"<p>이전: {e(old.source)}<br>이후: {e(new.source)}</p>\n"
        f"<p>수정 {counts[MODIFIED]}건 · 추가 {counts[ADDED]}건 · 삭제 {counts[DELETED]}건</p>\n"
        + "".join(f'<p class="notice">{e(n)}</p>\n' for n in notices)
        + '<table><thead><tr><th class="kind">구분</th><th class="num">조문</th><th>이전</th><th>이후</th></tr></thead>\n<tbody>\n'
        + "\n".join(rows)
        + "\n</tbody></table>\n</body></html>\n"
    )


_CITED_ITEM = rf"{_ARTICLE_NO}(?:\s*부터\s*{_ARTICLE_NO}(?:\s*까지)?)?"
_CITATION_RE = re.compile(
    r"(「[^「」]+」|『[^『』]+』|｢[^｢｣]+｣)"
    rf"\s*({_CITED_ITEM}(?:\s*(?:및|또는|[,·ㆍ‧])\s*{_CITED_ITEM})*)"
)


def _title_key(title: str) -> str:
    return title.replace("ㆍ", "·").replace("‧", "·")


def _is_stub(number: str, text: str) -> bool:
    # Some headings retain their title above a deletion-only body.
    parenthesized = r"\(\s*삭\s*제[\d.\s]*\)"
    if re.fullmatch(rf"\([^)]+\)\s*{parenthesized}", text):
        return True
    marker = re.sub(r"^\([^)]+\)\s*(?=[<〈]?\s*삭\s*제)", "", text)
    if marker.startswith("(") and not re.match(parenthesized, marker):
        return False
    return bool(_DELETED_ARTICLE_RE.fullmatch(number + " " + marker))


def citation_report(old: Version, new: Version) -> str:
    """Find direct references in other indexed documents, once per number and line."""
    if not old.title:
        raise ValueError(f"{old.source}: missing H1 regulation title")
    title = _title_key(old.title)
    hits: dict[str, list[str]] = {}
    for change in diff_articles(old, new):
        if change.kind == DELETED or (
            change.kind == MODIFIED and change.old and not _is_stub(change.number, change.old)
            and _is_stub(change.number, change.new)
        ):
            hits[change.number] = []

    report = [f"「{old.title}」 삭제 조문 인용 검토 후보 (직접 인용만 검색, 원문 확인 필요)"]
    ambiguous = sorted(set(old.ambiguous + new.ambiguous), key=_sort_key)
    if ambiguous:
        report.append("미검사 (번호 중복): " + ", ".join(ambiguous))
    if not hits:
        return "\n".join(report + ["검사할 삭제 조문 없음"])

    index = json.loads((ROOT / "tools/regulations.json").read_text(encoding="utf-8"))
    compact = "".join(title.split())
    indexed_titles = {_title_key(entry["name"]) for entry in index["regulations"]}
    # When spacing distinguishes indexed names, keep exact matches only.
    ambiguous_title = sum("".join(name.split()) == compact for name in indexed_titles) > 1

    def matches_title(name: str) -> bool:
        key = _title_key(name)
        return key == title if ambiguous_title else "".join(key.split()) == compact

    for entry in index["regulations"]:
        path = entry.get("local_path")
        if not path or matches_title(entry["name"]):
            continue
        source = ROOT / path
        if source.suffix.lower() != ".md" or _same_file(source, [Path(old.source), Path(new.source)]):
            continue
        for lineno, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            numbers = set()
            for quoted, group in _CITATION_RE.findall(line):
                if not matches_title(quoted[1:-1]):
                    continue
                for item in re.findall(_CITED_ITEM, group):
                    start, _, end = _normalize_number(item).partition("부터")
                    numbers.add(start)
                    if end:
                        lower, upper = _sort_key(start), _sort_key(end.removesuffix("까지"))
                        numbers.update(n for n in hits if lower <= _sort_key(n) <= upper)
            for number in numbers & hits.keys():
                hits[number].append(f"  {path}:{lineno}: {line.strip()}")
    for number, references in hits.items():
        report.append(number)
        report.extend(references or ["  직접 인용 후보 없음"])
    return "\n".join(report)


def _read_version(path: Path) -> Version:
    return parse_articles(path.read_text(encoding="utf-8"), str(path))


def compare_files(old_path: Path, new_path: Path, ignore_whitespace: bool = False) -> str:
    old = _read_version(old_path)
    new = _read_version(new_path)
    changes = diff_articles(old, new, ignore_whitespace)
    return render_html(changes, old, new, ignore_whitespace)


def _same_file(path: Path, others: list[Path]) -> bool:
    return path.exists() and any(o.exists() and path.samefile(o) for o in others)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Show only the changed articles between two versions of a regulation Markdown file."
    )
    parser.add_argument("old", type=Path, help="older Markdown file")
    parser.add_argument("new", type=Path, help="newer Markdown file")
    parser.add_argument("--out", type=Path, help="HTML output path (default: stdout)")
    parser.add_argument(
        "--ignore-whitespace",
        action="store_true",
        help="ignore line-break and spacing differences inside an article when deciding what changed",
    )
    parser.add_argument("--check-citations", action="store_true",
                        help="print indexed references to deleted articles instead of HTML")
    args = parser.parse_args(argv)
    if args.check_citations and (args.out or args.ignore_whitespace):
        parser.error("--check-citations cannot be combined with HTML comparison options")
    try:
        if args.check_citations:
            old = _read_version(args.old)
            new = _read_version(args.new)
            print(citation_report(old, new))
            return 0
        if args.out and _same_file(args.out, [args.old, args.new]):
            raise ValueError(f"--out {args.out} is one of the input files; refusing to overwrite it")
        page = compare_files(args.old, args.new, args.ignore_whitespace)
        if args.out:
            args.out.write_text(page, encoding="utf-8")
        else:
            sys.stdout.buffer.write(page.encode("utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
