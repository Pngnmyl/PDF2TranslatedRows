import itertools

import openpyxl
import pytest

from pdf2rows import cli
from pdf2rows.compare import read_gold, run_models, write_comparison
from pdf2rows.export import BODY_SHEET, write_xlsx
from pdf2rows.llm import LlmError
from pdf2rows.model import Row


class ModelClient:
    """モデル名を訳に埋め込んで返す偽クライアント。"""

    def __init__(self, model):
        self.model = model

    def chat(self, messages, schema):
        if self.model == "missing":
            raise LlmError("model 'missing' not found")
        return f'{{"translation": "{self.model}の訳です。", "notes": "{self.model}の注"}}'


def step_clock(step=1.0):
    counter = itertools.count()
    return lambda: next(counter) * step


@pytest.fixture
def src(tmp_path):
    path = tmp_path / "rows.xlsx"
    body = [Row(i, "1", "本文", f"Sentence {i}.") for i in range(1, 6)]
    write_xlsx(body, [], path)
    return path


@pytest.fixture
def gold(tmp_path):
    path = tmp_path / "gold.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = BODY_SHEET
    ws.append(["番号", "PDFページ", "区分", "英文", "和訳", "解説"])
    for i in range(1, 6):
        ws.append([i, "1", "本文", f"Sentence {i}.", f"正解{i}の訳です。", f"正解{i}の注"])
    wb.save(path)
    return path


def run(src, models=("a", "b"), rows=(2, 3)):
    return run_models(src, list(models), ModelClient, {}, rows, clock=step_clock(), progress=lambda *_: None)


class TestRunModels:
    def test_each_model_translates_only_the_requested_rows(self, src):
        runs = run(src)
        assert [r.model for r in runs] == ["a", "b"]
        assert runs[0].results == {2: ("aの訳です。", "aの注"), 3: ("aの訳です。", "aの注")}
        assert runs[1].results[2][0] == "bの訳です。"

    def test_source_workbook_is_not_modified(self, src):
        run(src)
        assert openpyxl.load_workbook(src)[BODY_SHEET]["E3"].value is None

    def test_translated_rows_in_the_source_are_redone_for_a_fair_comparison(self, src):
        wb = openpyxl.load_workbook(src)
        wb[BODY_SHEET]["E3"] = "古い訳です。"
        wb.save(src)
        assert run(src, models=("a",))[0].results[2][0] == "aの訳です。"

    def test_time_is_measured_per_row_and_in_total(self, src):
        a = run(src, models=("a",), rows=(1, 3))[0]
        assert a.row_seconds == [1.0, 1.0, 1.0]
        assert a.seconds == 3.0

    def test_a_model_that_cannot_be_used_is_reported_and_the_rest_continue(self, src):
        runs = run(src, models=("missing", "a"))
        assert "not found" in runs[0].error and runs[0].results == {}
        assert runs[1].error is None and runs[1].done == 2


class TestWriteComparison:
    def test_comparison_sheet_puts_models_side_by_side(self, src, tmp_path):
        out = tmp_path / "cmp.xlsx"
        write_comparison(run(src), src, None, out)
        ws = openpyxl.load_workbook(out)["比較"]
        assert [c.value for c in ws[1]] == ["番号", "区分", "英文・コード", "a 和訳", "a 解説", "b 和訳", "b 解説"]
        assert [c.value for c in ws[2]] == [2, "本文", "Sentence 2.", "aの訳です。", "aの注", "bの訳です。", "bの注"]
        assert ws.max_row == 3

    def test_gold_columns_come_before_the_models(self, src, gold, tmp_path):
        out = tmp_path / "cmp.xlsx"
        write_comparison(run(src), src, read_gold(gold), out)
        ws = openpyxl.load_workbook(out)["比較"]
        assert [c.value for c in ws[1]][3:5] == ["正解 和訳", "正解 解説"]
        assert ws["D2"].value == "正解2の訳です。"

    def test_summary_sheet_has_counts_and_speed(self, src, tmp_path):
        out = tmp_path / "cmp.xlsx"
        write_comparison(run(src, models=("missing", "a")), src, None, out)
        rows = list(openpyxl.load_workbook(out)["集計"].iter_rows(min_row=2, values_only=True))
        assert rows[0][0] == "missing" and "not found" in rows[0][-1]
        assert list(rows[1][:5]) == ["a", 2, 0, 2.0, 1.0]  # モデル, 完了, 失敗, 合計秒, 1行あたり中央値

    def test_similarity_to_gold_is_reported_when_gold_is_given(self, src, gold, tmp_path):
        out = tmp_path / "cmp.xlsx"
        write_comparison(run(src, models=("a",)), src, read_gold(gold), out)
        header = [c.value for c in openpyxl.load_workbook(out)["集計"][1]]
        row = [c.value for c in openpyxl.load_workbook(out)["集計"][2]]
        similarity = row[header.index("正解との字面の類似度(参考)")]
        assert 0.0 < similarity < 1.0


def test_read_gold(gold):
    assert read_gold(gold)[3] == ("正解3の訳です。", "正解3の注")


def strip_sheet_dimension(path):
    """シートの大きさ情報(<dimension>)を消す。手作業で作った実物の表にこの状態のものがあり、
    読み取り専用で開くと、末尾が空の行が短いタプルで返ってくる。"""
    import re
    import shutil
    import zipfile

    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet"):
                data = re.sub(rb"<dimension[^>]*/>", b"", data)
            zout.writestr(item, data)
    shutil.move(tmp, path)


def test_read_gold_tolerates_rows_that_stop_before_the_translation_column(tmp_path):
    path = tmp_path / "short.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = BODY_SHEET
    ws.append(["番号", "PDFページ", "区分", "英文", "和訳", "解説"])
    ws.append([1, "1", "本文", "Sentence 1.", "訳です。", "注"])
    ws.append([2, "1", "本文", "Sentence 2."])  # 和訳・解説が未記入
    wb.save(path)
    strip_sheet_dimension(path)

    # 前提の確認: この状態では実際に短い行が返る(=不具合の条件を満たしている)
    rows = list(openpyxl.load_workbook(path, read_only=True)[BODY_SHEET].iter_rows(min_row=2, values_only=True))
    assert len(rows[1]) < 5

    assert read_gold(path) == {1: ("訳です。", "注"), 2: (None, None)}


def test_compare_command(src, gold, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "OllamaClient", lambda model, host, **kw: ModelClient(model))
    out = tmp_path / "cmp.xlsx"
    code = cli.main(["compare", str(src), "--models", "a", "b", "--rows", "1-2", "--gold", str(gold), "-o", str(out)])
    assert code == 0
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["比較", "集計"]
    assert wb["比較"].max_row == 3


class TestFailFastAndKeepResults:
    """実際の失敗: 3モデルを走らせた最後に、正解ファイルが無くて落ち、結果が全部消えた。"""

    def test_missing_gold_file_is_reported_before_any_model_runs(self, src, tmp_path, monkeypatch, capsys):
        created = []
        monkeypatch.setattr(cli, "OllamaClient", lambda model, host, **kw: created.append(model) or ModelClient(model))
        code = cli.main(["compare", str(src), "--models", "a", "--rows", "1-2",
                         "--gold", str(tmp_path / "nothing.xlsm"), "-o", str(tmp_path / "o.xlsx")])
        assert code == 1 and created == []  # 1つもモデルを動かさない
        assert "nothing.xlsm" in capsys.readouterr().err

    def test_missing_input_table_is_reported_before_any_model_runs(self, tmp_path, monkeypatch, capsys):
        created = []
        monkeypatch.setattr(cli, "OllamaClient", lambda model, host, **kw: created.append(model) or ModelClient(model))
        code = cli.main(["compare", str(tmp_path / "none.xlsx"), "--models", "a", "--rows", "1-2"])
        assert code == 1 and created == []
        assert "none.xlsx" in capsys.readouterr().err

    def test_on_model_done_is_called_after_each_model_with_the_runs_so_far(self, src):
        seen = []
        run_models(src, ["a", "b"], ModelClient, {}, (1, 2), clock=step_clock(), progress=lambda *_: None,
                   on_model_done=lambda runs: seen.append([r.model for r in runs]))
        assert seen == [["a"], ["a", "b"]]

    def test_results_of_finished_models_survive_a_crash_in_a_later_model(self, src, tmp_path, monkeypatch):
        class Crashy(ModelClient):
            def chat(self, messages, schema):
                if self.model == "boom":
                    raise RuntimeError("想定外の落ち方")
                return super().chat(messages, schema)

        monkeypatch.setattr(cli, "OllamaClient", lambda model, host, **kw: Crashy(model))
        out = tmp_path / "o.xlsx"
        with pytest.raises(RuntimeError):
            cli.main(["compare", str(src), "--models", "a", "boom", "--rows", "1-2", "-o", str(out)])
        header = [c.value for c in openpyxl.load_workbook(out)["比較"][1]]
        assert "a 和訳" in header  # 1つ目のモデルの結果は、ファイルに残っている


class TestPartialResults:
    """実際の失敗: gemma4 は5行訳したあと時間切れになり、その5行の結果まで捨てられた。"""

    def test_rows_finished_before_a_communication_error_are_kept(self, src):
        class TimesOut(ModelClient):
            calls = 0

            def chat(self, messages, schema):
                TimesOut.calls += 1
                if TimesOut.calls > 2:
                    raise LlmError("Ollamaに接続できません: timed out")
                return super().chat(messages, schema)

        run = run_models(src, ["slow"], TimesOut, {}, (1, 5), clock=step_clock(), progress=lambda *_: None)[0]
        assert sorted(run.results) == [1, 2]
        assert run.done == 2 and "timed out" in run.error

    def test_partial_run_gets_its_own_columns_and_the_error_in_the_summary(self, src, tmp_path):
        run = ModelRunFactory.partial()
        out = tmp_path / "cmp.xlsx"
        write_comparison([run], src, None, out)
        wb = openpyxl.load_workbook(out)
        assert [c.value for c in wb["比較"][1]][3:] == ["slow 和訳", "slow 解説"]
        assert wb["比較"]["D2"].value == "途中までの訳です。"
        assert "timed out" in list(wb["集計"].iter_rows(min_row=2, values_only=True))[0][-1]


class ModelRunFactory:
    @staticmethod
    def partial():
        from pdf2rows.compare import ModelRun
        return ModelRun("slow", results={1: ("途中までの訳です。", "注")}, done=1, seconds=5.0,
                        row_seconds=[5.0], error="timed out")


def test_comparison_sheet_keeps_text_starting_with_equals_as_text(tmp_path):
    import openpyxl

    from pdf2rows.compare import COMPARE_SHEET, ModelRun, write_comparison
    from pdf2rows.export import write_xlsx
    from pdf2rows.model import Row

    src, out = tmp_path / "rows.xlsx", tmp_path / "compare.xlsx"
    write_xlsx([Row(1, "1", "コード", "=> 10")], [], src)
    write_comparison([ModelRun("m", results={1: ("=訳", "=解説")})], src, None, out)
    ws = openpyxl.load_workbook(out)[COMPARE_SHEET]
    assert [(c.data_type, c.value) for c in ws[2]][2:] == [("s", "=> 10"), ("s", "=訳"), ("s", "=解説")]


def test_control_characters_in_a_comparison_do_not_crash_the_workbook(tmp_path):
    import openpyxl

    from pdf2rows.compare import COMPARE_SHEET, ModelRun, write_comparison
    from pdf2rows.export import write_xlsx
    from pdf2rows.model import Row

    src, out = tmp_path / "rows.xlsx", tmp_path / "compare.xlsx"
    write_xlsx([Row(1, "1", "本文", "Hello.")], [], src)
    write_comparison([ModelRun("m", results={1: ("訳\x0c", "解説\x00")})], src, None, out)
    ws = openpyxl.load_workbook(out)[COMPARE_SHEET]
    assert [c.value for c in ws[2]][3:] == ["訳", "解説"]
