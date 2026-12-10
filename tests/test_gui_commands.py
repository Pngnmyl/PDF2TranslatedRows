"""GUIが組み立てるコマンドと、出力の読み取りのテスト(窓は出さず、中身だけを確かめる)。"""
import sys

import pytest

from pdf2rows.gui_commands import (
    ExtractForm, FormError, TranslateForm, build_extract_args, build_translate_args, parse_progress_line,
)


def test_extract_args_minimal(tmp_path):
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"x")
    assert build_extract_args(ExtractForm(pdf=str(pdf))) == [str(pdf)]


def test_extract_args_with_profile_and_output(tmp_path):
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"x")
    form = ExtractForm(pdf=str(pdf), profile="sicp", output=str(tmp_path / "o.xlsx"))
    assert build_extract_args(form) == [str(pdf), "--profile", "sicp", "-o", str(tmp_path / "o.xlsx")]


def test_extract_requires_an_existing_pdf(tmp_path):
    with pytest.raises(FormError, match="PDF"):
        build_extract_args(ExtractForm(pdf=""))
    with pytest.raises(FormError, match="見つかりません"):
        build_extract_args(ExtractForm(pdf=str(tmp_path / "none.pdf")))


def _xlsx(tmp_path):
    p = tmp_path / "rows.xlsx"
    p.write_bytes(b"x")
    return str(p)


def test_translate_args_defaults(tmp_path):
    x = _xlsx(tmp_path)
    args = build_translate_args(TranslateForm(xlsx=x, model="gemma4:12b"))
    assert args == ["translate", x, "--model", "gemma4:12b", "--no-think"]


def test_translate_args_all_options(tmp_path):
    x = _xlsx(tmp_path)
    form = TranslateForm(xlsx=x, model="m", rows="1-20", sheet="all", no_think=False, overwrite=True,
                         timeout="1200", num_ctx="8192")
    assert build_translate_args(form) == ["translate", x, "--model", "m", "--rows", "1-20", "--sheet", "all",
                                          "--overwrite", "--timeout", "1200", "--num-ctx", "8192"]


def test_translate_sheet_auto_is_left_to_the_cli(tmp_path):
    args = build_translate_args(TranslateForm(xlsx=_xlsx(tmp_path), model="m", sheet="自動"))
    assert "--sheet" not in args


@pytest.mark.parametrize("field,value,word", [
    ("xlsx", "", "表"),
    ("model", " ", "モデル"),
    ("rows", "abc", "行"),
    ("rows", "1-10000000", "行"),
    ("timeout", "abc", "待ち時間"),
    ("timeout", "-5", "待ち時間"),
    ("num_ctx", "1.5", "num_ctx"),
])
def test_translate_rejects_bad_input(tmp_path, field, value, word):
    form = TranslateForm(xlsx=_xlsx(tmp_path), model="m")
    setattr(form, field, value)
    with pytest.raises(FormError, match=word):
        build_translate_args(form)


def test_translate_rejects_missing_table(tmp_path):
    with pytest.raises(FormError, match="見つかりません"):
        build_translate_args(TranslateForm(xlsx=str(tmp_path / "none.xlsx"), model="m"))


def test_parse_progress_line():
    assert parse_progress_line("[body 12/308] 行5: 完了") == (12, 308)
    assert parse_progress_line("[footnotes 3/9] 行3: 翻訳済みのため飛ばす") == (3, 9)
    assert parse_progress_line("完了 10 行") is None
    assert parse_progress_line("") is None


def test_parse_progress_line_with_seconds():
    assert parse_progress_line("[body 12/308] 行5: 完了 (25.3秒)") == (12, 308)
