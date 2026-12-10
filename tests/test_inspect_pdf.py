from pdf2rows.inspect_pdf import describe_lines, format_table
from tests.helpers import ARIAL_BOLD, code_line, line


def test_lines_with_the_same_font_size_and_indent_are_grouped_most_frequent_first():
    lines = [
        line("Body text one.", top=100),
        line("Body text two.", top=120),
        line("Body text three.", top=140),
        line("Chapter 1", font=ARIAL_BOLD, size=20.2, top=60),
        code_line("(defun foo ())", top=200),
    ]

    groups = describe_lines(lines)

    assert [(g.count, g.font, g.size, g.x0) for g in groups] == [
        (3, "Noto-Serif-JP", 13.5, 36),
        (1, "Arial-BoldMT", 20.2, 36),
        (1, "BIZ-UDGothic", 10.5, 54),
    ]
    assert groups[0].sample == "Body text one."  # 最初に現れた行を見本にする
    assert groups[0].pages == (1, 1)


def test_a_long_sample_is_shortened_and_the_table_lists_every_group():
    groups = describe_lines([line("x" * 200)])

    assert len(groups[0].sample) <= 60
    table = format_table(groups)
    assert "Noto-Serif-JP" in table and "13.5" in table and "件数" in table


def test_only_the_top_groups_are_returned():
    lines = [line("a", size=float(s), top=float(s)) for s in range(10, 20)]

    assert len(describe_lines(lines, top=3)) == 3
