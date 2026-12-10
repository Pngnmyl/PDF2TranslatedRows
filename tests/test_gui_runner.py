"""別プロセスの実行と中断のテスト。本物のpdf2rowsではなく、短いPythonの命令で代用する。"""
import sys
import time

from pdf2rows.gui_runner import Job, python_command


def _run(code, tmp_path=None):
    lines = []
    job = Job([sys.executable, "-c", code], lines.append)
    job.start()
    job.wait(10)
    return job, lines


def test_collects_stdout_and_stderr_lines_and_exit_code():
    job, lines = _run("import sys; print('a'); print('b', file=sys.stderr); sys.exit(3)")
    assert sorted(lines) == ["a", "b"]
    assert job.returncode == 3


def test_japanese_output_is_decoded():
    job, lines = _run("print('完了 10 行')")
    assert lines == ["完了 10 行"]


def test_stop_ends_a_running_job():
    lines = []
    job = Job([sys.executable, "-c", "import time; print('go', flush=True); time.sleep(30)"], lines.append)
    job.start()
    deadline = time.time() + 10
    while not lines and time.time() < deadline:
        time.sleep(0.05)
    assert job.running
    job.stop()
    assert job.wait(10)
    assert not job.running
    assert job.stopped


def test_start_failure_is_reported_as_a_line():
    lines = []
    job = Job(["/no/such/program"], lines.append)
    job.start()
    job.wait(5)
    assert any("開始できません" in l for l in lines)
    assert job.returncode != 0


def test_python_command_runs_the_package():
    cmd = python_command(["profile", "list"])
    assert cmd[:3] == [sys.executable, "-m", "pdf2rows"] and cmd[3:] == ["profile", "list"]


def test_console_python_replaces_pythonw(tmp_path, monkeypatch):
    from pdf2rows import gui_runner
    (tmp_path / "python.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))
    assert gui_runner.console_python() == str(tmp_path / "python.exe")
    # python.exe が無いときは、そのまま使う
    (tmp_path / "python.exe").unlink()
    assert gui_runner.console_python() == str(tmp_path / "pythonw.exe")
