"""行の文字列化と、複数行の連結。

PDFの文字には空白が含まれないため、文字間の隙間から空白を復元する。
本文行は「単語の区切り」だけ分かればよいが、コード行は桁揃えが意味を持つので
文字のx座標から桁位置を計算して、字下げと位置揃えの空白を再現する。
"""
from statistics import median

from pdf2rows.model import Line, TextPiece

# 文字サイズに対するこの割合より広い隙間を、単語区切りの空白とみなす
SPACE_GAP_RATIO = 0.15

# 行の主サイズに対するこの割合より小さい数字を、上付きの脚注番号とみなす
SUPERSCRIPT_RATIO = 0.8


def line_to_piece(line: Line) -> TextPiece:
    """本文・脚注の1行を文字列にする。上付き脚注番号は取り除き、位置を記録する。"""
    main = line.main_size
    text = ""
    refs: list[tuple[int, int]] = []
    marker_digits = ""  # 読み取り中の脚注番号(2桁以上に対応)
    marker_pos = 0
    prev = None

    for g in sorted(line.glyphs, key=lambda g: g.x0):
        is_marker = g.text.isdigit() and g.size < main * SUPERSCRIPT_RATIO
        if is_marker:
            if not marker_digits:
                marker_pos = len(text)
            marker_digits += g.text
        else:
            if marker_digits:
                refs.append((marker_pos, int(marker_digits)))
                marker_digits = ""
            if prev is not None and g.x0 - prev.x1 > min(prev.size, g.size) * SPACE_GAP_RATIO:
                text += " "
            text += g.text
        prev = g

    if marker_digits:
        refs.append((marker_pos, int(marker_digits)))
    return TextPiece(text=text, page=line.page, footnote_refs=tuple(refs))


def join_pieces(pieces: list[TextPiece]) -> tuple[str, list[int], list[tuple[int, int]]]:
    """行を連結して段落の文字列にする。

    戻り値: (連結した文字列, 各文字のページ番号, 連結後の位置に直した脚注参照)
    """
    text = ""
    pages: list[int] = []
    refs: list[tuple[int, int]] = []

    for piece in pieces:
        if text:
            # 行末の単独ハイフン(mind-/bending)は語の一部なので詰める。
            # 行末の -- (ダッシュ)は原文の区切りなので、空白を入れて続ける。
            joiner = "" if text.endswith("-") and not text.endswith("--") else " "
            text += joiner
            pages.extend([pages[-1]] * len(joiner))
        offset = len(text)
        text += piece.text
        pages.extend([piece.page] * len(piece.text))
        refs.extend((offset + pos, number) for pos, number in piece.footnote_refs)

    return text, pages, refs


def code_block_text(lines: list[Line]) -> str:
    """コードブロックの行を、字下げ・桁揃え・空行を保ったまま文字列にする。"""
    if not lines:
        return ""
    left = min(line.x0 for line in lines)
    char_w = median(g.x1 - g.x0 for line in lines for g in line.glyphs)

    out: list[str] = []
    prev = None
    for line in lines:
        if prev is not None and prev.page == line.page:
            # 行送りの何行分空いているかで、空行の数を決める
            gap_lines = round((line.top - prev.top) / line.main_size)
            out.extend([""] * max(gap_lines - 1, 0))
        out.append(_place_by_column(line, left, char_w))
        prev = line
    return "\n".join(out)


def _place_by_column(line: Line, left: float, char_w: float) -> str:
    cells: list[str] = []
    for g in sorted(line.glyphs, key=lambda g: g.x0):
        col = round((g.x0 - left) / char_w)
        if col > len(cells):
            cells.extend([" "] * (col - len(cells)))
        cells.append(g.text)
    return "".join(cells)
