"""ブロックをスプレッドシートの行(1文・1見出し・1コードブロック)に変換する。"""
from pdf2rows.model import Block, BlockKind, Row
from pdf2rows.sentences import split_sentences
from pdf2rows.textline import code_block_text, join_pieces


def page_label(first: int, last: int) -> str:
    """ページ表記。ページをまたぐ場合は en dash で「3–4」とする。"""
    return str(first) if first == last else f"{first}–{last}"


def category(block: Block) -> str:
    if block.footnote is None:
        return {BlockKind.HEADING: "見出し", BlockKind.TEXT: "本文", BlockKind.CODE: "コード"}[block.kind]
    base = f"脚注{block.footnote}"
    return f"{base}・コード" if block.kind == BlockKind.CODE else base


def blocks_to_rows(blocks: list[Block]) -> tuple[list[Row], list[Row]]:
    """(本文の行, 脚注の行) を返す。番号はそれぞれ1から振る。"""
    body: list[Row] = []
    footnotes: list[Row] = []

    for block in blocks:
        target = body if block.footnote is None else footnotes
        for page, text, refs in _units(block):
            target.append(Row(len(target) + 1, page, category(block), text, refs))
    return body, footnotes


def _units(block: Block):
    """ブロックを (ページ表記, 文字列, 脚注参照) の単位に分ける。"""
    if block.kind == BlockKind.CODE:
        lines = block.code_lines
        yield page_label(lines[0].page, lines[-1].page), code_block_text(lines), ()
        return

    text, pages, refs = join_pieces(block.pieces)
    if block.kind == BlockKind.HEADING:
        yield page_label(pages[0], pages[-1]), text, _refs_in(refs, 0, len(text))
        return

    for start, end in split_sentences(text):
        yield page_label(pages[start], pages[end - 1]), text[start:end], _refs_in(refs, start, end)


def _refs_in(refs: list[tuple[int, int]], start: int, end: int) -> tuple[int, ...]:
    """文の範囲に付いた脚注番号。文末直後(end 位置)の番号もその文のものとする。"""
    found: list[int] = []
    for pos, number in refs:
        if start <= pos <= end and number not in found:
            found.append(number)
    return tuple(found)
