import pytest

from pdf2rows.cleanup import clean_glyphs
from pdf2rows.model import Glyph


def g(text, x0, x1=None):
    return Glyph(text, x0, x1 if x1 is not None else x0 + 8, "Noto-Serif-JP", 13.5)


def test_duplicate_glyph_at_same_position_is_dropped():
    # 実PDFでは合字「ﬁ」が同じ座標に2回入っている
    cleaned = clean_glyphs([g("e", 90), g("ﬁ", 98), g("ﬁ", 98), g("n", 106)])
    assert "".join(x.text for x in cleaned) == "efin"


def test_ligatures_are_expanded():
    cleaned = clean_glyphs([g("D", 0), g("i", 8), g("ﬀ", 16), g("e", 24)])
    assert "".join(x.text for x in cleaned) == "Diffe"


def test_same_letter_at_different_positions_is_kept():
    cleaned = clean_glyphs([g("l", 0), g("l", 4.5)])
    assert "".join(x.text for x in cleaned) == "ll"


def test_slanted_glyph_box_is_narrowed_back():
    # 疑似イタリック(行列の c 成分 0.187 / d 成分 0.75 = 傾き 0.25)は、
    # 外接矩形が「文字サイズ × 傾き」だけ右へ広がり、後ろの空白を食ってしまう
    from pdf2rows.cleanup import upright_x1
    assert upright_x1(249.65, 13.5, (0.75, 0.0, 0.187, 0.75, 0, 0)) == pytest.approx(249.65 - 13.5 * 0.187 / 0.75)


def test_upright_glyph_box_is_unchanged():
    from pdf2rows.cleanup import upright_x1
    assert upright_x1(201.88, 13.5, (0.75, 0.0, 0.0, 0.75, 0, 0)) == 201.88
