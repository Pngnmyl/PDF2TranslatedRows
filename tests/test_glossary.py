from pdf2rows.glossary import load_glossary, parse_glossary, relevant_terms


def test_parse_ignores_comments_and_blank_lines():
    text = "# コメント\n\nparameter = パラメーター\nargument=引数\n"
    assert parse_glossary(text) == {"parameter": "パラメーター", "argument": "引数"}


def test_relevant_terms_matches_whole_words_case_insensitively():
    glossary = {"parameter": "パラメーター", "list": "リスト", "argument": "引数"}
    found = relevant_terms(glossary, "Parameters and the List of arguments")
    # parameter は複数形でも拾い、list は大文字でも拾う
    assert found == {"parameter": "パラメーター", "list": "リスト", "argument": "引数"}


def test_relevant_terms_does_not_match_inside_other_words():
    assert relevant_terms({"list": "リスト"}, "The listener is blocked.") == {}


def test_multiword_terms_are_matched():
    found = relevant_terms({"generic function": "総称関数"}, "A generic function dispatches.")
    assert found == {"generic function": "総称関数"}


def test_glossary_file_is_read_and_later_lines_win(tmp_path):
    path = tmp_path / "g.txt"
    path.write_text("parameter = 引数\nthunk = サンク\nparameter = 仮引数\n", encoding="utf-8")
    glossary = load_glossary(path)
    assert glossary["parameter"] == "仮引数"
    assert glossary["thunk"] == "サンク"
    assert len(glossary) == 2


def test_no_glossary_file_means_no_terms():
    assert load_glossary(None) == {}


def test_profile_glossary_combines_profile_terms_and_command_line_terms(tmp_path):
    from dataclasses import replace

    from pdf2rows.glossary import profile_glossary
    from pdf2rows.profile import DEFAULT_PROFILE

    (tmp_path / "book.txt").write_text("theorem = 定理\nfunction = 写像\n", encoding="utf-8")
    (tmp_path / "extra.txt").write_text("lemma = 補題\n", encoding="utf-8")
    profile = replace(DEFAULT_PROFILE, glossary_path=tmp_path / "book.txt")

    glossary = profile_glossary(profile, tmp_path / "extra.txt")

    assert glossary == {"theorem": "定理", "function": "写像", "lemma": "補題"}  # コマンドラインが最後に上書き


def test_inflections_of_words_ending_in_e_or_y_are_found():
    from pdf2rows.glossary import relevant_terms

    glossary = {"evaluate": "評価する", "body": "本体", "function": "関数"}
    assert set(relevant_terms(glossary, "It keeps evaluating the bodies of functions.")) == set(glossary)
