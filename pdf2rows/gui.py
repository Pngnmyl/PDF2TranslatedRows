"""pdf2rows の簡易GUI(Tkinter)。「表を作る」「翻訳する」「本の設定」を、窓から行う。

中身のコマンドは、これまでの `pdf2rows ...` をそのまま別プロセスで呼ぶだけ。
入力の検証・引数の組み立ては gui_commands.py、設定の入力欄 ⇔ 設定ファイルは gui_profile.py、
プロセスの実行・停止は gui_runner.py にある。
起動: pdf2rows-gui.bat(または  python -m pdf2rows.gui)
"""
from __future__ import annotations

import queue
import sys
from pathlib import Path

from pdf2rows.cli import DEFAULT_MODEL, default_output_path
from pdf2rows.gui_commands import (
    SHEET_CHOICES, ExtractForm, FormError, TranslateForm, build_extract_args, build_inspect_args,
    build_translate_args, parse_progress_line,
)
from pdf2rows.gui_profile import (
    BASIC, FIELDS, FLAG, LINES, READING, TRANSLATION, blank_fields, profile_to_fields, save_fields,
)
from pdf2rows.gui_runner import Job, python_command

SUGGESTED_MODELS = ("gemma4:12b", "qwen2.5:14b-instruct", "qwen3.5:9b", DEFAULT_MODEL)
POLL_MS = 100  # 別プロセスの出力を窓へ反映する間隔


def installed_profile_names() -> list[str]:
    """登録済みの本の設定の名前(読めない設定は飛ばす)。"""
    from pdf2rows.profile import list_profiles, search_dirs
    profiles, _broken = list_profiles(search_dirs())
    return [p.name for p in profiles]


def load_profile_by_name(name: str):
    from pdf2rows.profile import find_profile, search_dirs
    return find_profile(name, search_dirs())


def glossaries_dir() -> Path:
    """用語集ファイルを置くフォルダ。「選ぶ…」で最初に開く。"""
    from pdf2rows.profile import glossaries_dir as folder
    return folder()


def own_profiles_dir() -> Path:
    """設定を保存するフォルダ(作業フォルダの profiles/。コマンドと同じ場所)。"""
    from pdf2rows.profile import user_profiles_dir
    return user_profiles_dir()


class App:
    def __init__(self, root, tk, ttk, filedialog, messagebox):
        self.root, self.tk, self.ttk = root, tk, ttk
        self.filedialog, self.messagebox = filedialog, messagebox
        self.lines: queue.Queue[str] = queue.Queue()  # 別スレッドから窓へ渡す(Tkは窓のスレッドからしか触れない)
        self.job: Job | None = None
        self.run_buttons: list = []
        self.busy = False
        self.after_success = None
        root.title("pdf2rows")
        root.geometry("900x820")
        self._build_tabs()
        self._build_log_area()
        root.after(POLL_MS, self._poll)

    # ---- 画面の組み立て ----
    def _build_tabs(self):
        tk, ttk = self.tk, self.ttk
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="x", padx=8, pady=8)
        self.tab_extract = ttk.Frame(notebook, padding=8)
        self.tab_translate = ttk.Frame(notebook, padding=8)
        notebook.add(self.tab_extract, text="① 表を作る")
        notebook.add(self.tab_translate, text="② 翻訳する")
        self.tab_profile = ttk.Frame(notebook, padding=8)
        notebook.add(self.tab_profile, text="③ 本の設定")

        # ① 表を作る
        self.pdf = tk.StringVar()
        self.profile = tk.StringVar()
        self.output = tk.StringVar()
        f = self.tab_extract
        self._file_row(f, 0, "PDF", self.pdf, self._pick_pdf)
        ttk.Label(f, text="本の設定").grid(row=1, column=0, sticky="w", pady=4)
        self.extract_profile_box = ttk.Combobox(f, textvariable=self.profile, values=installed_profile_names())
        self.extract_profile_box.grid(row=1, column=1, sticky="we")
        ttk.Label(f, text="(空欄=汎用の既定値)").grid(row=1, column=2, sticky="w")
        self._file_row(f, 2, "出力(空欄=PDFと同じ場所)", self.output, self._pick_output, save=True)
        self._run_button(f, 3, "表を作る", self._run_extract)
        f.columnconfigure(1, weight=1)

        # ② 翻訳する
        self.xlsx = tk.StringVar()
        self.model = tk.StringVar(value=SUGGESTED_MODELS[0])
        self.rows = tk.StringVar()
        self.sheet = tk.StringVar(value=SHEET_CHOICES[0])
        self.no_think = tk.BooleanVar(value=True)
        self.overwrite = tk.BooleanVar(value=False)
        self.timeout = tk.StringVar()
        self.num_ctx = tk.StringVar()
        t = self.tab_translate
        self._file_row(t, 0, "表(xlsx)", self.xlsx, self._pick_xlsx)
        ttk.Label(t, text="モデル").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Combobox(t, textvariable=self.model, values=SUGGESTED_MODELS).grid(row=1, column=1, sticky="we")
        ttk.Label(t, text="行の範囲(空欄=全件)").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(t, textvariable=self.rows).grid(row=2, column=1, sticky="we")
        ttk.Label(t, text="例: 1-20 / 198,234-240").grid(row=2, column=2, sticky="w")
        ttk.Label(t, text="対象のシート").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Combobox(t, textvariable=self.sheet, values=SHEET_CHOICES, state="readonly").grid(row=3, column=1, sticky="we")
        ttk.Checkbutton(t, text="考えさせない(--no-think。gemma4・qwen3.5 では必須)", variable=self.no_think
                        ).grid(row=4, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(t, text="翻訳済みの行もやり直す(--overwrite。手で直した行は上書きされます)", variable=self.overwrite
                        ).grid(row=5, column=0, columnspan=3, sticky="w")
        ttk.Label(t, text="待ち時間(秒、空欄=600)").grid(row=6, column=0, sticky="w", pady=4)
        ttk.Entry(t, textvariable=self.timeout, width=10).grid(row=6, column=1, sticky="w")
        ttk.Label(t, text="num_ctx(空欄=4096)").grid(row=7, column=0, sticky="w", pady=4)
        ttk.Entry(t, textvariable=self.num_ctx, width=10).grid(row=7, column=1, sticky="w")
        self._run_button(t, 8, "翻訳する", self._run_translate)
        t.columnconfigure(1, weight=1)

        self._build_profile_tab(self.tab_profile)

    def _build_profile_tab(self, p):
        """③ 本の設定: 既存の設定を読み込んで直す、または新しく作る。PDFを調べた結果はログ欄に出る。"""
        tk, ttk = self.tk, self.ttk
        self.editing_name = ""  # 読み込んだ設定の名前(新規なら空)。別の名前で保存するときだけ上書きを確かめる
        self.profile_vars: dict = {}
        self.profile_texts: dict = {}

        top = ttk.Frame(p)
        top.grid(row=0, column=0, columnspan=2, sticky="we")
        ttk.Label(top, text="設定").pack(side="left")
        self.chosen_profile = tk.StringVar()
        self.profile_box = ttk.Combobox(top, textvariable=self.chosen_profile, values=installed_profile_names(),
                                        state="readonly", width=30)
        self.profile_box.pack(side="left", padx=4)
        ttk.Button(top, text="読み込む", command=self._load_profile).pack(side="left")
        ttk.Button(top, text="新しく作る", command=self._new_profile).pack(side="left", padx=4)

        basic = ttk.Frame(p)
        basic.grid(row=1, column=0, columnspan=2, sticky="we", pady=(8, 0))
        reading = ttk.LabelFrame(p, text="PDFの読み取り(「PDFを調べる」の結果を見て合わせる)", padding=6)
        reading.grid(row=2, column=0, sticky="nswe", padx=(0, 4), pady=4)
        translation = ttk.LabelFrame(p, text="翻訳", padding=6)
        translation.grid(row=2, column=1, sticky="nswe", pady=4)
        frames = {BASIC: basic, READING: reading, TRANSLATION: translation}
        rows = {BASIC: 0, READING: 0, TRANSLATION: 0}
        for field in FIELDS:
            frame, row = frames[field.group], rows[field.group]
            rows[field.group] += 1
            if field.kind == FLAG:
                var = tk.BooleanVar(value=False)
                ttk.Checkbutton(frame, text=field.label, variable=var).grid(row=row, column=0, columnspan=2, sticky="w")
                self.profile_vars[field.key] = var
                continue
            ttk.Label(frame, text=field.label).grid(row=row, column=0, sticky="nw", pady=2)
            if field.kind == LINES:
                text = tk.Text(frame, height=3, width=28, wrap="none")
                text.grid(row=row, column=1, sticky="we")
                self.profile_texts[field.key] = text
            else:
                var = tk.StringVar()
                ttk.Entry(frame, textvariable=var, width=28).grid(row=row, column=1, sticky="we")
                self.profile_vars[field.key] = var
            if field.key == "glossary_path":
                ttk.Button(frame, text="選ぶ…", command=self._pick_glossary).grid(row=row, column=2, padx=(4, 0))
        for frame in frames.values():
            frame.columnconfigure(1, weight=1)

        bottom = ttk.Frame(p)
        bottom.grid(row=3, column=0, columnspan=2, sticky="we", pady=(4, 0))
        self.inspect_pdf = tk.StringVar()
        ttk.Label(bottom, text="調べるPDF").pack(side="left")
        ttk.Entry(bottom, textvariable=self.inspect_pdf).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(bottom, text="選ぶ…", command=self._pick_inspect_pdf).pack(side="left")
        inspect = ttk.Button(bottom, text="PDFを調べる", command=self._run_inspect)
        inspect.pack(side="left", padx=4)
        self.run_buttons.append(inspect)
        ttk.Button(bottom, text="保存", command=self._save_profile).pack(side="left")
        p.columnconfigure(0, weight=1)
        p.columnconfigure(1, weight=1)
        self._show_profile_fields(blank_fields())

    def _build_log_area(self):
        tk, ttk = self.tk, self.ttk
        bar = ttk.Frame(self.root)
        bar.pack(fill="x", padx=8)
        self.progress = ttk.Progressbar(bar, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True)
        self.stop_button = ttk.Button(bar, text="停止", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=(8, 0))
        self.status = tk.StringVar(value="待機中")
        ttk.Label(self.root, textvariable=self.status).pack(anchor="w", padx=8)
        frame = ttk.Frame(self.root)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        self.log = tk.Text(frame, height=14, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

    def _file_row(self, parent, row, label, var, command, save=False):
        ttk = self.ttk
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="we")
        ttk.Button(parent, text="選ぶ…", command=command).grid(row=row, column=2, padx=(4, 0))

    def _run_button(self, parent, row, text, command):
        button = self.ttk.Button(parent, text=text, command=command)
        button.grid(row=row, column=0, columnspan=3, sticky="we", pady=(10, 0))
        self.run_buttons.append(button)

    # ---- 本の設定 ----
    def _show_profile_fields(self, fields: dict):
        for key, value in fields.items():
            if key in self.profile_texts:
                widget = self.profile_texts[key]
                widget.delete("1.0", "end")
                widget.insert("1.0", value)
            else:
                self.profile_vars[key].set(value)

    def _read_profile_fields(self) -> dict:
        fields = {key: var.get() for key, var in self.profile_vars.items()}
        for key, widget in self.profile_texts.items():
            fields[key] = widget.get("1.0", "end")
        return fields

    def _load_profile(self):
        name = self.chosen_profile.get()
        if not name:
            self.messagebox.showinfo("設定", "読み込む設定を選んでください。")
            return
        from pdf2rows.profile import ProfileError
        try:
            profile = load_profile_by_name(name)
        except ProfileError as e:
            self.messagebox.showwarning("読み込めません", str(e))
            return
        self.editing_name = profile.name
        self._show_profile_fields(profile_to_fields(profile, own_profiles_dir()))
        self.status.set(f"設定「{profile.name}」を読み込みました")

    def _new_profile(self):
        self.editing_name = ""
        self.chosen_profile.set("")
        self._show_profile_fields(blank_fields())
        self.status.set("新しい設定: 名前とタイトルを入れ、PDFを調べて値を合わせてから保存します")

    def _save_profile(self):
        fields = self._read_profile_fields()
        directory = own_profiles_dir()
        try:
            try:
                # 読み込んだ設定を同じ名前で保存するときは、確かめずに上書きする
                path = save_fields(fields, directory, overwrite=fields["name"].strip() == self.editing_name != "")
            except FileExistsError as e:
                if not self.messagebox.askyesno("確認", f"{e.args[0]} は既にあります。上書きしますか?"):
                    return
                path = save_fields(fields, directory, overwrite=True)
        except FormError as e:
            self.messagebox.showwarning("入力を確かめてください", str(e))
            return
        self.editing_name = path.stem
        names = installed_profile_names()
        self.profile_box.configure(values=names)
        self.extract_profile_box.configure(values=names)
        self.chosen_profile.set(path.stem)
        self._append(f"設定を保存しました: {path}")
        self.status.set(f"設定「{path.stem}」を保存しました")

    def _run_inspect(self):
        try:
            args = build_inspect_args(self.inspect_pdf.get())
        except FormError as e:
            self.messagebox.showwarning("入力を確かめてください", str(e))
            return
        self._start(args)

    def _pick_glossary(self):
        folder = glossaries_dir()
        folder.mkdir(parents=True, exist_ok=True)  # まだ無ければ作ってから開く
        path = self.filedialog.askopenfilename(initialdir=str(folder), filetypes=[("テキスト", "*.txt")])
        if path:
            self.profile_vars["glossary_path"].set(path)

    def _pick_inspect_pdf(self):
        path = self.filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if path:
            self.inspect_pdf.set(path)

    # ---- ファイル選択 ----
    def _pick_pdf(self):
        path = self.filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if path:
            self.pdf.set(path)
            if not self.inspect_pdf.get():
                self.inspect_pdf.set(path)  # ③で調べるPDFにも入れておく

    def _pick_output(self):
        path = self.filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")])
        if path:
            self.output.set(path)

    def _pick_xlsx(self):
        path = self.filedialog.askopenfilename(filetypes=[("Excel", "*.xlsx")])
        if path:
            self.xlsx.set(path)

    # ---- 実行 ----
    def _run_extract(self):
        form = ExtractForm(self.pdf.get(), self.profile.get(), self.output.get())
        try:
            args = build_extract_args(form)
        except FormError as e:
            self.messagebox.showwarning("入力を確かめてください", str(e))
            return
        # 完了したら、できた表を②の入力欄に入れる(続けて翻訳できるように)
        produced = form.output.strip() or str(default_output_path(Path(form.pdf.strip())))
        self._start(args, after_success=lambda: self.xlsx.set(produced))

    def _run_translate(self):
        form = TranslateForm(self.xlsx.get(), self.model.get(), self.rows.get(), self.sheet.get(),
                             self.no_think.get(), self.overwrite.get(), self.timeout.get(), self.num_ctx.get())
        try:
            args = build_translate_args(form)
        except FormError as e:
            self.messagebox.showwarning("入力を確かめてください", str(e))
            return
        if form.overwrite and not self.messagebox.askyesno(
                "確認", "翻訳済みの行をやり直します。手で直した行も、自動翻訳で上書きされます。続けますか?"):
            return
        self._start(args)

    def _start(self, args, after_success=None):
        if self.job is not None and self.job.running:
            return
        self._set_running(True)
        self.progress.configure(value=0, maximum=1)
        self._append("> pdf2rows " + " ".join(args))
        self.after_success = after_success
        self.job = Job(python_command(args), self.lines.put)
        self.job.start()

    def _stop(self):
        if self.job is not None:
            self.job.stop()
            self.status.set("停止しています…")

    def _set_running(self, running: bool):
        self.busy = running
        for button in self.run_buttons:
            button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        self.status.set("実行中…" if running else "待機中")

    # ---- 出力の反映 ----
    def _append(self, line: str):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll(self):
        # 先に「終わったか」を調べてから出力を空にする(終わった後に届いた行を取りこぼさないため)
        finished = self.busy and self.job is not None and not self.job.running
        try:
            while True:
                line = self.lines.get_nowait()
                self._append(line)
                progress = parse_progress_line(line)
                if progress:
                    done, total = progress
                    self.progress.configure(maximum=total, value=done)
                    self.status.set(f"実行中… {done}/{total}")
        except queue.Empty:
            pass
        if finished:
            self._finished()
        self.root.after(POLL_MS, self._poll)

    def _finished(self):
        job = self.job
        self._set_running(False)
        if job.stopped:
            self._append("停止しました。翻訳なら、ここまでの結果は10行ごとに保存済みです。同じ設定でもう一度押すと、続きから再開します。")
        elif job.returncode == 0:
            self._append("終わりました。")
            if self.after_success:
                self.after_success()
        else:
            self._append(f"エラーで終わりました(コード {job.returncode})。上の表示を確かめてください。")


def _show_native_error(message: str) -> None:
    """Tkが使えないとき用の、Windows標準のメッセージ窓。Windows以外では何もしない。"""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, message, "pdf2rows", 0x10)
    except (ImportError, AttributeError, OSError):
        pass


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        message = ("tkinter が見つかりません。python.org の Python を入れ直し、"
                   "インストーラで「tcl/tk and IDLE」にチェックを入れてください。")
        print("エラー: " + message, file=sys.stderr)  # pythonw(コンソール無し)では出ないので、窓でも知らせる
        _show_native_error(message)
        return 1
    root = tk.Tk()
    App(root, tk, ttk, filedialog, messagebox)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
