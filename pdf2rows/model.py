"""パイプライン全体で受け渡すデータ型。

PDFライブラリに依存しない形にしておくことで、
抽出以外の処理をすべて合成データでテストできるようにしている。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


@dataclass(frozen=True)
class Glyph:
    """PDF上の1文字。空白文字は含まない(位置の隙間から復元する)。"""

    text: str
    x0: float
    x1: float
    font: str  # サブセット接頭辞(例: "ABCDEF+")を除いたフォント名
    size: float


@dataclass(frozen=True)
class Line:
    """PDF上の1行。page は1始まり。"""

    page: int
    top: float
    glyphs: tuple[Glyph, ...]

    @property
    def x0(self) -> float:
        return min(g.x0 for g in self.glyphs)

    @property
    def raw_text(self) -> str:
        """空白なしで文字を連結しただけの文字列(判定用)。"""
        return "".join(g.text for g in self.glyphs)

    @property
    def main_size(self) -> float:
        """行内で最も多く使われている文字サイズ。"""
        sizes = [round(g.size, 1) for g in self.glyphs]
        return max(set(sizes), key=sizes.count)


class LineKind(Enum):
    PAGE_FURNITURE = "page_furniture"  # ヘッダー・フッター
    BOILERPLATE = "boilerplate"  # 著作権表示など、表に含めない行
    HEADING = "heading"
    CODE = "code"
    FOOTNOTE_MARKER = "footnote_marker"  # 脚注欄の先頭にある番号だけの行
    TEXT = "text"


class BlockKind(Enum):
    HEADING = "heading"
    TEXT = "text"
    CODE = "code"


@dataclass(frozen=True)
class TextPiece:
    """1行分の整形済みテキスト。

    footnote_refs は (text 内の位置, 脚注番号) の組。
    本文中の上付き脚注番号は text から取り除き、位置だけ残す。
    """

    text: str
    page: int
    footnote_refs: tuple[tuple[int, int], ...] = ()


@dataclass
class Block:
    """見出し・段落・コードのまとまり。

    footnote が None なら本文、数値ならその番号の脚注に属する。
    """

    kind: BlockKind
    footnote: int | None
    pieces: list[TextPiece] = field(default_factory=list)  # 見出し・段落用
    code_lines: list[Line] = field(default_factory=list)  # コード用(桁位置の復元に座標が要る)


@dataclass(frozen=True)
class Row:
    """スプレッドシートの1行(和訳・解説は後段のLLMで埋める)。"""

    number: int
    page: str  # "3" または ページをまたぐ場合 "3–4"
    category: str  # 見出し / 本文 / コード / 脚注N / 脚注N・コード
    text: str
    footnote_refs: tuple[int, ...] = ()
