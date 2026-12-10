"""GUIの「本の設定」タブの中身: 入力欄の値と、設定(Profile)との相互変換と保存(窓に依存しない部分)。

窓(gui.py)は FIELDS を見て入力欄を並べ、値を dict で受け渡すだけにしてある。
値の形: 文字・数値の欄は str、チェックの欄は bool、
「語」の欄はカンマ区切りの str、「行」の欄は1行1項目の str。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from pdf2rows.gui_commands import FormError
from pdf2rows.profile import DEFAULT_PROFILE, Profile, ProfileError, save_profile

TEXT, NUMBER, FLAG, WORDS, LINES = "text", "number", "flag", "words", "lines"
BASIC, READING, TRANSLATION = "basic", "reading", "translation"


@dataclass(frozen=True)
class Field:
    key: str  # Profile の項目名
    label: str
    kind: str
    group: str


FIELDS = (
    Field("name", "名前(半角英数字。ファイル名になる)", TEXT, BASIC),
    Field("title", "本のタイトル", TEXT, BASIC),
    Field("heading_font", "見出しのフォント(名前の一部)", TEXT, READING),
    Field("mono_font_keywords", "コードの等幅フォントに含まれる語(カンマ区切り)", WORDS, READING),
    Field("code_min_x0", "コードの左端位置の下限", NUMBER, READING),
    Field("furniture_font", "ヘッダー・フッターのフォント(名前の一部)", TEXT, READING),
    Field("furniture_max_size", "ヘッダー・フッターの文字サイズの上限", NUMBER, READING),
    Field("marker_max_size", "脚注番号の行の文字サイズの上限", NUMBER, READING),
    Field("paragraph_gap_ratio", "段落を分ける行間(文字サイズの何倍)", NUMBER, READING),
    Field("footnotes_per_page", "脚注が各ページの下にある", FLAG, READING),
    Field("boilerplate", "表に入れない定型文(正規表現、1行に1つ)", LINES, READING),
    Field("subject", "題材(「〜の英文を訳す」の〜)", TEXT, TRANSLATION),
    Field("glossary_path", "用語集ファイル(空欄=なし)", TEXT, TRANSLATION),
    Field("code_result_marker", "コードで評価結果を表す記号(例: ==>)", TEXT, TRANSLATION),
    Field("extra_rules", "追加の指示(1行に1つ)", LINES, TRANSLATION),
)
_BY_KEY = {f.key: f for f in FIELDS}


def blank_fields() -> dict:
    """新しい本の入力欄。名前とタイトルは空、ほかは汎用の既定値。"""
    fields = profile_to_fields(DEFAULT_PROFILE, Path("."))
    fields.update(name="", title="")
    return fields


def profile_to_fields(profile: Profile, profiles_dir: Path) -> dict:
    fields = {}
    for f in FIELDS:
        value = getattr(profile, f.key)
        if f.key == "glossary_path":
            fields[f.key] = _glossary_text(value, profiles_dir)
        elif f.kind == FLAG:
            fields[f.key] = bool(value)
        elif f.kind == WORDS:
            fields[f.key] = ", ".join(value)
        elif f.kind == LINES:
            fields[f.key] = "\n".join(value)
        elif f.kind == NUMBER:
            fields[f.key] = f"{value:g}"  # 45.0 → 45
        else:
            fields[f.key] = value
    return fields


def fields_to_profile(fields: dict, profiles_dir: Path) -> Profile:
    """入力欄の値を設定にする。正しくない値は、どの欄かが分かる FormError にする。"""
    name = str(fields["name"]).strip()
    if not name or re.search(r'[/\\:*?"<>|\s]', name):
        raise FormError("名前を入れてください。空白や / \\ : * ? \" < > | は使えません(例: sicp)。")
    values = {"name": name, "title": str(fields["title"]).strip() or name}
    for f in FIELDS:
        if f.group == BASIC:
            continue
        raw = fields[f.key]
        if f.kind == FLAG:
            values[f.key] = bool(raw)
        elif f.kind == NUMBER:
            values[f.key] = _number(f.label, raw)
        elif f.kind == WORDS:
            values[f.key] = tuple(w.strip() for w in str(raw).split(",") if w.strip())
        elif f.kind == LINES:
            values[f.key] = tuple(line.strip() for line in str(raw).splitlines() if line.strip())
        else:
            values[f.key] = str(raw).strip()
    for pattern in values["boilerplate"]:
        try:
            re.compile(pattern)
        except re.error as e:
            raise FormError(f"定型文の正規表現が正しくありません: {pattern} ({e})") from None
    values["glossary_path"] = _glossary_path(values["glossary_path"], profiles_dir)
    return Profile(**values)


def save_fields(fields: dict, profiles_dir: Path, overwrite: bool = False) -> Path:
    """入力欄の値を profiles_dir/名前.toml に保存する。同名のファイルがあれば、overwrite でなければ FileExistsError。"""
    profile = fields_to_profile(fields, profiles_dir)
    path = Path(profiles_dir) / f"{profile.name}.toml"
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    if profile.glossary_path is not None:
        # 同じフォルダの用語集はファイル名だけで書く(フォルダごと移しても読めるように)
        profile = replace(profile, glossary_path=Path(_glossary_text(profile.glossary_path, profiles_dir)))
    try:
        return save_profile(profile, profiles_dir)
    except ProfileError as e:
        raise FormError(str(e)) from None


def _number(label: str, raw) -> float:
    try:
        value = float(str(raw).strip())
    except ValueError:
        raise FormError(f"「{label}」は数字で入れてください: {raw}") from None
    if value < 0:
        raise FormError(f"「{label}」は0以上にしてください: {raw}")
    return value


def _glossary_path(text: str, profiles_dir: Path) -> Path | None:
    if not text:
        return None
    path = Path(text)
    if not path.is_absolute():
        path = Path(profiles_dir) / path  # 設定ファイルからの相対パス(読み込み時と同じ決まり)
    if not path.is_file():
        raise FormError(f"用語集ファイルが見つかりません: {path}")
    return path


def _glossary_text(path: Path | None, profiles_dir: Path) -> str:
    """設定ファイルに書く用語集のパス。

    profiles/ の中 → ファイル名だけ。profiles/ と並ぶ glossaries/ の中 → ../glossaries/名前。
    (どちらも、フォルダごと移しても読めるように相対で書く。)それ以外 → そのままのパス。
    """
    if path is None:
        return ""
    target, profiles = Path(path).resolve(), Path(profiles_dir).resolve()
    for base in (profiles, profiles.parent / "glossaries"):
        try:
            target.relative_to(base)
        except ValueError:
            continue
        return Path(os.path.relpath(target, profiles)).as_posix()
    return str(path)
