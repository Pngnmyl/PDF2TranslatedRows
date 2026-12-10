"""pdf2rows のコマンドを別プロセスで動かし、出力を1行ずつ受け取り、途中で止められるようにする。

別プロセスにする理由: 窓が固まらない。止めても翻訳は10行ごとに保存済みなので、同じ操作で続きから再開できる。
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable


def python_command(args: list[str]) -> list[str]:
    """`python -m pdf2rows <args>` を、いま動いているPython(= .venv)で実行する命令にする。"""
    return [console_python(), "-m", "pdf2rows", *args]


def console_python() -> str:
    """窓から起動すると pythonw.exe(コンソール無し)で動く。子プロセスは出力を受け取るため python.exe にする。"""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        console = exe.with_name("python.exe")
        if console.exists():
            return str(console)
    return sys.executable


class Job:
    def __init__(self, command: list[str], on_line: Callable[[str], None]):
        self.command = command
        self.on_line = on_line
        self.returncode: int | None = None
        self.stopped = False
        self._process: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}  # 日本語を確実に、すぐ受け取る
        try:
            self._process = subprocess.Popen(
                self.command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # Windowsで黒い窓を出さない
        except OSError as e:
            self.returncode = 1
            self.on_line(f"開始できません: {e}")
            return
        for line in self._process.stdout:
            self.on_line(line.rstrip("\r\n"))
        self.returncode = self._process.wait()

    def stop(self) -> None:
        """実行中のコマンドを止める。翻訳なら、ここまでの結果は保存済み。"""
        self.stopped = True
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()

    def wait(self, timeout: float | None = None) -> bool:
        """終わるまで待つ。終わっていれば True。"""
        if self._thread is not None:
            self._thread.join(timeout)
        return not self.running
