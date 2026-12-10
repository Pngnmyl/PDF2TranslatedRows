"""新しい本のPDFを読む前に、フォント・文字サイズ・左端位置の使われ方を一覧にする。

プロフィールの設定値(見出しのフォント、コードの字下げなど)を決める手がかりにする。
同じ(フォント, 文字サイズ, 左端位置)の行をまとめ、件数の多い順に並べる。
一番多いものがたいてい本文で、見出しは大きく太い字、コードは等幅で字下げされている。
"""
from collections import Counter
from dataclasses import dataclass

from pdf2rows.model import Line
from pdf2rows.textline import line_to_piece

SAMPLE_MAX = 60


@dataclass(frozen=True)
class FontGroup:
    count: int
    font: str
    size: float
    x0: int
    sample: str
    pages: tuple[int, int]


def describe_lines(lines: list[Line], top: int = 25) -> list[FontGroup]:
    groups: dict[tuple, dict] = {}
    for line in lines:
        font = Counter(g.font for g in line.glyphs).most_common(1)[0][0]  # 行の中で一番多いフォント
        key = (font, round(line.main_size, 1), round(line.x0))
        # 見本は、文字の隙間から空白を戻した読める形にする
        g = groups.setdefault(key, {"count": 0, "sample": _shorten(line_to_piece(line).text), "first": line.page, "last": line.page})
        g["count"] += 1
        g["first"], g["last"] = min(g["first"], line.page), max(g["last"], line.page)

    found = [FontGroup(g["count"], k[0], k[1], k[2], g["sample"], (g["first"], g["last"])) for k, g in groups.items()]
    found.sort(key=lambda g: -g.count)  # 同数なら先に現れた順(sort は安定)
    return found[:top]


def _shorten(text: str) -> str:
    return text if len(text) <= SAMPLE_MAX else text[: SAMPLE_MAX - 1] + "…"


def format_table(groups: list[FontGroup]) -> str:
    font_width = max([len(g.font) for g in groups] + [len("フォント")])
    lines = [f"{'件数':>5}  {'フォント':<{font_width}}  {'文字サイズ':>8}  {'左端x':>5}  {'ページ':<7}  見本"]
    for g in groups:
        pages = f"{g.pages[0]}-{g.pages[1]}"
        lines.append(f"{g.count:>5}  {g.font:<{font_width}}  {g.size:>8}  {g.x0:>5}  {pages:<7}  {g.sample}")
    return "\n".join(lines)
