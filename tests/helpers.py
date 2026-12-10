"""テスト用に合成の Line を組み立てる補助関数。"""
from pdf2rows.model import Glyph, Line

SERIF = "Noto-Serif-JP"
MONO = "BIZ-UDGothic"
ARIAL = "ArialMT"
ARIAL_BOLD = "Arial-BoldMT"


def glyphs(text: str, x0: float = 35.6, font: str = SERIF, size: float = 13.5,
           char_w: float | None = None, space_w: float | None = None) -> list[Glyph]:
    """text を等幅で並べた Glyph 列。空白は Glyph にせず隙間として表す(実PDFと同じ)。"""
    char_w = char_w if char_w is not None else size * 0.5
    space_w = space_w if space_w is not None else char_w
    out, x = [], x0
    for ch in text:
        if ch == " ":
            x += space_w
            continue
        out.append(Glyph(ch, x, x + char_w, font, size))
        x += char_w
    return out


def line(text: str, page: int = 1, top: float = 100.0, **kw) -> Line:
    return Line(page=page, top=top, glyphs=tuple(glyphs(text, **kw)))


def code_line(text: str, page: int = 1, top: float = 100.0) -> Line:
    """コードブロックの行(x=53.6 起点、10.5pt 等幅、1文字 5.25pt)。"""
    return line(text, page, top, x0=53.6, font=MONO, size=10.5, char_w=5.25)


def mixed_line(parts: list[tuple[str, float]], page: int = 1, top: float = 100.0,
               font: str = SERIF) -> Line:
    """(文字列, サイズ) の並びで、上付き数字のようにサイズが混ざる行を作る。"""
    out, x = [], 35.6
    for text, size in parts:
        gs = glyphs(text, x0=x, font=font, size=size, space_w=13.5 * 0.5)
        out.extend(gs)
        x = (gs[-1].x1 if gs else x) + (13.5 * 0.5 if text.endswith(" ") else 0)
    return Line(page=page, top=top, glyphs=tuple(out))
