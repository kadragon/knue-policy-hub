---
name: update-regulations
description: 'This skill should be used when the user asks to "규정 업데이트", "regulation 이슈 처리", "KNUE 규정 싱크", "regulation-update 반영", or wants to process open GitHub issues with the regulation-update label. Syncs KNUE regulation markdown files and tools/regulations.json using parse_preview.py + reformat_regulation.py.'
---

# update-regulations

KNUE 주간 워크플로(`check-regulation-updates.yml`)가 생성한 `[규정 변경]` / `[신규 규정]` / `[규정 삭제]` 이슈를 로컬에서 한 번에 처리한다.

- 미리보기 파싱: `tools/parse_preview.py` (Python + Playwright, 로컬 Chromium)
- 마크다운 재정렬: `tools/reformat_regulation.py` — 규칙 기반 Python 변환기, 파일 길이 무관하게 잘리지 않음
- JSON/파일/git 조작: 오케스트레이터(이 스킬을 실행하는 메인 에이전트)가 직접 수행

## 선결 조건

```bash
# working tree clean
git status --porcelain  # 빈 문자열이어야 함

# playwright chromium
uv run --project tools python -c "from playwright.sync_api import sync_playwright" \
  || (cd tools && uv sync && uv run playwright install chromium)

# gh 인증
gh auth status

# 주간 인덱스 PR이 열려 있지 않아야 함 — 출력이 비어 있어야 함
gh pr list --head automation/regulations-index --state open --json url --jq '.[].url'
```

하나라도 실패하면 사용자에게 원인과 해결 방법을 전하고 중단. 인덱스 PR이 열려 있으면 사용자가 먼저 병합해야 한다(PR 본문의 병합 방법 참고). 병합 전에는 `regulations.json`에 이전 fileNo와 삭제된 규정이 남아 있다.

## 실행 순서

### 1. 브랜치 준비

```bash
DATE=$(date +%Y-%m-%d)
git switch -c "regulation-sync/$DATE" 2>/dev/null || git switch "regulation-sync/$DATE"
# 병합된 인덱스 PR의 regulations.json 이 필요하므로 rebase 필수
git fetch origin main
git rebase origin/main || { git rebase --abort; echo 'Rebase conflict — resolve manually then re-run skill'; exit 1; }
```

### 2. 이슈 수집

```bash
gh issue list --label regulation-update --state open --limit 200 \
  --json number,title,body > /tmp/issues.json
```

각 이슈의 제목 접두사로 유형 분기:
- `[규정 변경]` → change (body: `이전 fileNo`, `새 fileNo`, `분류`)
- `[신규 규정]` → new (body: `fileNo`)
- `[규정 삭제]` → delete (body: `기존 fileNo`, `분류`)
- `[규정 확인]` → skip and report for manual review. The listed fileNo could match multiple index entries. Leave the issue open and the files unchanged.

삭제 → 변경 → 신규 순으로 처리(의존성 최소화).

> **중요 — regulations.json 선(先)갱신 상태**  
> The weekly workflow runs `check_updates.py --json --update` once, creates issues from the report and then opens or updates one pull request with the matching index. The state below holds only after a person merges that pull request.
> - **변경 이슈**: 엔트리의 `file_no` 는 이미 `새 fileNo` 로 바뀌어 있다(그 외 필드 `name`/`section`/`local_path` 는 유지). 마크다운 파일만 아직 구버전이다.  
> - **신규 이슈**: 엔트리도 마크다운 파일도 없다. 이 스킬이 `section`/`domain`/`audience` 를 결정해 엔트리를 추가하고 파일을 생성한다. 파일을 만들기 전에 fileNo 가 다시 바뀌면 `[신규 규정]` 이슈가 새 fileNo 로 교체된다.  
> - **삭제 이슈**: 엔트리는 이미 제거됐다. 마크다운 파일만 남아 있을 수 있다. 이슈 body 의 `규정명 + 분류` 로 `규정/<section>/<name>.md` 를 역산해 삭제한다.

### 3. 삭제 이슈 처리 (per issue)

이슈 body 에서 `규정명(<name>)`, `분류(<section>)` 추출.

```bash
DEST="규정/<section>/<name>.md"
if [ ! -f "$DEST" ]; then
  echo "skipped (이미 처리됨): #<N>"
elif ! jq -e --arg p "$DEST" 'all(.regulations[]; .local_path != $p)' tools/regulations.json >/dev/null; then
  # 인덱스에 남은 규정은 현행이다. 인덱스를 읽지 못해도 삭제하지 않고 사용자에게 보고
  echo "skipped (현행 규정이거나 인덱스 확인 실패): #<N>"
else
  git rm -- "$DEST"
  git commit -m "[FIX] 규정 삭제: <name> (closes #<N>)"
fi
```

`regulations.json` 은 워크플로가 이미 갱신했으므로 건드리지 않는다.

### 4. 변경 이슈 처리 (per issue)

이슈 body 에서 `새 fileNo(<new_fno>)`, `분류(<section>)`, `규정명(<name>)` 추출.

a) `regulations.json` 에서 `file_no == <new_fno>` 엔트리를 찾아 `local_path` 획득(= `DEST`).  
b) 미리보기 파싱:
```bash
uv run --project tools python tools/parse_preview.py --file-no <new_fno> \
  > "/tmp/raw_<new_fno>.md"
```
c) Reformat. If the index has `official_name`, also pass `--source-name "<official_name>"`:
```bash
uv run --project tools python tools/reformat_regulation.py \
  --raw "/tmp/raw_<new_fno>.md" \
  --reg-name "<name>" \
  --out "<DEST>"
```
d) 품질 점검(아래 섹션) 통과 시 커밋. `regulations.json` 은 워크플로가 이미 갱신했으므로 마크다운 파일만 변경된다:
```bash
git add -- "$DEST"
git commit -m "[FIX] 규정 갱신: <name> (fileNo=<new_fno>, closes #<N>)"
```

### 5. 신규 이슈 처리 (per issue)

이슈 body 에서 `fileNo(<fno>)`, `규정명(<name>)` 추출.

0. **Validate the source name**: run `parse_preview.py --file-no <fno>` once and save
   its output to `/tmp/raw_<fno>.md`. Compare its first nonempty title with the
   issue name, ignoring whitespace. Website list titles can carry a neighboring
   regulation's name (1596 is `교수회 규정`, listed as `교수회평의회 규정`). If
   they differ, use the verified body title for the index entry and report it.
   Never overwrite a destination based only on the website list title.
1. **section 결정**: AskUserQuestion 으로 편/장 선택(기존 `regulations.json` 의 `section` 값 후보 + 직접 입력).
2. 대상 경로 `DEST="규정/<section>/<name>.md"`. 이미 존재하면 스킵(사용자에게 보고).
3. Reuse `/tmp/raw_<fno>.md` from step 0; do not fetch the preview again.
4. 규칙 기반 재정렬:
   ```bash
   uv run --project tools python tools/reformat_regulation.py \
     --raw "/tmp/raw_<fno>.md" \
     --reg-name "<name>" \
     --out "<DEST>"
   ```
5. **분류 태그 결정**: 규정 제1조(목적)·제2조(적용범위)를 읽고 `tools/taxonomy.py` 의 `DOMAINS` 에서 `domain` 1개, `AUDIENCES` 에서 `audience` 1개 이상을 고른다. 어휘에 없는 값을 쓰면 `check_quality.py` 가 실패한다.
6. 품질 점검 통과 시 `regulations.json` 의 `regulations` 배열 끝에 엔트리를 추가(Edit 툴):
   ```json
   {
     "name": "<name>", "file_no": <fno>, "section": "<section>",
     "domain": "<domain>", "audience": ["<audience>", ...],
     "local_path": "규정/<section>/<name>.md"
   }
   ```
7. 커밋:
   ```bash
   git add tools/regulations.json -- "$DEST"
   git commit -m "[FEAT] 신규 규정: <name> (fileNo=<fno>, closes #<N>)"
   ```

### 6. 요약 보고

사용자에게 "done / skipped / failed" 로 분류된 이슈 번호 리스트와 `git log --oneline origin/main..HEAD` 를 제시.

PR/이슈 닫기는 수동. 커밋 메시지에 `closes #N` 이 있어 PR 머지 시 자동 close.

## 품질 점검

After reformatting, check the generated Markdown before editing the index or committing.
Use the repository-relative destination and verified regulation name. Registered paths
use the indexed name and optional official title.

```bash
uv run --project tools python tools/check_quality.py --candidate "$DEST" "<name>"
```

Run the full `uv run --project tools python tools/check_quality.py` after processing the
batch to validate all index entries, including newly assigned tags. Report any failures.

If the candidate check fails, mark that issue as failed and undo only its generated file:
- 변경 이슈: `git restore -- "<DEST_PATH>"` (이전 버전 복원)
- 신규 이슈: `rm -- "<DEST_PATH>"` (git 에 추적 이력 없음)

## 재실행 안전성

변경·삭제는 인덱스 PR 이 `regulations.json` 을 선(先)갱신하므로 **스킵 판정 기준으로 쓰지 않는다**. 대신 마크다운 파일 상태와 git 로그를 기준으로 한다.

각 이슈 처리 전 선체크:

- **변경**: `git log --all --grep="closes #<N>" --oneline` 결과가 존재하면 스킵(이미 커밋됨).
- **신규**: `regulations.json` 의 `file_no == <fno>` 엔트리 `section` 이 비어있지 않고 `local_path` 가 실제 파일을 가리키면 스킵(이 스킬이 이미 채워둔 상태).
- **삭제**: 이슈 body 로 역산한 `규정/<section>/<name>.md` 가 존재하지 않으면 스킵(이미 삭제됨).

## 실패 케이스

- **파싱 실패(본문 0줄)**: `parse_preview.py` 가 exit 1 — 해당 이슈만 스킵.
- **개인정보 의심(`원문에 개인정보로 보이는 내용이 있어`)**: 이 저장소는 공개다. 사용자에게 fileNo 와 표시된 행 번호를 알리고 확인을 받는다. 해당 행의 내용은 이슈·PR·커밋에 옮기지 않는다. 사용자가 공개해도 된다고 답한 경우에만 `--personal-data-confirmed` 를 붙이고, 아니면 사용자가 정한 대로 RAW 파일에서 그 내용을 뺀 뒤 다시 변환한다. 답을 받을 수 없으면 그 이슈는 스킵한다.
- **PDF 원본(`Official source is a PDF`)**: 자동 변환하지 않는다. 아래 "PDF 원본" 절차를 따른다.
- **재정렬 품질 미달**: 위 점검 기준 중 하나 이상 실패 — 파일 원복 + 스킵.
- **변경 이슈에서 `file_no == <new_fno>` 엔트리 부재**: 로컬 브랜치가 `origin/main`보다 뒤처진 경우가 대부분. `git fetch origin main && git rebase origin/main` 실행 후 재시도. 그래도 없으면 인덱스 PR 이 아직 병합되지 않았거나 주간 워크플로가 실패한 것 — 사용자에게 안내.

## PDF 원본

`parse_preview.py` 가 `Official source is a PDF` 로 끝나면 공식 원본이 PDF 뿐이다(예: 한국교원대학교 학칙, fileNo 1711). PDF 에는 문단·표 구조가 없어 누락과 순서 바뀜을 검증할 수 없으므로 도구가 변환하지 않는다. 본문을 손으로 다시 입력하거나 OCR 로 읽지 않는다.

1. 원본을 `mktemp -d` 로 만든 디렉터리에 내려받는다: `https://www.knue.ac.kr/downloadContentsFile.do?key=392&fileNo=<N>`
2. 담당 부서에서 같은 개정본의 HWP 를 받을 수 있는지 사용자에게 먼저 묻는다. 받은 HWP 와 PDF 의 공포일·규정 번호가 같은지 확인하고, 아래 3~5 단계의 원문으로 쓴다.
3. HWP 가 없으면 PDF 의 텍스트를 복사해 기존 마크다운에서 바뀐 부분만 고친다. PDF 의 개정 이력과 `<개정 …>`·`<신설 …>` 표시로 바뀐 조문·부칙·별표·별지를 찾고, 바뀌지 않은 조문은 건드리지 않는다. 줄바꿈으로 끊긴 문장은 잇고 쪽 번호(`- N -`)는 뺀다.
4. 바뀐 표는 PDF 화면과 행·열을 하나씩 대조한다. 복사한 텍스트의 칸 순서를 믿지 않는다. 텍스트를 복사할 수 없는 PDF(스캔본)나 기존 마크다운이 없는 신규 규정은 처리하지 않고 사용자에게 보고한다.
5. "품질 점검"을 통과시키고 `tools/compare_articles.py` 로 이전 파일과 비교해 의도한 조문만 바뀌었는지 확인한다. 부칙·별표·별지는 비교에서 빠지므로 `git diff` 로 따로 본다.
6. 보고에 "PDF 원본, 수동 반영"과 고친 조문을 적는다.

`check_updates.py --check-revisions` 도 이런 규정을 "판정 불가"로 보고한다. PDF 의 마지막 개정일을 마크다운과 직접 비교한다.

## 관련 파일

- `tools/parse_preview.py` — 미리보기 → RAW 마크다운
- `tools/reformat_regulation.py` — RAW → 저장소 양식 (규칙 기반, 파일 길이 무관)
- `tools/regulations.json` — 규정 인덱스(name/file_no/section/domain/audience/local_path)
- `tools/taxonomy.py` — `domain`(업무영역)/`audience`(적용대상) 허용 어휘 SSOT
- `tools/check_updates.py` — fileNo 변동 감지(주간 워크플로용, 이 스킬이 호출하지는 않음)
