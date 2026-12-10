"""手直しした行だけを別のスプレッドシートに取り出す(アプリが番号・ページ・区分で照合して、その行だけ書き換える用)。"""
import json

import openpyxl
import pytest

from pdf2rows import cli
from pdf2rows.export import BODY_SHEET, FOOTNOTE_SHEET, HEADERS, write_xlsx
from pdf2rows.model import Row
from pdf2rows.pick import pick_rows
from pdf2rows.translate import fill_workbook, parse_row_spec


def make_table(path, translated=True):
    """本文5行(うち1行はコード)と脚注2行の表。和訳・解説は入れてある。"""
    body = [Row(n, "1" if n < 4 else "2–3", "コード" if n == 4 else "本文", f"Sentence {n}.") for n in range(1, 6)]
    footnotes = [Row(1, "9", "脚注1", "Note one."), Row(2, "9", "脚注2", "Note two.")]
    write_xlsx(body, footnotes, path)
    if translated:
        wb = openpyxl.load_workbook(path)
        for sheet in (BODY_SHEET, FOOTNOTE_SHEET):
            ws = wb[sheet]
            for r in range(2, ws.max_row + 1):
                ws.cell(r, 5).value = f"訳{ws.cell(r, 1).value}"
                ws.cell(r, 6).value = f"解説{ws.cell(r, 1).value}"
        wb.save(path)


class TestParseRowSpec:
    def test_single_range_and_list(self):
        assert parse_row_spec("198") == frozenset({198})
        assert parse_row_spec("5-7") == frozenset({5, 6, 7})
        assert parse_row_spec("198, 234,246-248") == frozenset({198, 234, 246, 247, 248})

    def test_none_means_every_row(self):
        assert parse_row_spec(None) is None

    @pytest.mark.parametrize("bad", ["abc", "5-", "7-3", "1,,2", ""])
    def test_bad_specs_are_rejected(self, bad):
        with pytest.raises(ValueError):
            parse_row_spec(bad)


class TestPickRows:
    def test_only_the_chosen_rows_are_written_with_the_same_header_and_index_columns(self, tmp_path):
        src, dst = tmp_path / "t.xlsx", tmp_path / "pick.xlsx"
        make_table(src)

        result = pick_rows(src, dst, frozenset({2, 4}))

        ws = openpyxl.load_workbook(dst)[BODY_SHEET]
        assert [c.value for c in ws[1]] == HEADERS
        assert [[c.value for c in row][:3] for row in ws.iter_rows(min_row=2)] == [[2, "1", "本文"], [4, "2–3", "コード"]]
        assert ws.max_row == 3
        assert result.counts == {"body": 2}
        assert result.missing == []

    def test_hand_edits_in_the_table_are_carried_over(self, tmp_path):
        src, dst = tmp_path / "t.xlsx", tmp_path / "pick.xlsx"
        make_table(src)
        wb = openpyxl.load_workbook(src)
        wb[BODY_SHEET]["E3"] = "手で直した訳"  # 番号2の行
        wb.save(src)

        pick_rows(src, dst, frozenset({2}))

        assert openpyxl.load_workbook(dst)[BODY_SHEET]["E2"].value == "手で直した訳"

    def test_unknown_numbers_are_reported_not_ignored(self, tmp_path):
        src, dst = tmp_path / "t.xlsx", tmp_path / "pick.xlsx"
        make_table(src)

        result = pick_rows(src, dst, frozenset({2, 99}))

        assert result.missing == [("body", 99)]
        assert result.counts == {"body": 1}

    def test_footnote_sheet_keeps_its_own_numbering_and_name(self, tmp_path):
        src, dst = tmp_path / "t.xlsx", tmp_path / "pick.xlsx"
        make_table(src)

        pick_rows(src, dst, frozenset({2}), sheets=("footnotes",))

        wb = openpyxl.load_workbook(dst)
        assert wb.sheetnames == [FOOTNOTE_SHEET]
        assert [c.value for c in wb[FOOTNOTE_SHEET][2]][:4] == [2, "9", "脚注2", "Note two."]

    def test_nothing_is_written_when_no_row_matches(self, tmp_path):
        src, dst = tmp_path / "t.xlsx", tmp_path / "pick.xlsx"
        make_table(src)

        result = pick_rows(src, dst, frozenset({99}))

        assert result.counts == {} and not dst.exists()


class Fake:
    def __init__(self, model, host, **kwargs):
        pass

    def chat(self, messages, schema):
        return json.dumps({"translation": "新しい訳です。", "notes": "新しい解説"}, ensure_ascii=False)


def test_fill_workbook_accepts_a_set_of_separate_rows(tmp_path):
    path = tmp_path / "t.xlsx"
    make_table(path, translated=False)

    summary = fill_workbook(path, Fake("m", "h"), {}, rows=frozenset({1, 4}), sheets=("body",), progress=lambda *a: None)

    ws = openpyxl.load_workbook(path)[BODY_SHEET]
    assert summary.done == 2
    assert [ws.cell(r, 5).value for r in range(2, 7)] == ["新しい訳です。", None, None, "新しい訳です。", None]


class TestCommands:
    def test_pick_command_writes_the_chosen_rows(self, tmp_path, capsys):
        src, dst = tmp_path / "t.xlsx", tmp_path / "pick.xlsx"
        make_table(src)

        assert cli.main(["pick", str(src), "--rows", "1,3-4", "-o", str(dst)]) == 0

        ws = openpyxl.load_workbook(dst)[BODY_SHEET]
        assert [ws.cell(r, 1).value for r in range(2, ws.max_row + 1)] == [1, 3, 4]
        assert "3 行" in capsys.readouterr().out

    def test_pick_command_default_output_is_next_to_the_table(self, tmp_path):
        src = tmp_path / "t.xlsx"
        make_table(src)

        assert cli.main(["pick", str(src), "--rows", "1"]) == 0

        assert (tmp_path / "t_pick.xlsx").exists()

    def test_pick_command_explains_bad_rows_missing_file_and_no_match(self, tmp_path, capsys):
        src = tmp_path / "t.xlsx"
        make_table(src)

        assert cli.main(["pick", str(src), "--rows", "abc"]) == 1
        assert "--rows" in capsys.readouterr().err
        assert cli.main(["pick", str(tmp_path / "none.xlsx"), "--rows", "1"]) == 1
        assert "見つかりません" in capsys.readouterr().err
        assert cli.main(["pick", str(src), "--rows", "99", "-o", str(tmp_path / "x.xlsx")]) == 1
        assert "99" in capsys.readouterr().err
        assert not (tmp_path / "x.xlsx").exists()

    def test_translate_can_hand_over_the_redone_rows_in_the_same_run(self, tmp_path, monkeypatch):
        src, dst = tmp_path / "t.xlsx", tmp_path / "fix.xlsx"
        make_table(src)
        monkeypatch.setattr(cli, "OllamaClient", Fake)

        code = cli.main(["translate", str(src), "--model", "m", "--sheet", "body", "--rows", "2,5", "--overwrite",
                         "-o", str(tmp_path / "out.xlsx"), "--extract-to", str(dst)])

        assert code == 0
        ws = openpyxl.load_workbook(dst)[BODY_SHEET]
        assert [(ws.cell(r, 1).value, ws.cell(r, 5).value) for r in range(2, ws.max_row + 1)] == [
            (2, "新しい訳です。"), (5, "新しい訳です。")]

    def test_extract_to_needs_rows(self, tmp_path, monkeypatch, capsys):
        src = tmp_path / "t.xlsx"
        make_table(src)
        monkeypatch.setattr(cli, "OllamaClient", Fake)

        assert cli.main(["translate", str(src), "--model", "m", "--extract-to", str(tmp_path / "f.xlsx")]) == 1
        assert "--rows" in capsys.readouterr().err


def test_with_both_sheets_a_number_missing_from_only_one_is_not_reported(tmp_path):
    src = tmp_path / "t.xlsx"
    make_table(src)  # 本文は1〜5、脚注は1〜2
    result = pick_rows(src, tmp_path / "p.xlsx", frozenset({1, 5, 9}), sheets=("body", "footnotes"))
    assert [n for _, n in result.missing] == [9]  # 5は本文にあるので、脚注に無くても注意しない


class TestHugeRowRanges:
    def test_an_absurdly_large_range_is_a_typo_not_a_request_to_allocate_a_billion_numbers(self):
        with pytest.raises(ValueError, match="大き"):
            parse_row_spec("1-1000000000")

    def test_a_large_but_plausible_range_is_fine(self):
        assert len(parse_row_spec("1-5000")) == 5000
