import openpyxl

from pdf2rows.export import BODY_SHEET, FOOTNOTE_SHEET, HEADERS, write_xlsx
from pdf2rows.model import Row


def test_writes_two_sheets_with_same_columns_as_existing_sheet(tmp_path):
    out = tmp_path / "rows.xlsx"
    body = [Row(1, "1", "見出し", "5. Functions"), Row(2, "1–2", "本文", "Any symbol works.", (2, 3))]
    footnotes = [Row(1, "14", "脚注1", "Despite the importance...")]

    write_xlsx(body, footnotes, out)

    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == [BODY_SHEET, FOOTNOTE_SHEET]
    ws = wb[BODY_SHEET]
    assert [c.value for c in ws[1]] == HEADERS
    # 和訳・解説の列は後段(LLM)で埋めるため空欄
    assert [c.value for c in ws[3]] == [2, "1–2", "本文", "Any symbol works.", None, None, "2, 3"]
    assert wb[FOOTNOTE_SHEET]["D2"].value == "Despite the importance..."


def test_profile_name_is_recorded_in_the_settings_sheet_so_later_steps_use_the_same_book_settings(tmp_path):
    from dataclasses import replace

    from pdf2rows.export import SETTINGS_SHEET, read_profile_name
    from pdf2rows.profile import DEFAULT_PROFILE

    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], out, profile=replace(DEFAULT_PROFILE, name="sicp", title="SICP"))

    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == [BODY_SHEET, FOOTNOTE_SHEET, SETTINGS_SHEET]
    assert read_profile_name(out) == "sicp"
    assert wb[SETTINGS_SHEET]["B2"].value == "SICP"  # 人が見て分かるようにタイトルも書く


def test_a_workbook_without_the_settings_sheet_has_no_recorded_profile(tmp_path):
    from pdf2rows.export import read_profile_name

    out = tmp_path / "old.xlsx"
    write_xlsx([], [], out)

    assert read_profile_name(out) is None


# --- 「=」で始まる文字(コードの `=> 10` など)を、数式にしない ---
def test_text_starting_with_equals_is_stored_as_text_not_as_a_formula(tmp_path):
    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "コード", "=> 10")], [], out)
    cell = openpyxl.load_workbook(out)[BODY_SHEET]["D2"]
    assert (cell.data_type, cell.value) == ("s", "=> 10")


def test_translation_and_notes_starting_with_equals_stay_text(tmp_path):
    from pdf2rows.translate import fill_workbook
    from tests.test_translate import FakeClient, reply

    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], out)
    fill_workbook(out, FakeClient(reply("=日本語です。", "=メモ")), {}, progress=lambda *a: None)
    ws = openpyxl.load_workbook(out)[BODY_SHEET]
    assert [(c.data_type, c.value) for c in (ws["E2"], ws["F2"])] == [("s", "=日本語です。"), ("s", "=メモ")]


def test_picked_rows_keep_equals_text_as_text(tmp_path):
    from pdf2rows.pick import pick_rows

    src, dst = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    write_xlsx([Row(1, "1", "コード", "=> 10")], [], src)
    pick_rows(src, dst, frozenset({1}))
    cell = openpyxl.load_workbook(dst)[BODY_SHEET]["D2"]
    assert (cell.data_type, cell.value) == ("s", "=> 10")


def test_the_column_numbers_are_defined_once_in_export_and_match_the_headers():
    from pdf2rows import export

    assert [HEADERS[c - 1] for c in (export.COL_NUMBER, export.COL_CATEGORY, export.COL_TEXT, export.COL_TRANSLATION,
                                     export.COL_NOTES, export.COL_REFS)] == [
        "番号", "区分", "英文・コード", "和訳・動作説明", "ポイント解説", "脚注参照"]


# --- PDFやLLMの出力に混じる制御文字(フォームフィードなど)で、xlsxの書き込みが落ちない ---
def test_control_characters_from_the_pdf_are_dropped_instead_of_crashing_the_export(tmp_path):
    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "a\x0cb\x00c")], [], out)
    assert openpyxl.load_workbook(out)[BODY_SHEET]["D2"].value == "abc"


def test_tabs_and_newlines_in_code_are_kept(tmp_path):
    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "コード", "(defun f ()\n\t1)")], [], out)
    assert openpyxl.load_workbook(out)[BODY_SHEET]["D2"].value == "(defun f ()\n\t1)"


def test_control_characters_in_a_reply_do_not_stop_the_translation(tmp_path):
    from pdf2rows.translate import fill_workbook
    from tests.test_translate import FakeClient, reply

    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], out)
    fill_workbook(out, FakeClient(reply("日本\x07語です。", "メ\x0cモ")), {}, progress=lambda *a: None)
    ws = openpyxl.load_workbook(out)[BODY_SHEET]
    assert (ws["E2"].value, ws["F2"].value) == ("日本語です。", "メモ")


def test_a_stray_note_in_the_number_column_is_skipped_not_a_crash(tmp_path):
    from pdf2rows.pick import pick_rows
    from pdf2rows.translate import fill_workbook
    from tests.test_translate import FakeClient, reply

    out = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "A."), Row(2, "1", "本文", "B.")], [], out)
    wb = openpyxl.load_workbook(out)
    wb[BODY_SHEET]["A3"] = "あとで確認"  # 手で書き込んだメモ
    wb.save(out)
    summary = fill_workbook(out, FakeClient(reply()), {}, progress=lambda *a: None)
    assert summary.done == 1
    assert pick_rows(out, tmp_path / "p.xlsx", frozenset({1, 2})).counts == {"body": 1}
