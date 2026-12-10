from pdf2rows.classify import classify_line
from pdf2rows.model import LineKind
from tests.helpers import ARIAL, ARIAL_BOLD, MONO, code_line, line


def test_small_arial_header_and_footer_are_page_furniture():
    assert classify_line(line("2026/10/14 9:22 Functions", font=ARIAL, size=8.0)) == LineKind.PAGE_FURNITURE
    assert classify_line(line("https://example.com/book/chapter 1/16", font=ARIAL, size=8.0)) == LineKind.PAGE_FURNITURE


def test_bold_arial_is_heading():
    assert classify_line(line("Optional Parameters", font=ARIAL_BOLD, size=20.2)) == LineKind.HEADING


def test_indented_monospace_line_is_code():
    assert classify_line(code_line("(defun foo (x) (* 2 x))")) == LineKind.CODE


def test_inline_code_inside_body_line_does_not_make_it_code():
    # 本文と同じ左端に等幅フォントで書かれた行は、コードブロックではなく本文扱い
    assert classify_line(line("DEFUN", font=MONO)) == LineKind.TEXT


def test_standalone_small_number_is_footnote_marker():
    assert classify_line(line("13", size=9.0)) == LineKind.FOOTNOTE_MARKER


def test_copyright_notice_is_boilerplate():
    assert classify_line(line("Copyright © 2003-2005, Example Author", size=10.0)) == LineKind.BOILERPLATE


def test_ordinary_sentence_is_text():
    assert classify_line(line("Most of the language is built from small functions.")) == LineKind.TEXT


# --- 本ごとのプロフィールで判定の基準を変えられる ---
from dataclasses import replace

from pdf2rows.profile import DEFAULT_PROFILE


def test_heading_font_comes_from_the_profile():
    other_book = replace(DEFAULT_PROFILE, heading_font="Times-Bold")

    assert classify_line(line("Chapter 1", font="Times-Bold", size=20.0), other_book) == LineKind.HEADING
    # この本ではArialの太字は見出しではない
    assert classify_line(line("Chapter 1", font=ARIAL_BOLD, size=20.0), other_book) == LineKind.TEXT


def test_code_indent_and_mono_fonts_come_from_the_profile():
    other_book = replace(DEFAULT_PROFILE, mono_font_keywords=("Consolas",), code_min_x0=20.0)

    assert classify_line(line("(+ 1 2)", font="Consolas", size=10.0, x0=30.0), other_book) == LineKind.CODE
    assert classify_line(line("(+ 1 2)", font=MONO, size=10.0, x0=30.0), other_book) == LineKind.TEXT


def test_boilerplate_patterns_come_from_the_profile():
    other_book = replace(DEFAULT_PROFILE, boilerplate=(r"^Draft\d",))

    assert classify_line(line("Draft 3 - do not copy", size=10.0), other_book) == LineKind.BOILERPLATE
    assert classify_line(line("Copyright © 2003", size=10.0), other_book) == LineKind.TEXT


def test_without_a_profile_the_original_book_settings_apply():
    assert classify_line(line("Optional Parameters", font=ARIAL_BOLD, size=20.2)) == LineKind.HEADING
