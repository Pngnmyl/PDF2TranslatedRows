"""行の並びを、見出し・段落・コードのブロックにまとめる。

- ヘッダー・フッターと定型文は捨てる
- 脚注欄の番号行が現れたら、それ以降はその番号の脚注に属する
  (脚注が各ページの下にある本は、profile.footnotes_per_page で、次のページの先頭から本文に戻る)
- 段落はページをまたいで続く(ページ末で文が切れていても1文に戻せる)
- 同じページ内で行間が大きく空いたら、別の段落とみなす
"""
from pdf2rows.classify import classify_line
from pdf2rows.model import Block, BlockKind, Line, LineKind
from pdf2rows.profile import DEFAULT_PROFILE, Profile
from pdf2rows.textline import line_to_piece

_SKIPPED = {LineKind.PAGE_FURNITURE, LineKind.BOILERPLATE}


def build_blocks(lines: list[Line], profile: Profile = DEFAULT_PROFILE) -> list[Block]:
    blocks: list[Block] = []
    footnote: int | None = None  # None の間は本文
    current: Block | None = None
    last_line: Line | None = None  # current に最後に入れた行
    # 脚注に入る前の本文の続き(ページをまたぐ文を、脚注を挟んでもつなげるため)
    body_current: Block | None = None
    body_last: Line | None = None
    previous_page: int | None = None

    def start(kind: BlockKind) -> Block:
        block = Block(kind=kind, footnote=footnote)
        blocks.append(block)
        return block

    for line in lines:
        kind = classify_line(line, profile)
        if kind in _SKIPPED:
            continue

        if profile.footnotes_per_page and footnote is not None and line.page != previous_page:
            # 脚注はそのページの下で終わる。ページが変わったら、脚注に入る前の本文の続きに戻る
            footnote, current, last_line = None, body_current, body_last
        previous_page = line.page

        if kind == LineKind.FOOTNOTE_MARKER:
            footnote = int(line.raw_text)
            current = None
            continue

        if kind == LineKind.CODE:
            if current is None or current.kind != BlockKind.CODE:
                current = start(BlockKind.CODE)
            current.code_lines.append(line)
        else:
            block_kind = BlockKind.HEADING if kind == LineKind.HEADING else BlockKind.TEXT
            if not _continues(current, block_kind, last_line, line, profile.paragraph_gap_ratio):
                current = start(block_kind)
            current.pieces.append(line_to_piece(line))
        last_line = line
        if footnote is None:
            body_current, body_last = current, last_line

    return blocks


def _continues(current: Block | None, kind: BlockKind, last: Line | None, line: Line, gap_ratio: float) -> bool:
    """line が current ブロックの続きかどうか。"""
    if current is None or current.kind != kind or last is None:
        return False
    if last.page != line.page:
        return True  # ページ送りで段落が分かれたわけではない
    # 行の主サイズのこの倍数より行頭位置が離れたら段落の区切り
    # (例: ある技術書のPDFでは、本文 13.5pt は行送り約20・段落間約34、脚注 10pt は行送り約15)
    return line.top - last.top <= line.main_size * gap_ratio
