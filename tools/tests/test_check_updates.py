"""Ambiguous website titles must never seed or replace local regulations."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_updates import compare, latest_date  # noqa: E402


def entry(fno, name):
    return {"file_no": fno, "name": name, "section": "제1편/제1장", "local_path": f"규정/{name}.md"}


def test_duplicate_title_preserves_missing_local_entry_and_skips_seeding():
    stored = [entry(1, "규정 A"), entry(2, "규정 B")]
    changed, new, removed = compare(stored, {3: "규정 A", 4: "규정 A", 5: "규정 B", 6: "규정 C"})
    assert changed == [{"name": "규정 B", "old_file_no": 2, "new_file_no": 5,
                        "section": "제1편/제1장", "local_path": "규정/규정 B.md"}]
    assert new == [{"name": "규정 C", "file_no": 6}]
    assert removed == []


def test_duplicate_title_with_existing_file_number_skips_only_ambiguous_new_entry():
    assert compare([entry(1, "규정 A")], {1: "규정 A", 2: "규정 A"}) == ([], [], [])


def test_unambiguous_deletion_still_reported():
    assert compare([entry(1, "규정 A")], {}) == ([], [], [{"name": "규정 A", "file_no": 1, "section": "제1편/제1장",
                                                             "local_path": "규정/규정 A.md"}])


def test_title_match_on_an_indexed_file_number_is_not_a_change(capsys):
    # The site lists 1596 (교수회 규정) under the title of 1595; then 1595 disappears.
    stored = [entry(1595, "교수회평의회 규정"), entry(1596, "교수회 규정")]
    assert compare(stored, {1596: "교수회평의회 규정"}) == ([], [], [])
    warning = capsys.readouterr().err
    assert "1595" in warning and "1596" in warning


def test_preview_dates_split_into_history_cells_match_the_converted_dates():
    from parse_preview import convert_to_markdown
    from reformat_regulation import reformat

    raw = convert_to_markdown([
        "시험 규정", "제정 2023. 1. 1.",
        "개정 2024.  2. 29.", "개정 2026. 12.  21.", "제1조(목적) 시험",
    ])
    assert latest_date(raw) == latest_date(reformat(raw, "시험 규정")) == "2026-12-21"


def test_revision_date_immediately_before_the_closing_bracket():
    assert latest_date("제정 2020. 1. 1.\n제2조 삭제〈2022. 6. 30〉") == "2022-06-30"


def test_impossible_dates_do_not_supersede_the_last_valid_revision():
    assert latest_date("개정 2024. 2. 29.\n개정 2025. 2. 29.\n개정 2026. 4. 31.") == "2024-02-29"
