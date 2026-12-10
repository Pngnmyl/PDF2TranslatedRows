import json
import os
import shutil

import openpyxl

from pdf2rows import cli
from pdf2rows.export import BODY_SHEET, write_xlsx
from pdf2rows.model import Row
from pdf2rows.translate import parse_range


def test_parse_range():
    assert parse_range("5-9") == (5, 9)
    assert parse_range("7") == (7, 7)
    assert parse_range(None) is None


def test_translate_command_copies_input_and_fills_the_copy(tmp_path, monkeypatch):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)

    class Fake:
        def __init__(self, model, host, **kwargs):
            self.model = model

        def chat(self, messages, schema):
            return '{"translation": "こんにちは。", "notes": "注"}'

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    out = tmp_path / "out.xlsx"

    assert cli.main(["translate", str(src), "--model", "m", "-o", str(out)]) == 0

    # 入力ファイルは変更せず、出力ファイルに書く
    assert openpyxl.load_workbook(src)[BODY_SHEET]["E2"].value is None
    assert openpyxl.load_workbook(out)[BODY_SHEET]["E2"].value == "こんにちは。"


def test_rerun_resumes_from_existing_output(tmp_path, monkeypatch):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "A."), Row(2, "1", "本文", "B.")], [], src)
    out = tmp_path / "out.xlsx"
    shutil.copy(src, out)
    ws_wb = openpyxl.load_workbook(out)
    ws_wb[BODY_SHEET]["E2"] = "手で直した訳"
    ws_wb.save(out)

    sent = []

    class Fake:
        def __init__(self, model, host, **kwargs):
            pass

        def chat(self, messages, schema):
            sent.append(messages[-1]["content"])
            return '{"translation": "新しい訳。", "notes": "注"}'

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    cli.main(["translate", str(src), "--model", "m", "-o", str(out)])

    final = openpyxl.load_workbook(out)[BODY_SHEET]
    assert final["E2"].value == "手で直した訳"  # 手で直した行は上書きしない
    assert final["E3"].value == "新しい訳。"
    assert len(sent) == 1


def test_no_think_and_timeout_options_reach_the_client(tmp_path, monkeypatch):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    seen = {}

    class Fake:
        def __init__(self, model, host, **kwargs):
            seen.update(kwargs)

        def chat(self, messages, schema):
            return '{"translation": "こんにちは。", "notes": "注"}'

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    cli.main(["translate", str(src), "--model", "m", "--no-think", "--timeout", "900", "-o", str(tmp_path / "o.xlsx")])
    assert seen == {"think": False, "timeout": 900, "num_ctx": 4096}


def test_think_and_timeout_defaults(tmp_path, monkeypatch):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    seen = {}

    class Fake:
        def __init__(self, model, host, **kwargs):
            seen.update(kwargs)

        def chat(self, messages, schema):
            return '{"translation": "こんにちは。", "notes": "注"}'

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    cli.main(["translate", str(src), "--model", "m", "-o", str(tmp_path / "o.xlsx")])
    assert seen == {"think": None, "timeout": 600, "num_ctx": 4096}


def test_num_ctx_option_reaches_the_client(tmp_path, monkeypatch):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    seen = {}

    class Fake:
        def __init__(self, model, host, **options):
            seen.update(options)

        def chat(self, messages, schema):
            return json.dumps({"translation": "こんにちは。", "notes": "メモ"}, ensure_ascii=False)

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    cli.main(["translate", str(src), "--model", "m", "--num-ctx", "8192", "-o", str(tmp_path / "o.xlsx")])
    assert seen["num_ctx"] == 8192


# --- --rows を付けたときの既定のシートは本文だけ(脚注の同じ番号まで訳さない) ---
def _table_with_footnotes(tmp_path):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(n, "1", "本文", f"Body {n}.") for n in (1, 2, 3)],
               [Row(n, "9", f"脚注{n}", f"Note {n}.") for n in (1, 2, 3)], src)
    return src


def _fake_client(monkeypatch):
    class Fake:
        def __init__(self, model, host, **kwargs):
            pass

        def chat(self, messages, schema):
            return '{"translation": "訳です。", "notes": "注"}'

    monkeypatch.setattr(cli, "OllamaClient", Fake)


def test_rows_without_sheet_translates_only_the_body(tmp_path, monkeypatch):
    from pdf2rows.export import FOOTNOTE_SHEET

    src = _table_with_footnotes(tmp_path)
    _fake_client(monkeypatch)
    out = tmp_path / "o.xlsx"
    cli.main(["translate", str(src), "--model", "m", "--rows", "2", "-o", str(out)])
    wb = openpyxl.load_workbook(out)
    assert wb[BODY_SHEET]["E3"].value == "訳です。"
    assert wb[FOOTNOTE_SHEET]["E3"].value is None  # 脚注の2番は訳さない


def test_rows_with_sheet_all_still_reaches_the_footnotes_when_asked(tmp_path, monkeypatch):
    from pdf2rows.export import FOOTNOTE_SHEET

    src = _table_with_footnotes(tmp_path)
    _fake_client(monkeypatch)
    out = tmp_path / "o.xlsx"
    cli.main(["translate", str(src), "--model", "m", "--rows", "2", "--sheet", "all", "-o", str(out)])
    assert openpyxl.load_workbook(out)[FOOTNOTE_SHEET]["E3"].value == "訳です。"


def test_without_rows_the_default_is_still_body_and_footnotes(tmp_path, monkeypatch):
    from pdf2rows.export import FOOTNOTE_SHEET

    src = _table_with_footnotes(tmp_path)
    _fake_client(monkeypatch)
    out = tmp_path / "o.xlsx"
    cli.main(["translate", str(src), "--model", "m", "-o", str(out)])
    assert openpyxl.load_workbook(out)[FOOTNOTE_SHEET]["E4"].value == "訳です。"


# --- 作り直した表より古い翻訳済みの表から再開しようとしている ---
def test_resuming_into_an_output_older_than_the_input_table_warns(tmp_path, monkeypatch, capsys):
    import os

    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    out = tmp_path / "o.xlsx"
    shutil.copy(src, out)
    os.utime(out, (1_000_000, 1_000_000))  # 翻訳済みの表のほうが古い(表を作り直した後)
    _fake_client(monkeypatch)
    cli.main(["translate", str(src), "--model", "m", "-o", str(out)])
    assert "作り直" in capsys.readouterr().err


def test_a_fresh_output_gives_no_such_warning(tmp_path, monkeypatch, capsys):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    _fake_client(monkeypatch)
    cli.main(["translate", str(src), "--model", "m", "-o", str(tmp_path / "new.xlsx")])
    assert "作り直" not in capsys.readouterr().err


# --- 保存できない(Excelで開いたまま)ときも、結果を失わない ---
def test_a_locked_workbook_keeps_the_results_in_a_side_file_and_explains(tmp_path, monkeypatch, capsys):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    out = tmp_path / "o.xlsx"
    shutil.copy(src, out)
    _fake_client(monkeypatch)
    real_replace = os.replace

    def locked(source, target):
        if str(target) == str(out):
            raise PermissionError("Excelが開いています")
        return real_replace(source, target)

    monkeypatch.setattr(os, "replace", locked)
    assert cli.main(["translate", str(src), "--model", "m", "-o", str(out)]) == 1
    err = capsys.readouterr().err
    side = tmp_path / "o_保存待ち.xlsx"
    assert side.name in err and "閉じ" in err
    assert openpyxl.load_workbook(side)[BODY_SHEET]["E2"].value == "訳です。"


# --- compare の --rows も、translate と同じ書き方・同じ案内 ---
def test_compare_rows_accepts_separate_numbers_and_ranges(tmp_path, monkeypatch):
    from tests.test_compare import ModelClient

    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(n, "1", "本文", f"Body {n}.") for n in (1, 2, 3)], [], src)
    monkeypatch.setattr(cli, "OllamaClient", lambda model, host, **kw: ModelClient(model))
    out = tmp_path / "cmp.xlsx"
    assert cli.main(["compare", str(src), "--models", "a", "--rows", "1,3", "-o", str(out)]) == 0
    assert openpyxl.load_workbook(out)["比較"].max_row == 3  # 見出し + 1番 + 3番


def test_compare_rows_with_a_bad_spec_explains_instead_of_crashing(tmp_path, capsys):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    assert cli.main(["compare", str(src), "--models", "a", "--rows", "abc"]) == 1
    assert "--rows" in capsys.readouterr().err


# --- 保存の途中で止まっても、それまでの表は壊れない(一時ファイルに書いてから置き換える) ---
def test_a_failure_in_the_middle_of_saving_leaves_the_previous_file_intact(tmp_path, monkeypatch):
    from openpyxl.workbook.workbook import Workbook

    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    out = tmp_path / "o.xlsx"
    shutil.copy(src, out)
    before = out.read_bytes()
    _fake_client(monkeypatch)

    def half_written(self, filename):
        with open(filename, "wb") as f:
            f.write(b"PK-broken")  # 書きかけで落ちた
        raise KeyboardInterrupt

    monkeypatch.setattr(Workbook, "save", half_written)
    try:
        cli.main(["translate", str(src), "--model", "m", "-o", str(out)])
    except KeyboardInterrupt:
        pass
    assert out.read_bytes() == before  # 元の表は無傷
    assert not [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]  # 一時ファイルは残さない


# --- 出力先に入力と同じファイルを指定して、元の表を壊してしまわない ---
def _three_row_table(tmp_path):
    src = tmp_path / "t.xlsx"
    write_xlsx([Row(n, "1", "本文", f"S{n}.") for n in (1, 2, 3)], [], src)
    return src


def test_pick_refuses_to_write_over_its_own_input(tmp_path, capsys):
    src = _three_row_table(tmp_path)
    before = src.read_bytes()
    assert cli.main(["pick", str(src), "--rows", "1", "-o", str(src)]) == 1
    assert src.read_bytes() == before
    assert "同じ" in capsys.readouterr().err


def test_pick_refuses_the_same_file_even_when_spelled_differently(tmp_path, capsys, monkeypatch):
    src = _three_row_table(tmp_path)
    monkeypatch.chdir(tmp_path)
    before = src.read_bytes()
    assert cli.main(["pick", "t.xlsx", "--rows", "1", "-o", "./sub/../t.xlsx"]) == 1
    assert src.read_bytes() == before


def test_extract_to_cannot_be_the_table_being_translated(tmp_path, monkeypatch, capsys):
    src = _three_row_table(tmp_path)
    out = tmp_path / "o.xlsx"
    _fake_client(monkeypatch)
    assert cli.main(["translate", str(src), "--model", "m", "--rows", "1", "-o", str(out), "--extract-to", str(out)]) == 1
    assert cli.main(["translate", str(src), "--model", "m", "--rows", "1", "-o", str(out), "--extract-to", str(src)]) == 1
    assert not out.exists()  # 翻訳を始める前に断る(時間をかけた後で気づかない)


def test_compare_output_cannot_be_the_input_table(tmp_path, capsys):
    src = _three_row_table(tmp_path)
    before = src.read_bytes()
    assert cli.main(["compare", str(src), "--models", "a", "--rows", "1", "-o", str(src)]) == 1
    assert src.read_bytes() == before


def test_extract_output_cannot_be_the_pdf(tmp_path, capsys):
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4 not really")
    assert cli.main([str(pdf), "-o", str(pdf)]) == 1
    assert pdf.read_bytes() == b"%PDF-1.4 not really"


# --- Windowsで出力をファイルに流すと、cp932に無い文字(©など)で落ちる ---
def test_printing_a_character_the_console_encoding_lacks_does_not_crash():
    import io

    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp932")
    cli.make_streams_tolerant(stream)
    print("Copyright©", file=stream)
    stream.flush()  # 例外にならず、読めない文字だけが ? になる


def test_translate_prints_total_time(tmp_path, monkeypatch, capsys):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)

    class Fake:
        def __init__(self, model, host, **kwargs):
            pass

        def chat(self, messages, schema):
            return '{"translation": "こんにちは。", "notes": "注"}'

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    ticks = iter([100.0, 3823.0])  # 開始と終了(1時間2分3秒後)
    monkeypatch.setattr(cli, "_clock", lambda: next(ticks))
    cli.main(["translate", str(src), "--model", "m", "-o", str(tmp_path / "o.xlsx")])
    assert "合計時間: 1時間02分03秒" in capsys.readouterr().out


def test_translate_prints_total_time_even_when_interrupted(tmp_path, monkeypatch, capsys):
    src = tmp_path / "rows.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)

    class Fake:
        def __init__(self, model, host, **kwargs):
            pass

        def chat(self, messages, schema):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "OllamaClient", Fake)
    values = iter([0.0, 65.0])
    monkeypatch.setattr(cli, "_clock", lambda: next(values))
    assert cli.main(["translate", str(src), "--model", "m", "-o", str(tmp_path / "o.xlsx")]) == 130
    assert "合計時間: 1分05秒" in capsys.readouterr().out
