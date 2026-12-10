from pdf2rows.prompts import Task, build_messages, kind_of


def task(text="Hello.", category="本文", footnotes=(), context=()):
    return Task(number=7, category=category, text=text, footnotes=footnotes, context=context)


def user_message(messages):
    assert messages[-1]["role"] == "user"
    return messages[-1]["content"]


class TestKindOf:
    def test_categories(self):
        assert kind_of("見出し") == "heading"
        assert kind_of("本文") == "text"
        assert kind_of("コード") == "code"
        assert kind_of("脚注4") == "text"
        assert kind_of("脚注4・コード") == "code"


class TestBuildMessages:
    def test_is_just_the_instructions_and_the_target(self):
        assert [m["role"] for m in build_messages(task(), {})] == ["system", "user"]

    def test_starts_with_system_and_ends_with_the_target_text(self):
        messages = build_messages(task("Most of the language."), {})
        assert messages[0]["role"] == "system"
        assert "Most of the language." in user_message(messages)

    def test_code_task_asks_for_behaviour_not_literal_translation(self):
        messages = build_messages(task("(+ 1 2) ==> 3", category="コード"), {})
        assert "動作" in messages[0]["content"]
        assert "コード" in user_message(messages)

    def test_only_relevant_glossary_terms_are_included(self):
        glossary = {"parameter": "パラメーター", "macro": "マクロ"}
        content = user_message(build_messages(task("Each parameter has a name."), glossary))
        assert "parameter" in content and "パラメーター" in content
        assert "マクロ" not in content

    def test_previous_sentences_are_given_as_context(self):
        ctx = (("Earlier sentence.", "前の文です。"), ("Second earlier.", None))
        content = user_message(build_messages(task(context=ctx), {}))
        assert "Earlier sentence." in content and "前の文です。" in content
        assert "Second earlier." in content

    def test_footnote_text_is_given_when_the_sentence_refers_to_one(self):
        content = user_message(build_messages(task(footnotes=("Usually names are short.",)), {}))
        assert "Usually names are short." in content

    def test_no_footnote_section_when_there_is_no_reference(self):
        assert "脚注" not in user_message(build_messages(task(), {}))

    def test_long_context_is_truncated(self):
        ctx = (("x" * 5000, None),)
        assert len(user_message(build_messages(task(context=ctx), {}))) < 2000


def test_system_prompt_tells_the_model_not_to_guess_in_notes():
    # 実際に出た失敗: 自信のない解説を作文して書いてしまう
    for category in ("本文", "見出し", "コード"):
        assert "確信" in build_messages(task(category=category), {})[0]["content"]


def test_notes_must_not_be_left_empty_but_must_not_be_guessed():
    # 実際の失敗: 「空でよい」と書いたところ、本文の解説がほぼ全部空になった
    for category in ("本文", "見出し", "コード"):
        system = build_messages(task(category=category), {})[0]["content"]
        assert "空文字でよい" not in system
        assert "空にしない" in system


def test_text_notes_follow_the_word_equals_meaning_style_of_the_existing_sheet():
    assert "語句＝意味" in build_messages(task(), {})[0]["content"]


class TestProfile:
    def other_book(self, **kw):
        from dataclasses import replace

        from pdf2rows.profile import DEFAULT_PROFILE
        return replace(DEFAULT_PROFILE, subject="数理論理学の教科書", extra_rules=("式は訳さずそのまま残す。",),
                       **kw)

    def test_subject_and_extra_rules_appear_in_the_system_message(self):
        system = build_messages(task(), {}, self.other_book())[0]["content"]
        assert "数理論理学の教科書" in system
        assert "式は訳さずそのまま残す。" in system

def test_the_result_marker_rule_appears_only_for_a_book_that_uses_one():
    from dataclasses import replace

    from pdf2rows.profile import DEFAULT_PROFILE
    from pdf2rows.prompts import system_message

    assert "評価結果" not in system_message("code", DEFAULT_PROFILE)  # 既定では記号なし
    lisp = replace(DEFAULT_PROFILE, code_result_marker="==>")
    assert "「==>」の右側は評価結果" in system_message("code", lisp)
    scheme = replace(DEFAULT_PROFILE, code_result_marker="=>")
    assert "「=>」の右側は評価結果" in system_message("code", scheme)


def test_a_row_without_a_category_is_treated_as_text():
    from pdf2rows.prompts import kind_of

    assert kind_of(None) == "text" and kind_of("") == "text"
