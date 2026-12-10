from pdf2rows.sentences import split_sentences


def spans_to_text(text: str) -> list[str]:
    return [text[s:e] for s, e in split_sentences(text)]


def test_splits_on_period_followed_by_capital():
    assert spans_to_text("Blech. That kind of tedium.") == ["Blech.", "That kind of tedium."]


def test_question_mark_ends_sentence():
    assert spans_to_text("Isn't that it? Of course it is.") == ["Isn't that it?", "Of course it is."]


def test_parenthesized_sentence_is_its_own_sentence():
    text = "It adds up every value it gets. (It also accepts an empty list.) These calls are all valid:"
    assert spans_to_text(text) == [
        "It adds up every value it gets.",
        "(It also accepts an empty list.)",
        "These calls are all valid:",
    ]


def test_colon_does_not_end_sentence():
    text = "List them in this order: the mandatory ones first."
    assert spans_to_text(text) == [text]


def test_abbreviation_does_not_end_sentence():
    text = "Values as code, a.k.a. quoted forms."
    assert spans_to_text(text) == [text]


def test_ellipsis_inside_code_does_not_end_sentence():
    text = "Writing (call (wrap (...) ...)) here is not allowed."
    assert spans_to_text(text) == [text]


def test_number_after_period_like_chapter_reference_is_fine():
    assert spans_to_text("It ranges from 4,096 to 536,870,911. Blech.") == [
        "It ranges from 4,096 to 536,870,911.",
        "Blech.",
    ]
