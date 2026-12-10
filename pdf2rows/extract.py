"""PDFから Line の列を取り出す。PDFライブラリ(pdfplumber)に触れるのはこのファイルだけ。"""
import logging
from pathlib import Path

import pdfplumber

from pdf2rows.cleanup import clean_glyphs, upright_x1
from pdf2rows.model import Glyph, Line

# 一部のフォントで出る無害な警告(FontBBox)を抑える
logging.getLogger("pdfminer").setLevel(logging.ERROR)


def extract_lines(pdf_path: str | Path) -> list[Line]:
    lines: list[Line] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            for raw in page.extract_text_lines(return_chars=True):
                glyphs = clean_glyphs([_to_glyph(c) for c in raw["chars"] if c["text"].strip()])
                if glyphs:
                    lines.append(Line(page=page_no, top=raw["top"], glyphs=tuple(glyphs)))
    return lines


def _to_glyph(char: dict) -> Glyph:
    # サブセット化されたフォント名 "ABCDEF+Noto-Serif-JP" から接頭辞を外す
    font = char["fontname"].split("+", 1)[-1]
    x1 = upright_x1(char["x1"], char["size"], tuple(char["matrix"]))
    return Glyph(text=char["text"], x0=char["x0"], x1=x1, font=font, size=char["size"])
