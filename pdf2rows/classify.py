"""1行ごとに「何の行か」を判定する。

判定はフォント名・文字サイズ・左端位置だけで行う。
その基準値は本によって違うので、コードには書かず Profile(profile.py)から受け取る。
profile を省略すると、汎用の既定値を使う。
"""
import re

from pdf2rows.model import Line, LineKind
from pdf2rows.profile import DEFAULT_PROFILE, Profile


def is_mono(font: str, keywords: tuple[str, ...]) -> bool:
    return any(k in font for k in keywords)


def classify_line(line: Line, profile: Profile = DEFAULT_PROFILE) -> LineKind:
    fonts = {g.font for g in line.glyphs}
    raw = line.raw_text

    # ヘッダー・フッター(印刷日時、URL とページ番号)は小さい通常体の文字
    if all(profile.furniture_font in f and "Bold" not in f for f in fonts) and line.main_size < profile.furniture_max_size:
        return LineKind.PAGE_FURNITURE
    if any(re.search(p, raw) for p in profile.boilerplate):
        return LineKind.BOILERPLATE
    if all(profile.heading_font in f for f in fonts):
        return LineKind.HEADING
    # 脚注欄の番号は小さな数字だけの行として抽出される
    if raw.isdigit() and line.main_size < profile.marker_max_size:
        return LineKind.FOOTNOTE_MARKER
    # 本文中の DEFUN などの等幅語は左端が本文と同じなので、字下げで区別する
    if all(is_mono(f, profile.mono_font_keywords) for f in fonts) and line.x0 >= profile.code_min_x0:
        return LineKind.CODE
    return LineKind.TEXT
