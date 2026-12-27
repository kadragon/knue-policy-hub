"""Regulation quality gate: JSON integrity + markdown file checks.

Usage:
  python check_quality.py                    # full check (all files)
  python check_quality.py --candidate FILE NAME  # generated Markdown only
  python check_quality.py --files a.md b.md # check specific files only (PR mode)
"""

import argparse
import json
import re
import sys
from pathlib import Path

from reformat_regulation import _APPENDIX_RE, unnormalized_chars
from taxonomy import AUDIENCE_SET, AUDIENCES, DOMAIN_SET, DOMAINS

ROOT = Path(__file__).parent.parent
REGULATIONS_JSON = ROOT / "tools" / "regulations.json"
REG_DIR = ROOT / "규정"
AGENT_PROMPT = ROOT / "docs" / "rag-agent-prompt.md"

ERRORS: list[str] = []

# 본문에 남은 "규정 정식명" 줄. parse_preview.py 가 넘긴 원문 제목이
# regulations.json 의 이름과 다르면 엉뚱한 fileNo 를 파싱했다는 신호다.
_TITLE_LINE_RE = re.compile(
    r"^(한국교원대학교\s*\S.*?(?:규정|규칙|학칙|시행세칙|정관|행동강령|권리장전|설치령))$"
)


# 헤더로 승격되지 못하고 평문으로 남은 부칙 줄
_PLAIN_APPENDIX_RE = re.compile(r"^부\s*칙\s*(\(.*\))?\s*$", re.MULTILINE)


# 장·절·조 줄. 변환기의 정규식을 다시 쓰면 변환기가 놓친 표기를 게이트도 놓치므로 따로, 더 넓게 잡는다.
# 표의 첫 칸에 든 조문도 잡는다.
_STRUCTURE_LINE_RE = re.compile(
    r"^(?P<cell>\|\s*)?(?P<number>제\s*\d+\s*(?:장(?=[\s|])|절(?=[\s|])"
    r"|조(?:\s*의\s*\d+|\d+)?(?=\s*(?:\(|[<〈]\s*삭\s*제|삭\s*제\s*(?:[<〈(]|$)))))"
)
# 조문 배치용 표의 첫 행 — 내용 표는 열 제목이나 다른 값으로 시작한다
_LAYOUT_TABLE_RE = re.compile(r"^\|\s*(?:제\s*\d+\s*[장절조]|부\s*칙|[①-⑳]|\d+\.\s)[^|]*\|[^|]*\|$")
_HEADING_NUMBER_RE = re.compile(r"^(제\s*(\d+)\s*([장조])(?:의\s*\d+|\d+)?)")

# 공식 원문에 없는 조 번호 (원문을 확인하고 추가한다)
_SOURCE_ARTICLE_GAPS = {
    "한국교원대학교 당직 및 비상근무 규정": {"제22조"},
}

# 저장본에서 제목을 잃었거나 빠진 조 (#126 의 결정을 기다린다). 새로 변환한 파일에는
# 적용하지 않는다(--candidate). 파일을 고치면 항목을 지운다.
_UNREPAIRED_ARTICLES = {
    "한국교원대학교 학칙": {"제51조", "제87조"},
    "한국교원대학교 교육정책전문대학원 학칙": {"제9조"},
    "한국교원대학교 학사관리 규정": {"제25조", "제29조", "제41조", "제69조의4", "제71조"},
    "한국교원대학교 교육연구원 규정": {"제4조2"},
    "한국교원대학교 교육박물관 규정": {"제14조"},
    "한국교원대학교 학생연구자 지원 규정": {"제28조"},
}


def _norm(name: str) -> str:
    return name.replace(" ", "")


def err(msg: str) -> None:
    ERRORS.append(msg)
    print(f"  FAIL  {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"  ok    {msg}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--candidate", nargs=2, metavar=("FILE", "NAME"),
        help="Check a generated Markdown file before committing its index entry.",
    )
    modes.add_argument(
        "--files",
        nargs="*",
        metavar="FILE",
        help="Check only these files (repo-relative paths). Also checks index integrity.",
    )
    modes.add_argument(
        "--files-from",
        metavar="PATH",
        help="Newline-separated file list (repo-relative). Also checks index integrity.",
    )
    args = parser.parse_args()
    file_list: list[str] | None = None
    if args.files_from:
        file_list = Path(args.files_from).read_text(encoding="utf-8").splitlines()
        file_list = [f for f in file_list if f.strip()]
    elif args.files is not None:
        file_list = args.files
    pr_mode = file_list is not None

    data = json.loads(REGULATIONS_JSON.read_text(encoding="utf-8"))
    regulations: list[dict] = data["regulations"]

    # name lookup by absolute path
    path_to_name: dict[Path, tuple[str, str | None]] = {
        ROOT / r["local_path"]: (r["name"], r.get("official_name"))
        for r in regulations
        if r.get("local_path")
    }
    if args.candidate:
        filename, name = args.candidate
        path = ROOT / filename
        name, official_name = path_to_name.get(path, (name, None))
        if _check_md_file(path, name, ROOT, official_name, candidate=True):
            sys.exit(1)
        return

    # JSON 무결성(=taxonomy 태그 검증)은 규정 md 변경 여부와 무관하므로
    # PR 모드에서도 검사한다 — 봇이 시딩한 빈 태그를 잡는 유일한 경로다
    _check_json_integrity(regulations)

    if not pr_mode:
        _check_unregistered_files(set(path_to_name))
        _check_all_markdown(regulations, ROOT)
    else:
        _check_pr_files(file_list or [], path_to_name, ROOT)

    # 축 어휘 동기화는 규정 md 변경 여부와 무관하므로 두 모드 모두에서 검사한다
    _check_agent_prompt_axes()

    print()
    if ERRORS:
        print(f"❌ {len(ERRORS)}개 오류 발견")
        sys.exit(1)
    else:
        print("✅ 모든 검사 통과")


def _check_agent_prompt_axes() -> None:
    """docs/rag-agent-prompt.md 에 박힌 축 어휘 사본이 taxonomy.py 와 같은지 검사.

    프롬프트는 저장소 밖(운영 사이트)에 배포되므로 어휘를 인라인으로 싣는다.
    taxonomy.py 를 고치고 프롬프트를 잊으면 라우팅 지시와 메타 태그가 어긋난다.
    """
    print("\n[4] 에이전트 프롬프트 축 어휘 동기화")
    if not AGENT_PROMPT.exists():
        ok(f"{AGENT_PROMPT.name} 없음 — 건너뜀")
        return

    text = AGENT_PROMPT.read_text(encoding="utf-8")
    for heading, vocabulary, label in (
        ("# 축 1 — 업무영역", DOMAINS, "축 1(DOMAINS)"),
        ("# 축 2 — 적용대상", AUDIENCES, "축 2(AUDIENCES)"),
    ):
        if heading not in text:
            err(f"{AGENT_PROMPT.name}: '{heading}' 절을 찾을 수 없음")
            continue
        # 헤딩 다음의 첫 값 문단(" / " 구분) 만 읽는다
        listed: set[str] = set()
        for para in text.split(heading, 1)[1].split("\n\n"):
            para = para.strip()
            if para and not para.startswith("-") and "/" in para:
                listed = {v.strip() for v in para.replace("\n", " ").split("/") if v.strip()}
                break
        expected = set(vocabulary)
        missing = sorted(expected - listed)
        extra = sorted(listed - expected)
        if missing or extra:
            detail = []
            if missing:
                detail.append(f"누락 {missing}")
            if extra:
                detail.append(f"초과 {extra}")
            err(f"{AGENT_PROMPT.name} {label}: taxonomy.py 와 불일치 — {', '.join(detail)}")
        else:
            ok(f"{label} {len(expected)}개 일치")


def _check_json_integrity(regulations: list[dict]) -> None:
    print("\n[1] regulations.json integrity")
    seen_file_no: dict[int, str] = {}
    seen_paths: dict[Path, str] = {}

    for reg in regulations:
        name: str = reg.get("name", "")
        file_no = reg.get("file_no")
        section: str = reg.get("section", "")
        local_path = reg.get("local_path")

        if not name:
            err(f"file_no={file_no}: name 누락")
        if file_no is None:
            err(f"name={name!r}: file_no 누락")
        elif type(file_no) is not int:
            err(f"name={name!r}: file_no={file_no!r} 은 정수여야 합니다")
        elif file_no in seen_file_no:
            err(f"file_no={file_no} 중복: {seen_file_no[file_no]!r} vs {name!r}")
        else:
            seen_file_no[file_no] = name
        if not section:
            err(f"name={name!r}: section 비어 있음 (미완성 엔트리)")
        _check_taxonomy(reg, name)

        if not local_path:
            err(f"name={name!r}: local_path null/비어 있음 (미완성 엔트리)")
            continue

        path = ROOT / local_path
        if not path.is_file():
            err(f"{local_path}: 파일 없음 (JSON 등록됐으나 md 미생성)")
            continue
        resolved = path.resolve()
        if resolved in seen_paths:
            err(f"{local_path} 중복: {seen_paths[resolved]!r} vs {name!r}")
        else:
            seen_paths[resolved] = name

    ok(f"{len(regulations)}개 엔트리 검사 완료")


def _check_taxonomy(reg: dict, name: str) -> None:
    """domain/audience 2축 태그 검증 (tools/taxonomy.py 어휘 기준)."""
    domain = reg.get("domain")
    if not domain:
        err(f"name={name!r}: domain 누락 — tools/taxonomy.py DOMAINS 중 하나를 지정")
    elif domain not in DOMAIN_SET:
        err(f"name={name!r}: domain={domain!r} 은 정의되지 않은 값")

    audience = reg.get("audience")
    if not isinstance(audience, list) or not audience:
        err(f"name={name!r}: audience 누락 — tools/taxonomy.py AUDIENCES에서 1개 이상 지정")
        return
    for a in audience:
        if a not in AUDIENCE_SET:
            err(f"name={name!r}: audience={a!r} 은 정의되지 않은 값")


def _check_unregistered_files(registered_paths: set[Path]) -> None:
    print("\n[2] 미등록 마크다운 파일")
    all_md = set(REG_DIR.rglob("*.md"))
    unregistered = sorted(all_md - registered_paths)
    if unregistered:
        for p in unregistered:
            err(f"{p.relative_to(ROOT)}: regulations.json 미등록")
    else:
        ok(f"규정/*.md {len(all_md)}개 모두 등록됨")


def _check_all_markdown(regulations: list[dict], root: Path) -> None:
    print("\n[3] 마크다운 품질 게이트")
    fail_count = 0
    for reg in regulations:
        if not reg.get("local_path"):
            continue
        path = root / reg["local_path"]
        if not path.is_file():
            continue
        if _check_md_file(path, reg["name"], root, reg.get("official_name")):
            fail_count += 1
    if fail_count == 0:
        ok(f"{len(regulations)}개 파일 품질 통과")


def _check_pr_files(
    files: list[str],
    path_to_name: dict[Path, tuple[str, str | None]],
    root: Path,
) -> None:
    md_files = [root / f for f in files if f.endswith(".md") and f.startswith("규정/")]
    if not md_files:
        ok("검사할 규정 마크다운 파일 없음")
        return

    print(f"\n[PR] {len(md_files)}개 파일 검사")
    fail_count = 0
    for path in md_files:
        if not path.is_file():
            continue  # deleted file — skip
        if path not in path_to_name:
            err(f"{path.relative_to(root)}: regulations.json 미등록")
            fail_count += 1
            continue
        name, official_name = path_to_name[path]
        if _check_md_file(path, name, root, official_name):
            fail_count += 1

    if fail_count == 0:
        ok("모든 변경 파일 품질 통과")


def _check_md_file(
    path: Path, name: str, root: Path, official_name: str | None = None, candidate: bool = False
) -> bool:
    """Report every problem in one regulation file. Returns True if there was any."""
    where = path.relative_to(root)
    text = path.read_text(encoding="utf-8")
    known = _SOURCE_ARTICLE_GAPS.get(name, set())
    if not candidate:
        known = known | _UNREPAIRED_ARTICLES.get(name, set())
    problems = _md_problems(text, name, official_name) + _structure_problems(text, known)
    for line, message in problems:
        err(f"{where}:{line}: {message}" if line else f"{where}: {message}")
    return bool(problems)


def _md_problems(
    text: str, name: str, official_name: str | None = None
) -> list[tuple[int | None, str]]:
    """Return (line number or None, message) for each quality rule the text breaks."""
    problems: list[tuple[int | None, str]] = []

    title = _body_title_mismatch(text, official_name or name)
    if title:
        problems.append(title)
    if text.split("\n", 1)[0] != f"# {name}":
        problems.append((None, f"첫 줄이 '# {name}'과 다름"))
    if len(text) < 100:
        problems.append((None, f"파일 길이 {len(text)}자 (100자 미만)"))
    if "\n## " not in text and not text.startswith("## "):
        problems.append((None, "'## ' 헤더 없음"))
    plain = _PLAIN_APPENDIX_RE.findall(text)
    if plain:
        problems.append((
            None,
            f"부칙 {len(plain)}건이 헤더가 아닌 평문으로 남음 "
            "— reformat_regulation.py 로 재생성 필요",
        ))
    problems.extend((None, message) for message in unnormalized_chars(text))
    return problems


def _structure_problems(text: str, known: set[str]) -> list[tuple[int | None, str]]:
    """Report chapters and articles that lost their heading.

    Before the first appendix, every chapter, section and article line must be a heading, and
    chapter and article numbers must run from 1 without a gap. In 부칙 only articles inside a
    table are reported: stored files keep many of its articles as plain lines. A table counts
    only when it lays out articles, not when it lists them as content.
    `known` numbers are not reported.
    """
    problems: list[tuple[int | None, str]] = []
    seen: dict[str, set[int]] = {"장": set(), "조": set()}
    region = "본문"
    current = ""  # number of the heading above the line
    in_table = layout_table = False
    for i, line in enumerate(text.split("\n"), start=1):
        if line.startswith("|") and not in_table:
            layout_table = bool(_LAYOUT_TABLE_RE.match(line.strip().replace(r"\|", " ")))
        in_table = line.startswith("|")
        if line.startswith("#"):
            head = line.lstrip("#").strip()
            appendix = _APPENDIX_RE.match(head)
            if appendix:
                region = "부칙" if appendix.group(1).startswith("부") else "별표"
            number = _HEADING_NUMBER_RE.match(head)
            current = re.sub(r"\s+", "", number.group(1)) if number else ""
        else:
            number = None
            lost = None if in_table and not layout_table else _STRUCTURE_LINE_RE.match(line.strip())
            if lost and (region == "본문" or (region == "부칙" and lost["cell"])):
                name = re.sub(r"\s+", "", lost["number"])
                # 원문이 "제4조(대상) 제4조(대상) …" 처럼 제목을 되풀이하면 본문 첫머리에 남는다
                if name not in known and (lost["cell"] or name != current):
                    problems.append((i, f"{name} 줄에 헤더가 없음 ({'표' if lost['cell'] else '평문'})"))
                number = _HEADING_NUMBER_RE.match(name)
        if number and region == "본문":
            seen[number.group(3)].add(int(number.group(2)))
    for unit, numbers in seen.items():
        missing = [f"제{n}{unit}" for n in range(1, max(numbers, default=0)) if n not in numbers]
        missing = [name for name in missing if name not in known]
        if missing:
            problems.append((
                None,
                f"{', '.join(missing)} 누락 — 원문과 대조할 것"
                "(원문에도 없으면 check_quality.py 의 _SOURCE_ARTICLE_GAPS 에 추가)",
            ))
    return problems


def _body_title_mismatch(text: str, expected: str) -> tuple[int, str] | None:
    """본문에 남은 규정 정식명이 기대 이름과 다르면 (줄 번호, 메시지) 를 돌려준다.

    첫 줄(`# <name>`)은 스킬이 직접 써 넣으므로 오파싱을 잡지 못한다.
    파서가 원문에서 넘긴 제목 줄이 실제 문서의 신원이다.
    """
    want = _norm(expected)
    for i, line in enumerate(text.split("\n")[1:], start=2):
        found = line.strip()
        if not _TITLE_LINE_RE.match(found):
            continue
        # 부분일치를 허용하면 「…규정」으로 등록된 자리에 「…규정 시행세칙」을
        # 파싱해도 통과한다 — 이 검사가 잡아야 할 바로 그 오파싱이다.
        # 목록명과 정식명이 다른 규정은 official_name 으로 맞춘다.
        if _norm(found) != want:
            return i, (
                f"본문 규정명 {found!r} 이 {expected!r} 과 불일치 "
                "— 다른 fileNo 를 파싱했거나 regulations.json 의 name 이 틀렸을 수 있음 "
                "(정식명이 목록명과 다른 규정은 official_name 필드로 명시)"
            )
    return None


if __name__ == "__main__":
    main()
