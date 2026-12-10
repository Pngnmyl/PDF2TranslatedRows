from pdf2rows.textline import code_block_text, join_pieces, line_to_piece
from pdf2rows.model import TextPiece
from tests.helpers import code_line, line, mixed_line


class TestLineToPiece:
    def test_restores_spaces_from_gaps(self):
        piece = line_to_piece(line("the three most basic"))
        assert piece.text == "the three most basic"

    def test_removes_superscript_footnote_marker_and_remembers_position(self):
        # 実PDF: "the program.1" の 1 は 9pt の上付き数字
        piece = line_to_piece(mixed_line([("the program.", 13.5), ("1", 9.0)]))
        assert piece.text == "the program."
        assert piece.footnote_refs == ((len("the program."), 1),)

    def test_marker_glued_to_digits_is_still_removed(self):
        # "536,870,911.6 Blech." の 6 は脚注番号
        piece = line_to_piece(mixed_line([("911.", 13.5), ("6", 9.0), (" Blech.", 13.5)]))
        assert piece.text == "911. Blech."
        assert piece.footnote_refs == ((4, 6),)


class TestJoinPieces:
    def test_lines_are_joined_with_a_space(self):
        text, _, _ = join_pieces([TextPiece("all", 1), TextPiece("Lisp programs", 1)])
        assert text == "all Lisp programs"

    def test_line_ending_with_single_hyphen_is_joined_without_space(self):
        # ブラウザ印刷のPDFでは自動ハイフネーションはないので、行末の - は本物のハイフン
        text, _, _ = join_pieces([TextPiece("mind-", 6), TextPiece("bending tedium", 6)])
        assert text == "mind-bending tedium"

    def test_line_ending_with_double_dash_keeps_a_space(self):
        text, _, _ = join_pieces([TextPiece("arguments--", 5), TextPiece("there's no", 5)])
        assert text == "arguments-- there's no"

    def test_page_of_each_character_is_tracked(self):
        text, pages, _ = join_pieces([TextPiece("ab", 3), TextPiece("cd", 4)])
        assert text == "ab cd"
        assert pages == [3, 3, 3, 4, 4]

    def test_footnote_ref_positions_are_shifted_to_joined_text(self):
        _, _, refs = join_pieces([TextPiece("ab", 1), TextPiece("cd.", 1, ((3, 2),))])
        assert refs == [(6, 2)]


class TestCodeBlockText:
    def test_indentation_is_restored_from_x_position(self):
        lines = [
            code_line("(defun verbose-sum (x y)", top=100.0),
            code_line('"Sum any two numbers."', top=110.5),
        ]
        # 2行目を2文字分(5.25pt × 2)右へずらす
        shifted = type(lines[1])(lines[1].page, lines[1].top,
                                 tuple(type(g)(g.text, g.x0 + 10.5, g.x1 + 10.5, g.font, g.size)
                                       for g in lines[1].glyphs))
        assert code_block_text([lines[0], shifted]) == '(defun verbose-sum (x y)\n  "Sum any two numbers."'

    def test_inner_alignment_spaces_are_kept(self):
        assert code_block_text([code_line("(foo 1)   ==> (1 10)")]) == "(foo 1)   ==> (1 10)"

    def test_large_vertical_gap_becomes_blank_line(self):
        lines = [code_line("CL-USER> (plot)", top=28.3), code_line("**", top=49.3), code_line("NIL", top=59.8)]
        assert code_block_text(lines) == "CL-USER> (plot)\n\n**\nNIL"
