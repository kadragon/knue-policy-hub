# Table parser follow-up verification

Date: 2026-10-10

## Implemented safeguards

- Preserve an occupied rowspan slot when a later colspan overlaps it.
- Join standalone middle-dot pieces in a wrapped label. Join single Hangul
  characters, but keep single numeric and Latin values separated.
- Reject RAW input whose source title differs from the expected regulation.
  Ignore spacing differences and an explicit trailing ` 전문` label. Accept a
  separately supplied `--source-name` for an index entry with `official_name`,
  and preserve that official title beneath the repository H1.
- Recognize `변경` history lines and appendix identifiers such as `제2의2호`.
- Check area-unit normalization at the Markdown quality gate, including content
  inserted outside the RAW conversion path.
- Skip changed/new/deleted candidates whose website title is duplicated. The
  local index remains unchanged until the preview resolves that identity.
- Fetch a new regulation preview once in the update-regulations skill.
- Wait for the Synap viewer's observed completion signal instead of treating a
  stable text length as proof that the document finished loading. A stalled
  viewer fails before returning any Markdown.

## Source-backed document repairs

Seventeen regulations were changed. Horizontal-span repetitions were removed,
misaligned rows in the education-graduate rules were restored, the school rules
were given their actual tables, revision histories were normalized, and missing
forms were restored for housing, intellectual property, employee conduct,
overseas travel, and facility use. Housing articles 11–18 were also absent from
the stored document and were restored from the complete official preview.

The school rules viewer exposes only 15 of its declared 46 pages. Its official
HWP was downloaded from
`https://www.knue.ac.kr/downloadContentsFile.do?key=392&fileNo=1598` and converted
with an isolated `pyhwp` tool environment:

```sh
uv tool run --from pyhwp --with six --with lxml hwp5html \
  --html --output /tmp/knue-policy-followups/1598.hwp.html \
  /tmp/knue-policy-followups/1598.hwp
```

All six original HWP tables matched unique, contiguous ranges of the stored text
after removing whitespace and Markdown punctuation. Only those ranges were
replaced; unrelated school-rule prose was retained. This was a one-time recovery,
not a new runtime dependency or an automatic HWP fallback.

The previously reported space-management header defect was disproved by the
official preview and a screenshot: `교양(공통)강의실` is the parent of two separate
columns, `기본` and `배정`. Its existing folded headers were retained.

## Verification

- 32 local regression tests pass, including delayed/incomplete viewer loading,
  ambiguous-title comparisons, source identity, numeric lists, and table spans.
- Ruff passes with the repository CI flags.
- All 97 indexed Markdown files pass the full quality gate.
- A source-cell audit checks 2,565 nonempty HTML/HWP table cells against the 17
  changed documents. 2,562 cell texts remain contiguous after whitespace and
  Markdown punctuation normalization. The remaining three source cells are the
  education-graduate grading columns, which the stored document expresses as ten
  rows. All ten grade/range/point triples were checked against those columns;
  the conventional `0`/Greek `ο` glyph difference was normalized for that check.
- No distinct numeric token from the pre-change versions of the 17 documents is
  absent after the repairs. This is an additional loss check, not proof of every
  number's row/column association; source-backed table comparison supplies that
  association check.
- Live parsing succeeds for space management (927), graduate degree conferral
  (1584), student researchers (1597), education-graduate rules (1655), and
  intellectual property (946).
- The live regulation list contains 97 entries and reports no file-number
  changes. Duplicate website labels remain visible in the JSON report.

These checks address the recorded parser/document findings. They are not a fresh
revision-date audit of all 97 regulations. Track follow-up work in
[GitHub Issues](https://github.com/kadragon/knue-policy-hub/issues).

## Wrapped-label follow-up

The finance regulation's [official preview (fileNo 1693)](https://www.knue.ac.kr/www/previewMenuCntFile.do?key=392&fileNo=1693)
was parsed again on 2026-10-10. Its first table row contains the exact pieces
`입학인재` and `관리과`. This header was already repaired as `입학인재관리과`
in the stored Markdown during the source-backed document repairs above.

The parser now carries that confirmed correction in a file-number-scoped mapping.
It joins only an exact first-row cell match. The same pieces in body cells or
other documents retain ` / `, as do `합격` / `불합격`, numeric lists, and changed
or annotated labels. No cell-width or general word-concatenation heuristic is
used. Other multi-character labels still require source verification.

The live preview's before/after RAW diff changes only `입학인재 / 관리과` to
`입학인재관리과`; all other content is identical. Regression tests failed before
implementation and pass afterward. No regulation file needed editing.

Inline letter spacing is preserved as the corpus convention; see
[Regulation transcription conventions](editorial-conventions.md).

## Automated HWP recovery

Incomplete previews now download the official HWP for the same file number from
`https://www.knue.ac.kr/downloadContentsFile.do?key=392&fileNo=<N>`.
A complete preview keeps the existing DOM path. The fallback runs only when the
viewer completion wait times out; other browser errors still fail normally.

`tools/hwp_fallback.py` uses pinned `pyhwp==0.1b15` with `six` and `lxml` from the
locked tools environment. Its subprocess has a 120-second conversion deadline
and reads every HWP body section before running the HTML transform directly.
Unlike the converter CLI, this propagates parse failures instead of accepting
an exit-zero result after a logged error. Source paragraph strings, including
repeated values, must occur in both the converted HTML and the final RAW Markdown.
Longer paragraphs reserve their output spans first; consumed text cannot serve as
evidence for another paragraph or cell. HTML paragraph boundaries and Markdown
line boundaries remain explicit so matches cannot cross adjacent numeric values.
Table bullets retain their literal form,
while ordinary prose may use the existing Markdown list conversion.
Existing DOM table extraction preserves spans and cells. Doubled spaces in HWP
prose are collapsed before RAW conversion so they cannot invent table columns.

Recovery rejects HTTP errors, non-compound downloads, invalid or protected HWP,
conversion failures/timeouts, omitted text, and unsupported drawings/images.
HTML extraction runs with page scripts disabled and asset requests blocked.
Temporary downloads and the recovery browser context are removed on failure too.
No partial viewer text is returned when recovery fails. HWPX and OCR remain
unsupported. A PDF-only source (fileNo 1711 redirects its preview to a PDF) stops
with its own message; the update-regulations skill describes the manual path.
Text coverage checks do not prove visual layout fidelity; unusual
objects are rejected rather than guessed.

Local regression tests cover routing, unchanged complete-preview behavior,
download identity/errors, conversion timeout/corruption, HTML and Markdown loss,
repeated-cell loss, images, and prose spacing. Live verification on 2026-10-10
uses the school rules (fileNo 1598), whose preview stops at page 15 of 46, and
checks the full automatic path, all six tables, and the final certificate form.
