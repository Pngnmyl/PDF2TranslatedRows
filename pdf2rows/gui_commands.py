"""GUIの入力欄から、pdf2rows のコマンドの引数を組み立てる(窓に依存しない部分)。

窓(gui.py)は入力を集めて渡すだけにして、検証と組み立てはここでテストできるようにしてある。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pdf2rows.translate import parse_row_spec

SHEET_AUTO = "自動"  # --sheet を付けない(CLIが、--rows の有無で決める)
SHEET_CHOICES = (SHEET_AUTO, "body", "footnotes", "all")


class FormError(ValueError):
    """入力欄の値が正しくない。メッセージはそのまま利用者に見せる。"""


@dataclass
class ExtractForm:
    pdf: str = ""
    profile: str = ""
    output: str = ""


@dataclass
class TranslateForm:
    xlsx: str = ""
    model: str = ""
    rows: str = ""
    sheet: str = SHEET_AUTO
    no_think: bool = True
    overwrite: bool = False
    timeout: str = ""
    num_ctx: str = ""


def _existing_file(label: str, text: str) -> str:
    text = text.strip()
    if not text:
        raise FormError(f"{label}を選んでください。")
    if not Path(text).is_file():
        raise FormError(f"{label}が見つかりません: {text}")
    return text


def _positive_number(label: str, text: str, kind: type) -> str | None:
    """空欄なら None(既定値を使う)。正の数でなければ FormError。"""
    text = text.strip()
    if not text:
        return None
    try:
        value = kind(text)
    except ValueError:
        raise FormError(f"{label}は数字で入力してください: {text}") from None
    if value <= 0:
        raise FormError(f"{label}は1以上の数字にしてください: {text}")
    return text


def build_extract_args(form: ExtractForm) -> list[str]:
    args = [_existing_file("PDF", form.pdf)]
    if form.profile.strip():
        args += ["--profile", form.profile.strip()]
    if form.output.strip():
        args += ["-o", form.output.strip()]
    return args


def build_inspect_args(pdf: str) -> list[str]:
    """PDFのフォント・文字サイズ・位置を一覧するコマンド(設定値を決める手がかり)。"""
    return ["profile", "inspect", _existing_file("PDF", pdf)]


def build_translate_args(form: TranslateForm) -> list[str]:
    args = ["translate", _existing_file("表(xlsx)", form.xlsx)]
    if not form.model.strip():
        raise FormError("モデル名を入力してください(例: gemma4:12b)。")
    args += ["--model", form.model.strip()]
    if form.rows.strip():
        try:
            parse_row_spec(form.rows)
        except ValueError as e:
            raise FormError(f"行の書き方が正しくありません。{e}\n例: 198 / 198-200 / 198,234,246-250") from None
        args += ["--rows", form.rows.strip()]
    if form.sheet != SHEET_AUTO:
        args += ["--sheet", form.sheet]
    if form.no_think:
        args.append("--no-think")
    if form.overwrite:
        args.append("--overwrite")
    timeout = _positive_number("待ち時間", form.timeout, float)
    if timeout:
        args += ["--timeout", timeout]
    num_ctx = _positive_number("num_ctx", form.num_ctx, int)
    if num_ctx:
        args += ["--num-ctx", num_ctx]
    return args


_PROGRESS = re.compile(r"^\[[^\s\]]+ (\d+)/(\d+)\]")


def parse_progress_line(line: str) -> tuple[int, int] | None:
    """翻訳の経過の行 `[body 12/308] 行5: 完了` から (12, 308) を取り出す。"""
    m = _PROGRESS.match(line)
    return (int(m.group(1)), int(m.group(2))) if m else None
