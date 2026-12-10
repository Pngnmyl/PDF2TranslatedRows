from pdf2rows.blocks import build_blocks
from pdf2rows.model import BlockKind
from pdf2rows.rows import blocks_to_rows, page_label
from tests.helpers import ARIAL, ARIAL_BOLD, code_line, line, mixed_line


def test_page_label_uses_en_dash_for_ranges():
    assert page_label(3, 3) == "3"
    assert page_label(3, 4) == "3–4"


def test_header_footer_are_dropped_and_paragraph_continues_across_pages():
    lines = [
        line("write the keyword and then list the names of the extra", page=3, top=780),
        line("https://example.com 3/16", page=3, top=819, font=ARIAL, size=8.0),
        line("2026/10/14 9:22 Chapter", page=4, top=16, font=ARIAL, size=8.0),
        line("settings. A short example is shown below:", page=4, top=30),
    ]
    blocks = build_blocks(lines)
    assert [b.kind for b in blocks] == [BlockKind.TEXT]
    body, _ = blocks_to_rows(blocks)
    assert [(r.page, r.text) for r in body] == [
        ("3–4", "write the keyword and then list the names of the extra settings."),
        ("4", "A short example is shown below:"),
    ]


def test_large_vertical_gap_starts_new_paragraph():
    lines = [line("First paragraph ends here", top=100), line("second starts", top=135)]
    assert len(build_blocks(lines)) == 2


def test_heading_text_and_code_become_categorised_rows():
    lines = [
        line("Defining New Functions", top=100, font=ARIAL_BOLD, size=20.2),
        line("It looks like this:", top=140),
        code_line("(defun name ())", top=170),
    ]
    body, footnotes = blocks_to_rows(build_blocks(lines))
    assert [(r.number, r.category, r.text) for r in body] == [
        (1, "見出し", "Defining New Functions"),
        (2, "本文", "It looks like this:"),
        (3, "コード", "(defun name ())"),
    ]
    assert footnotes == []


def test_footnote_refs_are_attached_to_the_sentence_they_follow():
    lines = [mixed_line([("Any symbol works.", 13.5), ("2", 9.0), (" Usually names are short.", 13.5)])]
    body, _ = blocks_to_rows(build_blocks(lines))
    assert [(r.text, r.footnote_refs) for r in body] == [
        ("Any symbol works.", (2,)),
        ("Usually names are short.", ()),
    ]


def test_footnote_area_rows_get_footnote_categories_and_own_numbering():
    lines = [
        line("Body sentence.", page=14, top=440),
        line("4", page=14, top=710, size=9.0),
        line("For example, the following:", page=14, top=713, size=10.0),
        code_line("(documentation 'foo 'function)", page=14, top=737),
        line("returns the string.", page=14, top=760, size=10.0),
        line("5", page=15, top=69, size=9.0),
        line("In languages that lack them.", page=15, top=72, size=10.0),
    ]
    body, footnotes = blocks_to_rows(build_blocks(lines))
    assert [r.text for r in body] == ["Body sentence."]
    assert [(r.number, r.page, r.category, r.text) for r in footnotes] == [
        (1, "14", "脚注4", "For example, the following:"),
        (2, "14", "脚注4・コード", "(documentation 'foo 'function)"),
        (3, "14", "脚注4", "returns the string."),
        (4, "15", "脚注5", "In languages that lack them."),
    ]


def test_paragraph_gap_threshold_comes_from_the_profile():
    from dataclasses import replace

    from pdf2rows.profile import DEFAULT_PROFILE

    lines = [line("First paragraph ends here.", top=100), line("Second one starts here.", top=130)]  # 行間30 = 13.5pt の約2.2倍

    assert len(build_blocks(lines)) == 2  # 既定(2.0倍)では別段落
    assert len(build_blocks(lines, replace(DEFAULT_PROFILE, paragraph_gap_ratio=3.0))) == 1


# --- ページごとに脚注がある本(脚注の番号行が、ページの下に現れる) ---
from dataclasses import replace

from pdf2rows.profile import DEFAULT_PROFILE


def _page_with_footnote_then_next_page():
    return [
        line("Body one on page one.", page=1, top=100),
        line("1", page=1, top=700, size=8.0),  # 脚注欄の番号
        line("A footnote text.", page=1, top=715, size=10.0),
        line("Body two on page two.", page=2, top=100),
    ]


def test_by_default_footnotes_continue_to_the_end_because_the_first_book_collects_them_at_the_end():
    _, footnotes = blocks_to_rows(build_blocks(_page_with_footnote_then_next_page()))
    assert [r.text for r in footnotes] == ["A footnote text.", "Body two on page two."]


def test_per_page_footnotes_end_at_the_page_break_so_the_next_page_is_body_again():
    profile = replace(DEFAULT_PROFILE, footnotes_per_page=True)
    body, footnotes = blocks_to_rows(build_blocks(_page_with_footnote_then_next_page(), profile))
    assert [r.text for r in footnotes] == ["A footnote text."]
    assert [r.text for r in body] == ["Body one on page one.", "Body two on page two."]


def test_per_page_footnotes_do_not_cut_a_sentence_that_runs_over_the_page():
    profile = replace(DEFAULT_PROFILE, footnotes_per_page=True)
    lines = [
        line("The sentence begins here and", page=1, top=100),
        line("1", page=1, top=700, size=8.0),
        line("A footnote text.", page=1, top=715, size=10.0),
        line("ends on the next page.", page=2, top=100),
    ]
    body, footnotes = blocks_to_rows(build_blocks(lines, profile))
    assert [(r.page, r.text) for r in body] == [("1–2", "The sentence begins here and ends on the next page.")]
    assert [r.text for r in footnotes] == ["A footnote text."]
