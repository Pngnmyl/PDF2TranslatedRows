"""英文の段落を文に分割する。

規則:
- 文末記号(. ! ?)の後に閉じ括弧・引用符が続いてもよい
- その後に空白があり、次の文字が大文字・開き括弧・引用符・数字なら文の区切り
- 略語(a.k.a. など)と省略記号(...)は区切りにしない
- コロンやセミコロンでは区切らない
"""
import re

# 文末記号と、それに続く閉じ括弧・引用符
_END = re.compile(r"[.!?]+[\"')\]]*")

_ABBREVIATIONS = {"a.k.a.", "e.g.", "i.e.", "etc.", "vs.", "cf.", "mr.", "dr."}

# 次の文の先頭として認める記号
_SENTENCE_OPENERS = "(\"'"


def split_sentences(text: str) -> list[tuple[int, int]]:
    """文ごとの (開始位置, 終了位置) を返す。前後の空白は含めない。"""
    spans: list[tuple[int, int]] = []
    start = _skip_spaces(text, 0)

    for m in _END.finditer(text):
        end = m.end()
        if end < len(text) and not _is_boundary(text, m):
            continue
        if start < end:
            spans.append((start, end))
        start = _skip_spaces(text, end)

    if start < len(text):
        spans.append((start, len(text.rstrip())))
    return spans


def _is_boundary(text: str, m: re.Match) -> bool:
    end = m.end()
    if not text[end].isspace():
        return False
    if m.group().startswith(".."):  # 省略記号
        return False
    if _word_before(text, end).lower() in _ABBREVIATIONS:
        return False
    nxt = text[_skip_spaces(text, end):][:1]
    return nxt.isupper() or nxt.isdigit() or (nxt != "" and nxt in _SENTENCE_OPENERS)


def _word_before(text: str, end: int) -> str:
    """end 直前の空白区切りの語(文末記号を含む)。"""
    begin = text.rfind(" ", 0, end) + 1
    return text[begin:end]


def _skip_spaces(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i
