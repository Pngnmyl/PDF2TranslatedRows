import builtins

from pdf2rows import gui


def test_main_explains_when_tkinter_is_missing(monkeypatch, capsys):
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name.startswith("tkinter"):
            raise ModuleNotFoundError("No module named 'tkinter'")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert gui.main() == 1
    assert "tkinter" in capsys.readouterr().err


def test_window_builds_and_runs_a_job_with_fake_widgets(tmp_path, monkeypatch):
    """本物の窓は出せないので、部品を偽物にして、組み立てと実行の流れで落ちないことだけ確かめる。"""
    from unittest.mock import MagicMock

    class Var:
        def __init__(self, value=""):
            self.value = value

        def get(self):
            return self.value

        def set(self, v):
            self.value = v

    tk = MagicMock()
    tk.StringVar, tk.BooleanVar = Var, Var
    ttk, root, box = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(gui, "installed_profile_names", lambda: ["a"])
    app = gui.App(root, tk, ttk, MagicMock(), box)

    app.pdf.set("")
    app._run_extract()  # PDF未指定 → 警告を出して、実行はしない
    assert box.showwarning.called and app.job is None

    started = []
    monkeypatch.setattr(gui, "Job", lambda cmd, on_line: started.append(cmd) or MagicMock(running=False, returncode=0, stopped=False))
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"x")
    app.pdf.set(str(pdf))
    app._run_extract()
    assert started and app.busy
    app.lines.put("[body 2/4] 行2: 完了")
    app._poll()  # 終了の検出と、経過の反映
    assert not app.busy
    assert app.xlsx.get().endswith("b_rows.xlsx")
