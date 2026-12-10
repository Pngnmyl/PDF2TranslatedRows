"""手直しした行だけを、別のスプレッドシートに取り出す。

アプリは再読み込みのとき、インデックス列(番号・PDFページ・区分)で照合して、該当する行だけを書き換える。
そのため、取り出す行は元の表と同じ列構成・同じ値のまま写す(手で直した和訳・解説もそのまま)。
"""
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from pdf2rows.export import (CODE_FONT, COL_CATEGORY, COL_NOTES, COL_NUMBER, COL_TEXT, COL_TRANSLATION,
                             SHEETS, as_text, row_number, save_atomically)

# 長文が入る列(英文・和訳・解説)は折り返す
_WRAPPED_COLUMNS = (COL_TEXT, COL_TRANSLATION, COL_NOTES)


@dataclass
class PickResult:
    counts: dict[str, int] = field(default_factory=dict)  # シートごとに取り出した行数
    # 表に無かった番号。複数のシートを対象にしたときは、どのシートにも無かった番号だけ(キーはシート名を「・」でつなぐ)
    missing: list[tuple[str, int]] = field(default_factory=list)


def pick_rows(src: str | Path, dst: str | Path, rows: frozenset[int], sheets: tuple[str, ...] = ("body",)) -> PickResult:
    """src の表から、番号が rows に含まれる行だけを dst に書き出す。1行も無ければファイルは作らない。"""
    source = openpyxl.load_workbook(src)
    out = Workbook()
    out.remove(out.active)
    result = PickResult()
    searched: list[str] = []
    found: set[int] = set()

    for key in sheets:
        name = SHEETS[key]
        if name not in source.sheetnames:
            continue
        searched.append(key)
        ws_src = source[name]
        picked = []
        for r in range(2, ws_src.max_row + 1):
            number = row_number(ws_src.cell(r, COL_NUMBER).value)
            if number is not None and number in rows:
                picked.append(r)
                found.add(number)
        if not picked:
            continue

        ws = out.create_sheet(name)
        columns = ws_src.max_column
        ws.append([ws_src.cell(1, c).value for c in range(1, columns + 1)])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for c in range(1, columns + 1):
            letter = openpyxl.utils.get_column_letter(c)
            width = ws_src.column_dimensions[letter].width
            if width:
                ws.column_dimensions[letter].width = width
        ws.freeze_panes = "A2"
        for r in picked:
            ws.append([ws_src.cell(r, c).value for c in range(1, columns + 1)])
            for c in range(1, columns + 1):
                as_text(ws.cell(ws.max_row, c))  # 「=」で始まる文字を数式にしない
            for c in _WRAPPED_COLUMNS:
                ws.cell(ws.max_row, c).alignment = Alignment(wrap_text=True, vertical="top")
            if "コード" in str(ws_src.cell(r, COL_CATEGORY).value or ""):
                ws.cell(ws.max_row, COL_TEXT).font = CODE_FONT  # 桁揃えが崩れないよう等幅に
        result.counts[key] = len(picked)

    result.missing = [("・".join(searched), n) for n in sorted(rows - found)]
    if result.counts:
        save_atomically(out, dst)
    return result
