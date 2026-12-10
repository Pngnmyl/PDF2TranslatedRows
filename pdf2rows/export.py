"""行をExcelファイルに書き出す。列構成は、スラッシュリーディングなどのアプリが読む形(番号・PDFページ・区分が先頭)に合わせる。"""
import os
import re
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font

from pdf2rows.model import Row
from pdf2rows.profile import Profile

BODY_SHEET = "全文・和訳・解説"
FOOTNOTE_SHEET = "脚注"
SHEETS = {"body": BODY_SHEET, "footnotes": FOOTNOTE_SHEET}  # コマンドの --sheet の値 → シート名
SETTINGS_SHEET = "設定"  # どの本の設定(プロフィール)で作った表かを記録する
HEADERS = ["番号", "PDFページ", "区分", "英文・コード", "和訳・動作説明", "ポイント解説", "脚注参照"]
COLUMN_WIDTHS = [6, 9, 12, 70, 50, 50, 10]
# 列番号(HEADERS の並びと対応)。列の位置はここだけで決め、他のモジュールはこれを使う
COL_NUMBER, COL_PAGE, COL_CATEGORY, COL_TEXT, COL_TRANSLATION, COL_NOTES, COL_REFS = 1, 2, 3, 4, 5, 6, 7
CODE_FONT = Font(name="BIZ UDゴシック")


# XMLに書けない制御文字(タブ・改行は除く)。PDFの文字やLLMの返答に混じると、openpyxl が書き込みで落ちる
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def xlsx_safe(value):
    """文字列なら、xlsxに書けない制御文字を取り除く。他の型はそのまま返す。"""
    return _CONTROL_CHARS.sub("", value) if isinstance(value, str) else value


def row_number(value) -> int | None:
    """「番号」列のセルの値を整数にする。手で書き込んだメモなど、番号でないセルは None(その行は飛ばす)。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


def save_atomically(wb, path: str | Path) -> None:
    """一時ファイルに書いてから置き換える。保存の途中で止まっても(Ctrl+C・停電)、前の表は壊れない。"""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        wb.save(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # 失敗したときに、一時ファイルを残さない


def append_row(ws, values: list) -> None:
    ws.append([xlsx_safe(v) for v in values])


def as_text(cell):
    """セルの値を、数式ではなく文字列として確定させる(cell を返す)。

    openpyxl は「=」で始まる文字列を数式として保存する。コードの `=> 10` や、「=」で始まる訳文が、
    Excelでは修復の確認、Googleスプレッドシートでは数式の評価になってしまうのを防ぐ。
    """
    if isinstance(cell.value, str) and cell.value.startswith("="):
        cell.data_type = "s"
    return cell


def write_xlsx(body: list[Row], footnotes: list[Row], path: str | Path, profile: Profile | None = None) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in [(BODY_SHEET, body), (FOOTNOTE_SHEET, footnotes)]:
        _write_sheet(wb.create_sheet(title), rows)
    if profile is not None:
        # 後段(translate・compare)が、表から同じ本の設定を自動で選べるようにする
        ws = wb.create_sheet(SETTINGS_SHEET)
        ws.append(["プロフィール", profile.name])
        ws.append(["本のタイトル", profile.title])
        ws.column_dimensions["A"].width = 14
        ws.column_dimensions["B"].width = 50
    save_atomically(wb, path)


def read_profile_name(path: str | Path) -> str | None:
    """表に記録されたプロフィール名。記録がない(以前に作った)表なら None。"""
    wb = load_workbook(path, read_only=True)
    try:
        if SETTINGS_SHEET not in wb.sheetnames:
            return None
        for row in wb[SETTINGS_SHEET].iter_rows(values_only=True):
            if row and row[0] == "プロフィール" and len(row) > 1 and row[1]:
                return str(row[1])
        return None
    finally:
        wb.close()  # 読み取り専用で開いたままだと、Windowsではファイルが掴まれたままになる


def _write_sheet(ws, rows: list[Row]) -> None:
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for i, width in enumerate(COLUMN_WIDTHS):
        ws.column_dimensions[chr(ord("A") + i)].width = width
    ws.freeze_panes = "A2"

    for row in rows:
        refs = ", ".join(str(n) for n in row.footnote_refs) or None
        # 和訳・解説は後段で埋めるので空欄のまま
        append_row(ws, [row.number, row.page, row.category, row.text, None, None, refs])
        text_cell = as_text(ws.cell(ws.max_row, COL_TEXT))
        text_cell.alignment = Alignment(wrap_text=True, vertical="top")
        if "コード" in row.category:
            text_cell.font = CODE_FONT  # 桁揃えが崩れないよう等幅に
