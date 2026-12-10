"""表(xlsx)の各行をLLMに訳させ、「和訳」「ポイント解説」列を埋める。

方針:
- 1行ずつ独立に問い合わせる(小さなモデルは、長い入力を一度に渡すと行を取りこぼす)
- 返答は検査し、使えなければ理由を添えて再試行する。それでも駄目な行は空欄にして「要確認」を残す
- 途中で止まっても結果が残り、同じコマンドで続きから再開できる
  (翻訳済みの行は飛ばすので、手で直した訳も上書きされない)
"""
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

import openpyxl
from openpyxl.styles import Alignment

from pdf2rows.export import (COL_CATEGORY, COL_NOTES, COL_NUMBER, COL_REFS, COL_TEXT, COL_TRANSLATION,
                             FOOTNOTE_SHEET, SHEETS, as_text, row_number, save_atomically, xlsx_safe)
from pdf2rows.profile import DEFAULT_PROFILE, Profile
from pdf2rows.prompts import REPLY_SCHEMA, Task, build_messages, kind_of

CONTEXT_ROWS = 2  # 文脈として渡す直前の行数
_JAPANESE = re.compile(r"[ぁ-んァ-ヶ一-龠]")
# 返答に混じるMarkdownのコード囲み(`funcall`)。表では記号が見えてしまうので外す。単独の ` は言語の記号(Lisp のバッククォートなど)なので残す
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class ChatClient(Protocol):
    def chat(self, messages: list[dict], schema: dict) -> str: ...


class ReplyError(ValueError):
    """LLMの返答が、形式または内容の面で使えない。"""


class TranslationFailed(RuntimeError):
    """再試行しても使える返答が得られなかった。"""


class WorkbookLocked(RuntimeError):
    """表を保存できなかった(Excelで開いたまま、など)。結果は別名のファイル saved_to に残してある。"""

    def __init__(self, path: Path, saved_to: Path):
        super().__init__(f"{path} に保存できません")
        self.path, self.saved_to = path, saved_to


@dataclass(frozen=True)
class Result:
    translation: str
    notes: str


@dataclass
class Summary:
    done: int = 0
    skipped: int = 0
    failed: list[tuple[str, int]] = field(default_factory=list)


def parse_reply(raw: str, kind: str = "text") -> Result:
    text = raw.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ReplyError(f"JSONとして読めません: {e.msg}") from e
    if not isinstance(data, dict):
        raise ReplyError("JSONのオブジェクトではありません")
    for key in REPLY_SCHEMA["required"]:
        if not isinstance(data.get(key), str):
            raise ReplyError(f"{key} が文字列で入っていません")
    translation = _INLINE_CODE.sub(r"\1", data["translation"]).strip()
    if not _JAPANESE.search(translation):
        # 英文をそのまま返す失敗を、再試行の対象にする
        raise ReplyError("translation に日本語が含まれていません")
    if kind == "code" and (not translation.endswith("。") or "\n" in translation):
        # コードを訳しただけの返答(識別子の置き換え・末尾の ; など)を検出する。
        # 求めているのは「動作を説明する1段落の文章」
        raise ReplyError("コードを訳すのではなく、動作を説明する文章(1段落、句点で終わる)にしてください")
    return Result(translation, _INLINE_CODE.sub(r"\1", data["notes"]).strip())


def translate_task(task: Task, client: ChatClient, glossary: dict[str, str], max_attempts: int = 3,
                   profile: Profile = DEFAULT_PROFILE) -> Result:
    messages = build_messages(task, glossary, profile)
    kind = kind_of(task.category)
    last_error = "返答なし"
    # 訳は使えるが解説が空の返答。やり直しても空なら、訳を捨てずにこれを採用する
    without_notes: Result | None = None

    for _ in range(max_attempts):
        raw = client.chat(messages, REPLY_SCHEMA)
        try:
            result = parse_reply(raw, kind)
        except ReplyError as e:
            last_error = str(e)
            retry = f"前の返答は使えません({last_error})。指定したJSON形式で、translationは日本語で、もう一度答えてください。"
        else:
            if result.notes:
                return result
            else:
                without_notes = result
                retry = "notes が空です。重要な語句を「語句＝意味」の形で書いて、もう一度答えてください。"
        # 何が悪かったかを伝え、同じ会話の続きとしてやり直させる
        messages = messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": retry}]

    if without_notes is not None:
        return without_notes
    raise TranslationFailed(last_error)


def parse_range(text: str | None) -> tuple[int, int] | None:
    """"5-9" → (5, 9)、"7" → (7, 7)。"""
    if text is None:
        return None
    start, _, end = text.partition("-")
    return int(start), int(end or start)


# 1回の指定で許す行の範囲の広さ。「1-10000000」のような打ち間違いで、メモリを使い尽くさないため
MAX_ROW_SPAN = 100_000


def parse_row_spec(text: str | None) -> frozenset[int] | None:
    """"198" / "5-9" / "198, 234, 246-250" → 番号の集合。離れた複数の行を指定できる。None は全行。

    書き方が正しくなければ ValueError。
    """
    if text is None:
        return None
    numbers: set[int] = set()
    for part in text.split(","):
        start, dash, end = part.strip().partition("-")
        if not start.strip().isdigit() or (dash and not end.strip().isdigit()):
            raise ValueError(f"行の指定が正しくありません: {part.strip()!r}")
        low, high = int(start), int(end) if dash else int(start)
        if low > high:
            raise ValueError(f"行の範囲が逆です: {part.strip()!r}")
        if high - low >= MAX_ROW_SPAN:
            raise ValueError(f"行の範囲が大きすぎます(最大 {MAX_ROW_SPAN} 行): {part.strip()!r}")
        numbers.update(range(low, high + 1))
    return frozenset(numbers)


def in_selection(number: int, rows: tuple[int, int] | frozenset[int] | None) -> bool:
    """番号が、範囲(開始, 終了)または番号の集合の中にあるか。None は全行を表す。"""
    if rows is None:
        return True
    if isinstance(rows, frozenset):
        return number in rows
    return rows[0] <= number <= rows[1]


def _save(wb, path: Path, warn: Callable[[str], None]) -> None:
    """ファイルが他のソフトに開かれていて保存できないときは、警告して続ける(次の保存で再び試す)。"""
    try:
        save_atomically(wb, path)
    except PermissionError:
        warn(f"注意: {path} を保存できません(Excelなどで開いていませんか)。閉じると、次の保存から書き込めます。処理は続けます。")


def _save_finally(wb, path: Path) -> None:
    """最後の保存。それでも駄目なら、別名で保存して WorkbookLocked で知らせる(結果を失わない)。"""
    try:
        save_atomically(wb, path)
    except PermissionError:
        side = path.with_name(f"{path.stem}_保存待ち{path.suffix}")
        save_atomically(wb, side)
        raise WorkbookLocked(path, side) from None


def _warn_to_stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def format_duration(seconds: float) -> str:
    """所要時間を読みやすく: 25.3秒 / 3分05秒 / 1時間02分03秒。"""
    seconds = max(0.0, seconds)
    if round(seconds, 1) < 60:
        return f"{seconds:.1f}秒"
    whole = int(round(seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}時間{minutes:02d}分{secs:02d}秒" if hours else f"{minutes}分{secs:02d}秒"


def default_progress(sheet: str, index: int, total: int, number: int, status: str,
                     seconds: float | None = None) -> None:
    """経過の1行。seconds は、その行の翻訳にかかった時間(飛ばした行は None)。"""
    took = f" ({format_duration(seconds)})" if seconds is not None else ""
    print(f"[{sheet} {index}/{total}] 行{number}: {status}{took}", flush=True)


def fill_workbook(
    path: str | Path,
    client: ChatClient,
    glossary: dict[str, str],
    rows: tuple[int, int] | frozenset[int] | None = None,
    sheets: tuple[str, ...] = ("body", "footnotes"),
    overwrite: bool = False,
    save_every: int = 10,
    max_attempts: int = 3,
    progress: Callable[..., None] = default_progress,
    profile: Profile = DEFAULT_PROFILE,
    clock: Callable[[], float] = time.monotonic,
) -> Summary:
    path = Path(path)
    wb = openpyxl.load_workbook(path)
    footnote_texts = _footnote_texts(wb[FOOTNOTE_SHEET]) if FOOTNOTE_SHEET in wb.sheetnames else {}
    summary = Summary()
    processed = 0

    try:
        for key in sheets:
            if SHEETS[key] not in wb.sheetnames:
                continue
            ws = wb[SHEETS[key]]
            targets = _target_rows(ws, rows)
            for index, r in enumerate(targets, start=1):
                number = row_number(ws.cell(r, COL_NUMBER).value)
                if ws.cell(r, COL_TRANSLATION).value and not overwrite:
                    summary.skipped += 1
                    progress(key, index, len(targets), number, "翻訳済みのため飛ばす", None)
                    continue

                task = _make_task(ws, r, footnote_texts)
                started = clock()
                try:
                    result = translate_task(task, client, glossary, max_attempts, profile)
                except TranslationFailed as e:
                    _write(ws, r, None, f"【要確認】自動翻訳に失敗しました: {e}")
                    summary.failed.append((key, number))
                    progress(key, index, len(targets), number, f"失敗({e})", clock() - started)
                else:
                    _write(ws, r, result.translation, result.notes)
                    summary.done += 1
                    progress(key, index, len(targets), number, "完了", clock() - started)

                processed += 1
                if processed % save_every == 0:
                    _save(wb, path, _warn_to_stderr)
    finally:
        _save_finally(wb, path)  # 途中で止まった(Ctrl+C・通信エラーなど)場合も、ここまでの結果を残す
    return summary


def _target_rows(ws, rows: tuple[int, int] | frozenset[int] | None) -> list[int]:
    """処理する行(シート上の行番号)。rows は「番号」列での範囲。"""
    targets = []
    for r in range(2, ws.max_row + 1):
        number = row_number(ws.cell(r, COL_NUMBER).value)
        if number is not None and in_selection(number, rows):  # 番号でないセル(手書きのメモなど)の行は飛ばす
            targets.append(r)
    return targets


def _make_task(ws, r: int, footnote_texts: dict[int, str]) -> Task:
    context = []
    for prev in range(max(2, r - CONTEXT_ROWS), r):
        if ws.cell(prev, COL_TEXT).value:
            context.append((ws.cell(prev, COL_TEXT).value, ws.cell(prev, COL_TRANSLATION).value))
    refs = _parse_refs(ws.cell(r, COL_REFS).value)
    return Task(
        number=row_number(ws.cell(r, COL_NUMBER).value),
        category=ws.cell(r, COL_CATEGORY).value,
        text=ws.cell(r, COL_TEXT).value,
        footnotes=tuple(footnote_texts[n] for n in refs if n in footnote_texts),
        context=tuple(context),
    )


def _parse_refs(value) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", str(value))] if value else []


def _footnote_texts(ws) -> dict[int, str]:
    """脚注番号 → その脚注の全文。区分「脚注N」「脚注N・コード」の行を順につなぐ。"""
    pieces: dict[int, list[tuple[str, bool]]] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        category, text = row[COL_CATEGORY - 1], row[COL_TEXT - 1]
        m = re.match(r"脚注(\d+)", category or "")
        if m and text:
            pieces.setdefault(int(m.group(1)), []).append((text, category.endswith("コード")))

    joined = {}
    for n, items in pieces.items():
        out = items[0][0]
        for (prev_text, prev_code), (text, is_code) in zip(items, items[1:]):
            out += ("\n" if prev_code or is_code else " ") + text
        joined[n] = out
    return joined


def _write(ws, r: int, translation: str | None, notes: str) -> None:
    ws.cell(r, COL_TRANSLATION).value = xlsx_safe(translation)
    ws.cell(r, COL_NOTES).value = xlsx_safe(notes) or None
    for col in (COL_TRANSLATION, COL_NOTES):
        as_text(ws.cell(r, col)).alignment = Alignment(wrap_text=True, vertical="top")
