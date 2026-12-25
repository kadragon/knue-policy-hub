# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Purpose

Korean National University of Education (KNUE) regulation document repository. Markdown versions of official regulations are stored under `규정/` for AI training and RAG systems. `tools/regulations.json` is the master index.

## Agent Task Queue

Track agent work in GitHub issues labeled `task-queue`.

## Key Commands

```bash
# Install/sync Python deps (uv project root is tools/)
cd tools && uv sync && uv run playwright install chromium

# Check website for fileNo changes (read-only)
uv run --project tools python tools/check_updates.py

# Check and apply changes to regulations.json
uv run --project tools python tools/check_updates.py --update

# Detect body revisions that kept the same fileNo (parses all previews, ~10 min)
uv run --project tools python tools/check_updates.py --check-revisions [--workers N]

# Compare two versions of a regulation (old.md new.md) → HTML of changed articles only
uv run --project tools python tools/compare_articles.py old.md new.md --out diff.html
# Add --ignore-whitespace when the copies differ only in line wrapping or spacing (all whitespace ignored)

# Run the table-parser tests (local HTML fixtures, no network)
uv run --project tools --with pytest pytest tools/tests -q

# Parse a regulation preview page → RAW markdown
uv run --project tools python tools/parse_preview.py --file-no <N>

# Convert RAW markdown → repository format
uv run --project tools python tools/reformat_regulation.py \
  --raw /tmp/raw_<N>.md --reg-name "<규정명>" --out "<DEST>"
```

The converter refuses a source that seems to hold a personal address or resident number. Pass
`--personal-data-confirmed` only after a person has checked the lines it names.

To process pending GitHub issues from the weekly workflow, use the `/update-regulations` skill.

## Architecture

### Data Model

`tools/regulations.json` has three top-level keys:
- `source_url` — KNUE website to scrape
- `last_checked` — ISO timestamp of last check
- `regulations` — array of `{ name, file_no, section, domain, audience, local_path }`,
  plus optional `official_name`

`local_path` maps to `규정/<section>/<name>.md`. `section` follows the `제N편/제N장` hierarchy.

`section` is the official codebook hierarchy and does not track who a regulation binds or
which office owns it, so two orthogonal tags are stored alongside it:
- `domain` — single business area (학사·교육과정, 연구·산학, 교원인사, …)
- `audience` — one or more bound parties (학부생, 대학원생, 전임교원, 교직원, …)

Allowed values live in `tools/taxonomy.py` (`DOMAINS` / `AUDIENCES`) — the single source of
truth. `check_quality.py` fails on a missing or off-vocabulary tag, so `check_updates.py --update`
only reports new regulations; the skill adds the complete entry together with the markdown file.

`name` is the KNUE site's list label. When a regulation's own title differs from that label,
record the document's title in `official_name` — `check_quality.py` compares the title line
inside the markdown against it.

**Site list labels are not trustworthy.** The `<a title=...>` attribute sometimes carries the
previous row's name, so two fileNos can surface under one name (fileNo 1596 is 「교수회 규정」
but is listed as 「교수회평의회 규정」). `check_updates.py` warns on duplicate titles; always
confirm the real name from the preview body before registering a new regulation, or the new
file will overwrite an existing one.

### Regulation Update Pipeline

```
KNUE website → check_updates.py → GitHub issues (regulation-update label)
                                  → index pull request (automation/regulations-index), merged by a person
  → update-regulations skill → parse_preview.py → reformat_regulation.py
                             → markdown file + regulations.json local_path/section update
                             → commit on regulation-sync/YYYY-MM-DD branch
```

**fileNo changes are not the only signal.** A regulation can be revised while keeping its
fileNo, in which case the weekly diff reports "변경 사항 없음" and the markdown silently goes
stale (an audit on 2026-08-31 found 7 such files, one three revisions behind). `--check-revisions`
compares the latest date in each preview body against the local markdown to catch those; it
parses every preview with Playwright (~10 min), so it is opt-in and not part of the CI job —
run it periodically by hand.

The CI workflow (`check-regulation-updates.yml`, runs Monday 00:00 UTC) runs `check_updates.py --json --update` once, creates issues from that report, then opens or updates one pull request with the matching index (`main` accepts only checked commits). A person presses **Approve workflows to run** on it, because GitHub holds the checks of a pull request made with `GITHUB_TOKEN`, and merges it. Every push to `main` that changes `regulations.json` runs the workflow again; it closes the outdated issues once the index matches the website. After that merge `regulations.json` has the updated `file_no` values, and the skill updates the markdown files. New regulations are never in that pull request: their issue stays open until the skill adds the entry and the file.

### Regulation File Format

Files use the convention: `규정/<section>/<name>.md`

Expected structure after `reformat_regulation.py`:
- First line: `# <규정명>`
- Enforcement history lines (공포/개정) before `---` divider
- `## 제N장` for chapters, `## 제N절` for sections
- `## 제N조(조문제목)` or `### 제N조(조문제목)` for articles (three `#` when chapters exist)
- `## 부칙`, `## 별표`, etc. for appendices (`### 부칙` etc. when chapters exist, matching article level)

Quality gate: `_md_problems()` in `tools/check_quality.py` is the authority (first line
`# <REG_NAME>`, minimum length, a `## ` header, body title vs `official_name`, 부칙 as headers,
no characters `reformat_regulation.py` would normalize) — read it rather than restating thresholds here.
`_structure_problems()` fails a file whose chapter or article lines lost their headings or whose
numbers have a gap. Known losses in stored files are listed in `_UNREPAIRED_ARTICLES`, which
`--candidate` ignores; remove an entry when its file is repaired.

### Tools

| File | Role |
|------|------|
| `tools/check_updates.py` | Scrapes KNUE site, diffs against `regulations.json`, optionally applies changes; `--check-revisions` also diffs revision dates |
| `tools/file_update_issues.py` | Weekly CI step: `check_updates.py --json` report → one `regulation-update` issue per change, skipping issues already filed; `--close-outdated` closes change/new issues whose fileNo is neither in the index nor on the website, plus deletion issues whose regulation is still in the index, and does nothing while an index update is unmerged; an entry without `local_path` stays `[신규 규정]` when renumbered; owns the titles and body labels the skill reads |
| `tools/propose_index_update.py` | Weekly CI step: puts the updated index on the bot branch and opens, updates or closes its single pull request; never approves or merges |
| `tools/parse_preview.py` | Playwright headless scraper: preview URL → RAW markdown |
| `tools/extract_body.js` | `parse_preview.py`가 페이지에서 평가하는 DOM→텍스트/표 추출기 (`tools/tests/test_extract_body.py`가 로컬 fixture로 검증) |
| `tools/reformat_regulation.py` | Rule-based RAW → repository format converter |
| `tools/compare_articles.py` | Stdlib CLI: two versions of one regulation's markdown → local HTML table of only the added/deleted/modified articles, paired by body article number (제N조의M); 부칙·별표·별지 excluded, renumbered articles not guessed; `--ignore-whitespace` ignores line-break and spacing differences inside articles (review aid, not the official 신구조문대비표) |
| `tools/taxonomy.py` | `domain`/`audience` allowed-value vocabulary (SSOT) |
| `tools/check_quality.py` | JSON integrity + taxonomy + markdown quality gate + agent-prompt axis sync (CI) |

`check_quality.py --candidate FILE NAME` checks one generated file before its index
entry is complete. It uses the registered title and optional official name when available.
Run the full check after the batch to validate the index and taxonomy.

PR mode (`--files`/`--files-from`, what CI runs on pull
requests) checks only the listed markdown files. Whole-repo checks — JSON integrity, taxonomy,
agent-prompt axis sync — must be called *outside* the `if not pr_mode:` branch, or they never
run in CI at all.

## Branching

The `update-regulations` skill creates `regulation-sync/YYYY-MM-DD` branches. All regulation content work goes through that pattern. The weekly CI job owns `automation/regulations-index` and overwrites it; do not commit to that branch.
