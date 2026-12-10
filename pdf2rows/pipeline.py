"""PDF → (本文の行, 脚注の行) の一連の処理。"""
from pathlib import Path

from pdf2rows.blocks import build_blocks
from pdf2rows.extract import extract_lines
from pdf2rows.model import Row
from pdf2rows.profile import DEFAULT_PROFILE, Profile
from pdf2rows.rows import blocks_to_rows


def pdf_to_rows(pdf_path: str | Path, profile: Profile = DEFAULT_PROFILE) -> tuple[list[Row], list[Row]]:
    return blocks_to_rows(build_blocks(extract_lines(pdf_path), profile))
