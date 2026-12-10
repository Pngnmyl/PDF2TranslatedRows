"""同じ行を複数のモデルに訳させ、結果を横に並べて比べる。

使いどころ: モデルを選ぶとき。同じ範囲(例: 100〜120行)で候補を走らせ、
正解(手作業のシート)と並べて、速度と出来を見比べる。
"""
import difflib
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean, median
from typing import Callable

import openpyxl
from openpyxl.styles import Alignment, Font

from pdf2rows.export import (BODY_SHEET, COL_CATEGORY, COL_NOTES, COL_NUMBER, COL_TEXT, COL_TRANSLATION, append_row, as_text,
                             row_number, save_atomically)
from pdf2rows.llm import LlmError
from pdf2rows.profile import DEFAULT_PROFILE, Profile
from pdf2rows.translate import ChatClient, fill_workbook, in_selection

COMPARE_SHEET = "比較"
SUMMARY_SHEET = "集計"
SIMILARITY_HEADER = "正解との字面の類似度(参考)"

Results = dict[int, tuple[str | None, str | None]]  # 番号 → (和訳, 解説)


@dataclass
class ModelRun:
    model: str
    results: Results = field(default_factory=dict)
    done: int = 0
    failed: int = 0
    seconds: float = 0.0
    row_seconds: list[float] = field(default_factory=list)
    error: str | None = None  # モデルを使えなかった理由(未取得・通信失敗など)


def read_gold(path: str | Path) -> Results:
    """手作業で作った表の、番号 → (和訳, 解説)。"""
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        gold: Results = {}
        for row in wb[BODY_SHEET].iter_rows(min_row=2, values_only=True):
            number = row_number(_cell(row, COL_NUMBER))
            if number is not None:
                gold[number] = (_cell(row, COL_TRANSLATION), _cell(row, COL_NOTES))
        return gold
    finally:
        wb.close()  # 読み取り専用のまま開いておくと、Windowsではファイルが掴まれる


def _cell(row: tuple, column: int):
    """列番号(1始まり)の値。読み取り専用モードでは、末尾が空の行が短く返るので範囲外は None にする。"""
    return row[column - 1] if column <= len(row) else None


def run_models(
    src: str | Path,
    models: list[str],
    make_client: Callable[[str], ChatClient],
    glossary: dict[str, str],
    rows: tuple[int, int] | frozenset[int],
    clock: Callable[[], float] = time.perf_counter,
    progress: Callable[..., None] = print,
    on_model_done: Callable[[list[ModelRun]], None] | None = None,
    profile: Profile = DEFAULT_PROFILE,
) -> list[ModelRun]:
    """on_model_done: 1モデル終わるごとに、ここまでの結果を渡して呼ぶ(途中経過の保存に使う)。"""
    runs: list[ModelRun] = []
    for model in models:
        progress("モデル", model, "開始")
        runs.append(_run_one(src, model, make_client(model), glossary, rows, clock, progress, profile))
        if on_model_done:
            on_model_done(runs)
    return runs


def _run_one(src, model, client, glossary, rows, clock, progress, profile) -> ModelRun:
    run = ModelRun(model)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work.xlsx"
        shutil.copy(src, work)  # 入力は変更せず、コピーで走らせる
        last = start = clock()

        def on_row(sheet, index, total, number, status, _seconds=None):  # 時間は、比較側の時計で測る
            nonlocal last
            now = clock()
            run.row_seconds.append(now - last)
            last = now
            progress(model, f"{index}/{total}", f"行{number} {status}")

        try:
            # overwrite=True: 入力に翻訳済みの行があっても、全モデルを同じ条件でやり直す
            summary = fill_workbook(work, client, glossary, rows=rows, sheets=("body",), overwrite=True,
                                    progress=on_row, profile=profile)
        except LlmError as e:
            # 通信エラー・時間切れ。fill_workbook は途中で止まっても保存するので、そこまでの結果は残す
            run.error = str(e).splitlines()[0]
            run.results = _read_results(work, rows)
            run.done = sum(1 for translation, _ in run.results.values() if translation)
            run.seconds = last - start
            return run

        run.seconds = last - start  # 最後の行が終わった時刻まで
        run.done, run.failed = summary.done, len(summary.failed)
        run.results = _read_results(work, rows)
    return run


def _read_results(path: Path, rows: tuple[int, int] | frozenset[int]) -> Results:
    ws = openpyxl.load_workbook(path)[BODY_SHEET]
    results: Results = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        number = row_number(_cell(row, COL_NUMBER))
        if number is not None and in_selection(number, rows):
            pair = (_cell(row, COL_TRANSLATION), _cell(row, COL_NOTES))
            if pair != (None, None):  # まだ手を付けていない行は含めない
                results[number] = pair
    return results


def write_comparison(runs: list[ModelRun], src: str | Path, gold: Results | None, path: str | Path) -> None:
    usable = [r for r in runs if r.results or r.error is None]  # 途中までの結果も並べる
    source_rows = _source_rows(src, runs)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = COMPARE_SHEET
    header = ["番号", "区分", "英文・コード"]
    if gold:
        header += ["正解 和訳", "正解 解説"]
    for run in usable:
        header += [f"{run.model} 和訳", f"{run.model} 解説"]
    append_row(ws, header)

    for number, category, text in source_rows:
        row = [number, category, text]
        if gold:
            row += list(gold.get(number, (None, None)))
        for run in usable:
            row += list(run.results.get(number, (None, None)))
        append_row(ws, row)
    _style(ws, len(header))

    _write_summary(wb.create_sheet(SUMMARY_SHEET), runs, gold)
    save_atomically(wb, path)


def _source_rows(src, runs) -> list[tuple[int, str, str]]:
    numbers = sorted({n for r in runs for n in r.results})
    ws = openpyxl.load_workbook(src)[BODY_SHEET]
    by_number = {row_number(r[COL_NUMBER - 1]): r for r in ws.iter_rows(min_row=2, values_only=True)
                 if row_number(r[COL_NUMBER - 1]) is not None}
    return [(n, by_number[n][COL_CATEGORY - 1], by_number[n][COL_TEXT - 1]) for n in numbers if n in by_number]


def _write_summary(ws, runs: list[ModelRun], gold: Results | None) -> None:
    header = ["モデル", "完了行", "失敗行", "合計秒", "1行あたり秒(中央値)"]
    if gold:
        header.append(SIMILARITY_HEADER)
    header.append("エラー")
    append_row(ws, header)

    for run in runs:
        row = [run.model, run.done, run.failed, round(run.seconds, 1),
               round(median(run.row_seconds), 1) if run.row_seconds else None]
        if gold:
            row.append(_similarity(run.results, gold))
        row.append(run.error)
        append_row(ws, row)
    _style(ws, len(header))


def _similarity(results: Results, gold: Results) -> float | None:
    """正解の和訳との字面の一致度(0〜1)。言い換えは低く出るので、順位付けの参考にとどめる。"""
    scores = [
        difflib.SequenceMatcher(None, translation, gold[n][0]).ratio()
        for n, (translation, _) in results.items()
        if translation and n in gold and gold[n][0]
    ]
    return round(mean(scores), 3) if scores else None


def _style(ws, columns: int) -> None:
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for col in range(1, columns + 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 8 if col == 1 else 40
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            as_text(cell).alignment = Alignment(wrap_text=True, vertical="top")
