import json

import openpyxl
import pytest

from pdf2rows.export import BODY_SHEET, FOOTNOTE_SHEET, write_xlsx
from pdf2rows.model import Row
from pdf2rows.prompts import Task
from pdf2rows.translate import ReplyError, TranslationFailed, fill_workbook, parse_reply, translate_task


def reply(translation="日本語です。", notes="メモ"):
    return json.dumps({"translation": translation, "notes": notes}, ensure_ascii=False)


class FakeClient:
    """用意した返答を順に返す。呼ばれたメッセージも記録する。"""

    def __init__(self, *replies, fn=None):
        self.replies = list(replies)
        self.fn = fn
        self.calls = []

    def chat(self, messages, schema):
        self.calls.append(messages)
        if self.fn:
            return self.fn(messages)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def a_task(text="Hello."):
    return Task(number=1, category="本文", text=text, footnotes=(), context=())


class TestParseReply:
    def test_valid(self):
        r = parse_reply(reply("和訳です。", "解説です。"))
        assert (r.translation, r.notes) == ("和訳です。", "解説です。")

    def test_code_fence_is_tolerated(self):
        assert parse_reply("```json\n" + reply() + "\n```").translation == "日本語です。"

    @pytest.mark.parametrize("raw", ["not json", '{"translation": "日本語です。"}', "[]", '{"translation": 1, "notes": ""}'])
    def test_malformed_replies_are_rejected(self, raw):
        with pytest.raises(ReplyError):
            parse_reply(raw)

    def test_translation_without_japanese_is_rejected(self):
        # モデルが英文をそのまま返す失敗を検出する
        with pytest.raises(ReplyError):
            parse_reply(reply("Hello there."))

    def test_empty_notes_are_allowed(self):
        assert parse_reply(reply(notes="")).notes == ""

    def test_surrounding_whitespace_is_trimmed(self):
        assert parse_reply(reply("  和訳。\n", " 解説 ")).translation == "和訳。"


class TestTranslateTask:
    def test_retries_after_a_bad_reply(self):
        client = FakeClient("garbage", reply("2回目で成功。"))
        assert translate_task(a_task(), client, {}).translation == "2回目で成功。"
        assert len(client.calls) == 2

    def test_gives_up_after_max_attempts(self):
        client = FakeClient("garbage")
        with pytest.raises(TranslationFailed):
            translate_task(a_task(), client, {}, max_attempts=3)
        assert len(client.calls) == 3

    def test_retry_tells_the_model_what_was_wrong(self):
        client = FakeClient("garbage", reply())
        translate_task(a_task(), client, {})
        retry_messages = client.calls[1]
        assert retry_messages[-2] == {"role": "assistant", "content": "garbage"}
        assert "JSON" in retry_messages[-1]["content"]


@pytest.fixture
def workbook(tmp_path):
    body = [
        Row(1, "1", "見出し", "5. Functions"),
        Row(2, "1", "本文", "Any symbol works.", (2,)),
        Row(3, "1", "コード", "(defun f ())"),
    ]
    footnotes = [
        Row(1, "9", "脚注2", "Usually names are"),
        Row(2, "9", "脚注2", "short."),
    ]
    path = tmp_path / "rows.xlsx"
    write_xlsx(body, footnotes, path)
    return path


def cells(path, sheet=BODY_SHEET):
    ws = openpyxl.load_workbook(path)[sheet]
    return [(r[0], r[4], r[5]) for r in ws.iter_rows(min_row=2, values_only=True)]


class TestFillWorkbook:
    def test_fills_translation_and_notes_for_every_row(self, workbook):
        summary = fill_workbook(workbook, FakeClient(reply("訳。", "注。")), {}, progress=lambda *_: None)
        assert cells(workbook) == [(1, "訳。", "注。"), (2, "訳。", "注。"), (3, "訳。", "注。")]
        assert cells(workbook, FOOTNOTE_SHEET) == [(1, "訳。", "注。"), (2, "訳。", "注。")]
        assert (summary.done, summary.skipped, summary.failed) == (5, 0, [])

    def test_already_translated_rows_are_kept_and_not_sent_again(self, workbook):
        fill_workbook(workbook, FakeClient(reply("最初。")), {}, rows=(1, 1), sheets=("body",), progress=lambda *_: None)
        client = FakeClient(reply("二回目。"))
        summary = fill_workbook(workbook, client, {}, sheets=("body",), progress=lambda *_: None)
        assert [c[1] for c in cells(workbook)] == ["最初。", "二回目。", "二回目。"]
        assert summary.skipped == 1 and len(client.calls) == 2

    def test_overwrite_redoes_translated_rows(self, workbook):
        fill_workbook(workbook, FakeClient(reply("最初。")), {}, sheets=("body",), progress=lambda *_: None)
        fill_workbook(workbook, FakeClient(reply("やり直し。")), {}, sheets=("body",), overwrite=True,
                      progress=lambda *_: None)
        assert {c[1] for c in cells(workbook)} == {"やり直し。"}

    def test_row_range_limits_what_is_translated(self, workbook):
        client = FakeClient(reply())
        fill_workbook(workbook, client, {}, rows=(2, 2), sheets=("body",), progress=lambda *_: None)
        assert [c[1] for c in cells(workbook)] == [None, "日本語です。", None]
        assert len(client.calls) == 1

    def test_failed_row_is_left_blank_and_marked_for_review(self, workbook):
        # 「訳す対象」に該当文が入っているときだけ失敗させる(再試行・次行の文脈には反応しない)
        def fn(messages):
            targeted = any("【訳す対象】\nAny symbol works." in m["content"] for m in messages)
            return "garbage" if targeted else reply()

        client = FakeClient(fn=fn)
        summary = fill_workbook(workbook, client, {}, sheets=("body",), progress=lambda *_: None)
        rows = cells(workbook)
        assert rows[1][1] is None and "要確認" in rows[1][2]
        assert summary.failed == [("body", 2)]
        assert rows[0][1] and rows[2][1]  # 他の行は処理が続く

    def test_failed_row_is_retried_on_next_run(self, workbook):
        fill_workbook(workbook, FakeClient("garbage"), {}, rows=(2, 2), sheets=("body",), progress=lambda *_: None)
        fill_workbook(workbook, FakeClient(reply("今度は成功。")), {}, rows=(2, 2), sheets=("body",),
                      progress=lambda *_: None)
        assert cells(workbook)[1][1] == "今度は成功。"

    def test_referenced_footnote_text_is_sent_with_the_sentence(self, workbook):
        client = FakeClient(reply())
        fill_workbook(workbook, client, {}, rows=(2, 2), sheets=("body",), progress=lambda *_: None)
        assert "Usually names are short." in client.calls[0][-1]["content"]

    def test_previous_rows_are_sent_as_context(self, workbook):
        client = FakeClient(reply("前の訳。"))
        fill_workbook(workbook, client, {}, rows=(1, 2), sheets=("body",), progress=lambda *_: None)
        second = client.calls[1][-1]["content"]
        assert "5. Functions" in second and "前の訳。" in second

    def test_progress_is_saved_periodically_so_an_interrupted_run_can_resume(self, workbook):
        class Boom(Exception):
            pass

        def fn(messages):
            if "(defun f ())" in messages[-1]["content"]:
                raise Boom()
            return reply("訳。")

        with pytest.raises(Boom):
            fill_workbook(workbook, FakeClient(fn=fn), {}, sheets=("body",), save_every=100,
                          progress=lambda *_: None)
        # 途中で落ちても、それまでの結果はファイルに残る
        assert [c[1] for c in cells(workbook)] == ["訳。", "訳。", None]


class TestCodeReplyGuard:
    """コード行は「訳」ではなく動作の説明を返させる。コードを訳しただけの返答は再試行に回す。"""

    def test_literal_translation_of_code_is_rejected(self):
        # 実際に出た失敗: 識別子を日本語に置き換え、末尾に ; を足しただけの返答
        with pytest.raises(ReplyError):
            parse_reply(reply('関数名 (パラメーター*)\n  "任意の文字列".\n  本体形式*;'), kind="code")

    def test_one_line_explanation_is_accepted(self):
        assert parse_reply(reply("関数を定義します。"), kind="code").translation == "関数を定義します。"

    def test_multiline_reply_is_rejected_for_code(self):
        with pytest.raises(ReplyError):
            parse_reply(reply("一行目です。\n二行目です。"), kind="code")

    def test_text_and_heading_are_not_affected(self):
        assert parse_reply(reply("5. 関数"), kind="heading").translation == "5. 関数"
        assert parse_reply(reply("訳です"), kind="text").translation == "訳です"

    def test_translate_task_retries_a_code_task_with_a_literal_reply(self):
        task = Task(number=1, category="コード", text="(defun f ())", footnotes=(), context=())
        client = FakeClient("{\"translation\": \"関数名 (引数)\", \"notes\": \"\"}", reply("関数fを定義します。"))
        assert translate_task(task, client, {}).translation == "関数fを定義します。"


class TestEmptyNotes:
    def test_empty_notes_trigger_a_retry_that_asks_for_notes(self):
        client = FakeClient(reply("訳です。", ""), reply("訳です。", "語句＝意味"))
        assert translate_task(a_task(), client, {}).notes == "語句＝意味"
        assert "notes" in client.calls[1][-1]["content"]

    def test_translation_is_kept_if_notes_stay_empty_after_all_attempts(self):
        client = FakeClient(reply("訳です。", ""))
        result = translate_task(a_task(), client, {}, max_attempts=3)
        assert (result.translation, result.notes) == ("訳です。", "")
        assert len(client.calls) == 3

    def test_unusable_replies_still_fail_even_if_an_earlier_one_had_empty_notes(self):
        # 1回目: 訳はあるが解説が空 → 2回目以降が壊れていても、1回目の訳は捨てない
        client = FakeClient(reply("訳です。", ""), "garbage")
        assert translate_task(a_task(), client, {}, max_attempts=2).translation == "訳です。"


class TestMarkdownLeak:
    """translategemma は和訳・解説のコード片を `...` で囲んで返す。表(Excel)では記号がそのまま見えてしまう。"""

    def test_backticks_around_tokens_are_removed(self):
        r = parse_reply(reply("`funcall`を使って`min`から`max`まで。", "`FUNCALL`＝関数呼び出し"))
        assert (r.translation, r.notes) == ("funcallを使ってminからmaxまで。", "FUNCALL＝関数呼び出し")

    def test_a_lone_backtick_is_kept_because_it_is_lisp_syntax(self):
        assert parse_reply(reply("バッククォート(`)は準引用です。")).translation == "バッククォート(`)は準引用です。"


def test_translate_task_uses_the_given_profile_for_the_prompt():
    from dataclasses import replace

    from pdf2rows.profile import DEFAULT_PROFILE

    client = FakeClient(reply())
    profile = replace(DEFAULT_PROFILE, subject="化学の教科書")

    translate_task(a_task(), client, {}, profile=profile)

    assert "化学の教科書" in client.calls[0][0]["content"]
    assert len(client.calls[0]) == 2


def test_format_duration():
    from pdf2rows.translate import format_duration
    assert format_duration(0.04) == "0.0秒"
    assert format_duration(25.34) == "25.3秒"
    assert format_duration(59.96) == "1分00秒"  # 繰り上がりで「60.0秒」と出さない
    assert format_duration(185) == "3分05秒"
    assert format_duration(3723) == "1時間02分03秒"
    assert format_duration(-1) == "0.0秒"


def test_progress_reports_seconds_per_translated_row(workbook):
    ticks = iter([0.0, 2.0, 2.5, 10.5, 11.0, 11.0, 11.0, 11.0])  # 行ごとに開始・終了の2回読む
    events = []
    fill_workbook(workbook, FakeClient(reply("訳。", "注。")), {}, rows=(1, 2), sheets=("body",),
                  progress=lambda *a: events.append(a), clock=lambda: next(ticks))
    assert [(e[3], e[4], e[5]) for e in events] == [(1, "完了", 2.0), (2, "完了", 8.0)]


def test_skipped_rows_have_no_seconds(workbook):
    fill_workbook(workbook, FakeClient(reply("訳。", "注。")), {}, rows=(1, 1), sheets=("body",), progress=lambda *_: None)
    events = []
    fill_workbook(workbook, FakeClient(reply("訳。", "注。")), {}, rows=(1, 1), sheets=("body",),
                  progress=lambda *a: events.append(a))
    assert events[0][4] == "翻訳済みのため飛ばす" and events[0][5] is None


def test_default_progress_prints_the_time(capsys):
    from pdf2rows.translate import default_progress
    default_progress("body", 3, 10, 7, "完了", 25.34)
    default_progress("body", 4, 10, 8, "翻訳済みのため飛ばす", None)
    out = capsys.readouterr().out.splitlines()
    assert out == ["[body 3/10] 行7: 完了 (25.3秒)", "[body 4/10] 行8: 翻訳済みのため飛ばす"]
