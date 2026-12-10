import builtins

from pdf2rows import gui


def test_main_explains_when_tkinter_is_missing(monkeypatch, capsys):
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name.startswith("tkinter"):
            raise ModuleNotFoundError("No module named 'tkinter'")
        return real_import(name, *a, **k)

    shown = []
    # 本物の窓(Windowsのメッセージ窓)を出すとテストが止まるので、出す代わりに記録する
    monkeypatch.setattr(gui, "_show_native_error", shown.append)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert gui.main() == 1
    assert "tkinter" in capsys.readouterr().err
    assert shown and "tkinter" in shown[0]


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


def _fake_app(monkeypatch, profiles_dir):
    from unittest.mock import MagicMock

    class Var:
        def __init__(self, value=""):
            self.value = value

        def get(self):
            return self.value

        def set(self, v):
            self.value = v

    class Text:
        def __init__(self, *a, **k):
            self.value = ""

        def delete(self, *a):
            self.value = ""

        def insert(self, _index, text):
            self.value += text

        def get(self, *a):
            return self.value + "\n"  # 本物の Text も末尾に改行を付けて返す

        def __getattr__(self, name):  # ログ欄の操作(yview・see など)は、何もしない
            return MagicMock()

    tk = MagicMock()
    tk.StringVar, tk.BooleanVar, tk.Text = Var, Var, Text
    monkeypatch.setattr(gui, "own_profiles_dir", lambda: profiles_dir)
    from pdf2rows.profile import list_profiles
    monkeypatch.setattr(gui, "installed_profile_names", lambda: [p.name for p in list_profiles([profiles_dir])[0]])
    monkeypatch.setattr(gui, "load_profile_by_name",
                        lambda name: __import__("pdf2rows.profile", fromlist=["x"]).find_profile(name, [profiles_dir]))
    box = MagicMock()
    return gui.App(MagicMock(), tk, MagicMock(), MagicMock(), box), box


def test_profile_tab_creates_edits_and_reloads_a_profile(tmp_path, monkeypatch):
    from pdf2rows.profile import load_profile
    app, box = _fake_app(monkeypatch, tmp_path)

    app._new_profile()
    app.profile_vars["name"].set("sicp")
    app.profile_vars["title"].set("SICP")
    app.profile_vars["heading_font"].set("Times-Bold")
    app.profile_texts["extra_rules"].insert("1.0", "式は残す。")
    app._save_profile()
    saved = load_profile(tmp_path / "sicp.toml")
    assert saved.heading_font == "Times-Bold" and saved.extra_rules == ("式は残す。",)
    assert not box.showwarning.called

    # 読み込んだ設定は、同じ名前なら確かめずに上書き保存する
    app._new_profile()
    assert app.profile_vars["heading_font"].get() != "Times-Bold"
    app.chosen_profile.set("sicp")
    app._load_profile()
    assert app.profile_vars["heading_font"].get() == "Times-Bold"
    app.profile_vars["subject"].set("計算機科学の教科書")
    app._save_profile()
    assert not box.askyesno.called
    assert load_profile(tmp_path / "sicp.toml").subject == "計算機科学の教科書"


def test_profile_tab_asks_before_replacing_another_file(tmp_path, monkeypatch):
    from pdf2rows.profile import load_profile
    app, box = _fake_app(monkeypatch, tmp_path)
    for title in ("A", "B"):
        app._new_profile()
        app.profile_vars["name"].set("sicp")
        app.profile_vars["title"].set(title)
        box.askyesno.return_value = False
        app._save_profile()
    assert box.askyesno.called
    assert load_profile(tmp_path / "sicp.toml").title == "A"  # 断ったので元のまま


def test_profile_tab_shows_bad_input_instead_of_saving(tmp_path, monkeypatch):
    app, box = _fake_app(monkeypatch, tmp_path)
    app._new_profile()
    app._save_profile()  # 名前が空
    assert box.showwarning.called
    assert not list(tmp_path.glob("*.toml"))


def test_glossary_dialog_opens_in_the_glossaries_folder(tmp_path, monkeypatch):
    app, _box = _fake_app(monkeypatch, tmp_path / "profiles")
    monkeypatch.setattr(gui, "glossaries_dir", lambda: tmp_path / "glossaries")
    app.filedialog.askopenfilename.return_value = ""
    app._pick_glossary()
    kwargs = app.filedialog.askopenfilename.call_args.kwargs
    assert kwargs["initialdir"] == str(tmp_path / "glossaries")
    assert (tmp_path / "glossaries").is_dir()  # 無ければ作ってから開く
