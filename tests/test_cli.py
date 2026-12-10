from pathlib import Path

import openpyxl

from pdf2rows.cli import default_output_path, main


def test_default_output_is_next_to_input():
    assert default_output_path(Path("dir/5. Functions.pdf")) == Path("dir/5. Functions_rows.xlsx")


