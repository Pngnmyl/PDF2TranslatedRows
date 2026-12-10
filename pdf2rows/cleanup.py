"""PDF特有の文字の乱れを直す。"""
import unicodedata

from pdf2rows.model import Glyph

# この距離(pt)以内に同じ文字があれば、重複して描かれたものとみなす
DUPLICATE_TOLERANCE = 0.5

# 合字(ﬁ ﬂ ﬀ ﬃ ﬄ)は U+FB00〜U+FB06
_LIGATURES = {chr(c) for c in range(0xFB00, 0xFB07)}


def upright_x1(x1: float, size: float, matrix: tuple[float, ...]) -> float:
    """斜体を傾け変換で作っている文字の右端を、傾ける前の位置に戻す。

    matrix はPDFのテキスト行列 (a, b, c, d, e, f)。c/d が水平方向の傾き。
    傾いた文字の外接矩形は「サイズ × 傾き」だけ右に広がるので、その分を差し引く。
    """
    a, b, c, d, *_ = matrix
    if not d or not c:
        return x1
    return x1 - size * abs(c / d)


def clean_glyphs(glyphs: list[Glyph]) -> list[Glyph]:
    out: list[Glyph] = []
    for glyph in glyphs:
        if out and _is_duplicate(out[-1], glyph):
            continue
        if glyph.text in _LIGATURES:
            glyph = Glyph(unicodedata.normalize("NFKC", glyph.text), glyph.x0, glyph.x1, glyph.font, glyph.size)
        out.append(glyph)
    return out


def _is_duplicate(a: Glyph, b: Glyph) -> bool:
    # 直前の文字は合字展開済みのことがあるので、正規化して比べる
    same_text = unicodedata.normalize("NFKC", a.text) == unicodedata.normalize("NFKC", b.text)
    return same_text and abs(a.x0 - b.x0) <= DUPLICATE_TOLERANCE
