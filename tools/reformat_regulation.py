"""KNUE 규정 RAW 마크다운 → 저장소 양식 변환기.

parse_preview.py 출력물(RAW)을 저장소 양식으로 변환한다.
규칙 기반 처리이므로 파일 길이에 관계없이 잘리지 않는다.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

# 노이즈 패턴 — 조용히 제거
_NOISE_RE = re.compile(
    r"^(?:법제처|국가법령정보센터)$"
    r"|^-\s*\d+\s*/\s*\d+\s*-$"          # - N / M -
    r"|^\d{2,4}-\d{3,4}-\d{4}$"           # 전화번호
)

# 개정 이력 줄 패턴
_HISTORY_RE = re.compile(
    r"^(?:제정|개정|전부개정|일부개정|변경)\s+\d{4}\."
    r"|^\[시행\s+\d{4}\."
)

# 장(章): "제N장 제목" 독립 줄 — 원문이 "제 1 장 총 칙" 처럼 번호를 띄우기도 한다
_CHAPTER_RE = re.compile(r"^(제\s*\d+\s*장)\s+(.+)$")

# 절(節): "제N절 제목" 독립 줄
_SECTION_RE = re.compile(r"^(제\d+절)\s+(.+)$")

# 조 번호: 제N조, 제N조의M(조의 M 사이 공백 허용), 원문이 "의" 를 빠뜨린 제N조M
_ARTICLE_NO = r"제\d+조(?:의\s*\d+|\d+)?"

# 조(條): 번호 뒤의 (제목) — "제7조 (수학의 허가)" 처럼 사이를 띄우기도 한다
_ARTICLE_RE = re.compile(rf"^({_ARTICLE_NO})\s*(\([^)]+\))(.*)$")

# Only sentence punctuation can introduce a list marker without a space.
_LIST_MARKER_END_RE = re.compile(r"(?:^|\s|(?<!\d)[.:;!?。：])(?:\d+|[가나다라마바사아자차카타파하])\)$")

# A numbered reference directly continuing the inner title owns its closing parenthesis.
_TITLE_REFERENCE_RE = re.compile(
    r"\s*(?:(?:및|또는)\s+|[,·]\s*)?(?:별표|별지)\s*\d+"
    r"(?:\s*(?:[·,~-]|및|또는)\s*(?:(?:별표|별지)\s*)?\d+)*\)"
)

# 제목 없이 삭제된 조: "제51조 <삭제> <2008. 3. 1.>", "제9조 삭제<2019. 8. 29.>".
# 뒤에 괄호 표기만 올 수 있다 — "제5조제1항제4호를 삭제한다." 는 본문이다.
_DELETED_ARTICLE_RE = re.compile(
    rf"^({_ARTICLE_NO})\s*((?:삭\s*제|[<〈(]\s*삭\s*제[^<>〈〉()]*[>〉)])(?:\s*[<〈(][^<>〈〉()]*[>〉)])*)$"
)

# 부칙·별표·별지 — 원문이 "부 칙" 처럼 사이 공백을 두거나
# "[별표]"·"<별지 제1호>" 처럼 괄호로 감싸는 경우가 있다.
# 별지는 번호("제1호"/"1")나 "서식" 중 하나는 있어야 한다 — 맨 "별지" 로
# 시작하는 평문(예: "별지원위원회") 을 헤더로 올리지 않기 위함이다.
_APPENDIX_RE = re.compile(
    r"^[\[<]?("
    r"부\s*칙"
    r"|별표\s*\d*"
    r"|별지(?:\s*제?\s*\d+(?:의\s*\d+)?\s*호?(?:\s*서식)?|\s*서식)"
    r")[\]>]?\s*(.*)"
)

# 부칙 본문의 개정문("[별표 1] 중 “교학처”를 … 으로 한다.") 은 부록 헤더가
# 아니다. 괄호 표기를 받아들이면서 이 문장까지 헤더로 승격되면 부칙이 잘린다.
_AMENDMENT_REST_RE = re.compile(r'^중[\s“"]|한다\.?$')


# 조문 배치용 표에서 조·장이 아닌 행: 항(①)이나 호(1.)
_LAYOUT_ROW_RE = re.compile(r"^(?:[①-⑳]|\d+\.\s)")

_TABLE_SEP_RE = re.compile(r"^\|[-| ]+\|$")


# 국가법령정보센터 문서가 쪽마다 반복하는 머리말 표의 행
_PAGE_HEADER_RE = re.compile(r"^\|\s*법제처\s*\|\s*-\s*\d+\s*/\s*\d+\s*-\s*\|\s*국가법령정보센터\s*\|$")


def _article_parts(line: str) -> tuple[str, str, str] | None:
    """Split at the outer closing parenthesis, keeping the old boundary for incomplete titles."""
    match = _ARTICLE_RE.match(line)
    if not match:
        return None
    number, title, body = match.groups()
    depth = title.count("(") - 1
    if depth:
        for end, char in enumerate(body, 1):
            if "①" <= char <= "⑳":
                break
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if not depth:
                    suffix = body[:end]
                    if _LIST_MARKER_END_RE.search(suffix) and not _TITLE_REFERENCE_RE.fullmatch(suffix):
                        break
                    return number, title + suffix, body[end:].strip()
    return number, title, body.strip()


def _is_noise(line: str) -> bool:
    return bool(_NOISE_RE.match(line))


def _single_table_row(lines: list[str], i: int) -> str:
    """Return the row of the one-row table at line i, or "" for anything else."""
    table = [ln.strip() for ln in lines[i:i + 3]]
    if len(table) < 2 or not table[0].startswith("|") or not _TABLE_SEP_RE.match(table[1]):
        return ""
    if len(table) == 3 and table[2].startswith("|"):
        return ""
    return table[0]


def _drop_page_headers(lines: list[str], title: str) -> list[str]:
    """Drop the page headers a law-site document repeats on every page.

    Each is a one-row table (`| 법제처 | - 1 / 2 - | 국가법령정보센터 |`), followed by a
    one-cell table with the running title. A title table anywhere else is body content.
    """
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not _PAGE_HEADER_RE.match(_single_table_row(lines, i)):
            out.append(lines[i])
            i += 1
            continue
        i += 2
        after = i
        while after < len(lines) and not lines[after].strip():
            after += 1
        running = re.fullmatch(r"\|([^|]*)\|", _single_table_row(lines, after))
        if running and _norm_title(running.group(1).strip()) == _norm_title(title):
            i = after + 2
    return out


def _table_cells(row: str) -> list[str]:
    """Decode literal pipes only when turning a RAW table into plain text."""
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", row)]


def _layout_rows(table: list[str]) -> list[str]:
    """Return the text rows of an article layout table, or no rows for a content table."""
    if len(table) < 2 or not re.fullmatch(r"\|(?: *:?-+:? *\|){2}", table[1].strip()):
        return []
    if any(not re.search(r"(?<!\\)\|$", line.rstrip()) for line in table):
        return []
    rows = [_table_cells(ln.strip()[1:-1]) for ln in table[:1] + table[2:]]
    texts = [" ".join(cell for cell in row if cell) for row in rows]
    if (
        all(len(row) == 2 for row in rows)
        and any(_CHAPTER_RE.match(t) or _ARTICLE_RE.match(t) for t in texts)
        and all(_LAYOUT_ROW_RE.match(t) or _CHAPTER_RE.match(t) or _ARTICLE_RE.match(t)
                or _APPENDIX_RE.match(t) for t in texts)
    ):
        return texts
    return []


def _unwrap_article_tables(lines: list[str]) -> list[str]:
    """Turn a two-column table that only lays out the regulation's own text back into lines.

    Some sources put the article number and title in the left cell and the text in the right
    one, and the RAW spacing heuristic can split a padded sentence into such a table. Every
    row must start with a chapter, article, appendix, paragraph or item marker, and at least
    one with a chapter or article. Any other table is content and stays as it is, and so is
    every table in a 별표 or 별지.
    """
    out: list[str] = []
    in_attachment = False
    i = 0
    while i < len(lines):
        end = i
        while end < len(lines) and lines[end].strip().startswith("|"):
            end += 1
        if end == i:
            text = re.sub(r"^#+\s+", "", lines[i].strip())
            appendix = _APPENDIX_RE.match(text)
            if appendix and not _AMENDMENT_REST_RE.search(appendix.group(2).strip()):
                in_attachment = not appendix.group(1).startswith("부")
            elif _CHAPTER_RE.match(text) or _ARTICLE_RE.match(text):
                in_attachment = False
            out.append(lines[i])
            i += 1
            continue
        table, i = lines[i:end], end
        if not in_attachment:
            table = _layout_rows(table) or table
        out.extend(table)
    return out


def _table_row_as_history(line: str) -> str | None:
    """파이프 테이블 행이 이력 줄이면 평문으로 변환, 아니면 None.

    parse_preview.py 가 날짜 내부 공백을 테이블 구분자로 오인할 때 발생.
    예: `| 제정 1987. | 5. 15.(규정 제44호) |` → `제정 1987. 5. 15.(규정 제44호)`
    """
    if not line.startswith("|"):
        return None
    if _TABLE_SEP_RE.match(line.replace(" ", "")):
        return None
    cells = [cell for cell in _table_cells(line) if cell]
    if not cells:
        return None
    text = re.sub(r"\s{2,}", " ", " ".join(cells))
    return text if _HISTORY_RE.match(text) else None


# 원문이 쓰는 유사 문자 → 저장소 표준 문자.
# check_quality.py 가 남은 문자를 unnormalized_chars() 로 잡으므로 변환 단계에서 정규화한다.
_CHAR_FIXES = {
    "\u2024": "\u00b7",  # ONE DOT LEADER → MIDDLE DOT
}

# 원문은 면적을 m2 / m² / ㎡ 로 섞어 쓴다. 단위 검색이 갈라지지 않게 합자로 모은다.
# 접두사(cm/km)를 함께 잡지 않으면 300cm2 가 300c㎡ 가 되므로 긴 단위부터 앵커를 걸어 치환한다.
_UNIT_RE = re.compile(r"(?<![A-Za-z])(c|k)?m(?:2|\u00b2)(?![A-Za-z0-9])", re.IGNORECASE)
_UNIT_SQUARED = {"": "\u33a1", "c": "\u33a0", "k": "\u33a2"}  # ㎡ / ㎠ / ㎢


def _normalize_chars(text: str) -> str:
    for bad, good in _CHAR_FIXES.items():
        text = text.replace(bad, good)
    return _UNIT_RE.sub(lambda m: _UNIT_SQUARED[(m.group(1) or "").lower()], text)


def unnormalized_chars(text: str) -> list[str]:
    """Describe what _normalize_chars() would still change; empty when nothing.

    check_quality.py reports these, so manually replaced blocks that bypass the
    RAW-to-Markdown conversion path are held to the same rules.
    """
    problems = [
        f"U+{ord(bad):04X}({unicodedata.name(bad)}) {text.count(bad)}개 "
        f"— U+{ord(good):04X}({good})로 교체 필요"
        for bad, good in _CHAR_FIXES.items()
        if bad in text
    ]
    units = _UNIT_RE.findall(text)
    if units:
        problems.append(
            f"면적 단위 {len(units)}건이 합자(㎡/㎠/㎢)가 아님 — _normalize_chars() 적용 필요"
        )
    return problems


# 저장소는 공개이므로 개인정보가 든 원문은 사람이 확인하기 전에 쓰지 않는다.
# 대학과 부설학교가 있는 강내면 태성탑연로·가로수로는 기관 주소로 본다.
_PERSONAL_DATA = {
    "주민등록번호": re.compile(
        r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s*[-‐‑‒–—―−－]?\s*[1-8]\d{6}(?!\d)"
    ),
    "주소": re.compile(
        r"[가-힣]\s*(?:산\s*)?\d+(?:\s*-\s*\d+)?\s*번지"
        r"|(?<![0-9A-Za-z])[0-9A-Za-z]+동\s*\d+\s*호"
        r"|[가-힣]\d*[동리가]\s+(?:산\s*)?\d+\s*-\s*\d+(?!\d)"
        # "연구 활동⏎4. 교육" 의 4 는 호 번호다. 관리·처리 등은 실제 지명일 수 있어 예외로 두지 않는다
        r"|[가-힣][시군구읍면]\s+(?!활동\n\d{1,2}\.\s)[가-힣]+\d*[동리가]\s+(?:산\s*)?\d+"
        r"|(?<![가-힣])(?!강내면\s+(?:태성탑연로|가로수로))[가-힣]+[시군구읍면동리]\s+[0-9가-힣·]*[가-힣]\d*(?:로|길)\s*(?:\d+번길\s*)?\d+"
    ),
}


def _flatten_separators(line: str) -> str:
    return re.sub(r"\s*[|/]\s*", " ", line.replace(r"\|", "|"))


def personal_data_lines(raw: str) -> list[str]:
    """Name the line and kind of each possible personal detail, never the value itself."""
    # A value can span table cells, the lines stacked in one cell, or two text lines.
    lines = [(i, _flatten_separators(line)) for i, line in enumerate(raw.splitlines(), start=1) if line.strip()]
    found: list[str] = []
    for (i, line), (after, following) in zip(lines, [*lines[1:], (0, "")]):
        for kind, pattern in _PERSONAL_DATA.items():
            if pattern.search(line):
                found.append(f"{i}행 {kind}")
            elif not pattern.search(following) and pattern.search(f"{line}\n{following}"):
                found.append(f"{i}~{after}행 {kind}")
    return found


def _norm_title(text: str) -> str:
    return re.sub(r"\s+", "", text.removeprefix("# ").removesuffix(" 전문"))


def reformat(raw: str, reg_name: str, source_name: str | None = None) -> str:
    raw = _normalize_chars(raw)
    expected_title = source_name or reg_name
    lines = _drop_page_headers([ln.rstrip() for ln in raw.splitlines()], expected_title)
    # Validate before discarding the source title or writing the destination H1.
    source_title = next((ln.strip() for ln in lines if ln.strip() and not _is_noise(ln.strip())), "")
    if _norm_title(source_title) != _norm_title(expected_title):
        raise ValueError(f"Source title mismatch: expected {expected_title!r}, got {source_title!r}")

    lines = _unwrap_article_tables(lines)

    # 장(章) 존재 여부에 따라 조문 헤더 레벨 결정
    has_chapters = any(_CHAPTER_RE.match(ln.strip()) for ln in lines)
    art_level = "###" if has_chapters else "##"

    out: list[str] = []

    # 1단계: parse_preview.py 가 생성한 # <제목> 줄 스킵
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1

    # 2단계: 공포·개정 이력 줄 수집 (본문 시작 전까지)
    history: list[str] = []
    while i < len(lines):
        ln = lines[i].strip()
        i += 1
        if not ln or ln == "---" or _is_noise(ln) or _norm_title(ln) == _norm_title(expected_title):
            continue
        if _HISTORY_RE.match(ln) or ln.startswith("[시행"):
            history.append(ln)
            continue
        # parse_preview.py 가 이력 줄을 테이블로 변환한 경우 복원
        table_hist = _table_row_as_history(ln)
        if table_hist is not None:
            history.append(table_hist)
            continue
        # 테이블 구분자 행(---|---) 스킵 — 이력 테이블 내부
        if _TABLE_SEP_RE.match(ln.replace(" ", "")):
            continue
        # 본문 시작 — i 를 한 칸 되돌림
        i -= 1
        break

    # 헤더 작성
    out.append(f"# {reg_name}")
    out.append("")
    if _norm_title(expected_title) != _norm_title(reg_name):
        out.extend([expected_title, ""])
    if history:
        for j, h in enumerate(history):
            # 마지막 이력 줄을 제외한 줄 끝에 두 칸 공백(Markdown hard break)
            out.append(h + ("  " if j < len(history) - 1 else ""))
        out.append("")
        out.append("---")
        out.append("")

    # 3단계: 본문 처리
    while i < len(lines):
        raw_ln = lines[i]
        ln = raw_ln.strip()
        i += 1

        if not ln:
            if out and out[-1] != "":
                out.append("")
            continue

        if _is_noise(ln) or _norm_title(ln) == _norm_title(expected_title):
            continue

        if ln == "---":
            if not (out and out[-1] == "---"):
                out.append("---")
            continue

        # 이미 ## 로 시작하는 줄(parse_preview.py 가 변환한 것) → 그대로
        if ln.startswith("## ") or ln.startswith("### "):
            if out and out[-1] != "":
                out.append("")
            out.append(ln)
            out.append("")
            continue

        # 장(章)
        m = _CHAPTER_RE.match(ln)
        if m:
            _push_blank(out)
            number = re.sub(r"\s+", "", m.group(1))
            out.append(f"## {number} {m.group(2)}")
            out.append("")
            continue

        # 절(節) — 장과 같은 ## 레벨
        m = _SECTION_RE.match(ln)
        if m:
            _push_blank(out)
            out.append(f"## {m.group(1)} {m.group(2)}")
            out.append("")
            continue

        # 조(條)
        article = _article_parts(ln)
        if article:
            art_id, art_title, art_body = article
            _push_blank(out)
            out.append(f"{art_level} {art_id}{art_title}")
            if art_body:
                out.append("")
                out.append(art_body)
            continue

        # 제목 없이 삭제된 조
        m = _DELETED_ARTICLE_RE.match(ln)
        if m:
            _push_blank(out)
            out.append(f"{art_level} {m.group(1)} {m.group(2)}")
            continue

        # 부칙·별표·별지
        m = _APPENDIX_RE.match(ln)
        if m:
            # 원문의 "부 칙" 표기는 "부칙" 으로 붙이고,
            # "별지 제1호 서식" 처럼 의미 있는 공백은 한 칸으로 남긴다
            name = re.sub(r"\s+", " ", m.group(1)).strip()
            rest = m.group(2).strip()
            if _AMENDMENT_REST_RE.search(rest):
                # 개정문 문장 — 본문으로 그대로 둔다
                out.append(raw_ln)
                continue
            if name.replace(" ", "") == "부칙":
                name = "부칙"
                # "부 칙(규정 제375호, 2009. 3. 1.)" 의 괄호는 그 부칙을 식별하는
                # 판별자다. 본문으로 떼어내면 부칙이 모두 "## 부칙" 이 되어
                # 시점별 부칙 선택이 불가능해진다 — 헤더에 붙여 둔다.
                if rest.startswith("("):
                    name = f"부칙{rest}"
                    rest = ""
            _push_blank(out)
            out.append(f"{art_level} {name}")
            out.append("")
            if rest:
                out.append(rest)
            continue

        # 일반 줄(항·호·표 포함) — 원본 그대로
        out.append(raw_ln)

    # 연속 빈 줄 정리
    result: list[str] = []
    prev_empty = False
    for line in out:
        if line == "":
            if not prev_empty:
                result.append(line)
            prev_empty = True
        else:
            result.append(line)
            prev_empty = False

    return "\n".join(result).rstrip() + "\n"


def _push_blank(out: list[str]) -> None:
    if out and out[-1] != "":
        out.append("")


def main() -> None:
    parser = argparse.ArgumentParser(description="KNUE 규정 RAW → 저장소 양식 변환")
    parser.add_argument("--raw", required=True, help="parse_preview.py 출력 파일 경로")
    parser.add_argument("--reg-name", required=True, help="규정명 (예: 한국교원대학교 학칙)")
    parser.add_argument("--source-name", help="인덱스의 official_name (목록명과 원문 제목이 다른 경우)")
    parser.add_argument("--out", help="출력 파일 경로 (생략 시 stdout)")
    parser.add_argument(
        "--personal-data-confirmed",
        action="store_true",
        help="사람이 원문의 개인정보 의심 줄을 확인하고 공개해도 된다고 판단한 경우에만 사용",
    )
    args = parser.parse_args()

    raw_text = Path(args.raw).read_text(encoding="utf-8")
    found = personal_data_lines(raw_text)
    if found and not args.personal_data_confirmed:
        parser.error(
            f"원문에 개인정보로 보이는 내용이 있어 변환하지 않았습니다: {', '.join(found)}. "
            "사람이 원문을 확인한 뒤 해당 내용을 빼거나 --personal-data-confirmed 로 다시 실행하세요"
        )
    try:
        result = reformat(raw_text, args.reg_name, args.source_name)
    except ValueError as exc:
        parser.error(str(exc))

    if args.out:
        Path(args.out).write_text(result, encoding="utf-8")
        print("done")
    else:
        sys.stdout.write(result)


if __name__ == "__main__":
    main()
