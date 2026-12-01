"""Run Arduino CLI commands without blocking Tkinter's event loop."""

import os
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

from circuit_lab.sketch import sketch_folder
from circuit_lab.bounded_events import put_bounded


class ArduinoRunner:
    def __init__(self, executable=None):
        self.executable = executable
        self.events = queue.Queue(maxsize=256)
        self.dropped_chunks = 0
        self.run_id = 0
        self.process = None
        self._busy = False
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def start_compile(self, path, fqbn):
        return self._start("compile", path, fqbn, None)

    def start_upload(self, path, fqbn, port):
        if not port:
            raise ValueError("書き込み先のポートを選択してください。")
        return self._start("upload", path, fqbn, port)

    def _start(self, action, path, fqbn, port):
        folder = sketch_folder(path)
        if not Path(path).is_file():
            raise ValueError("保存済みの .ino ファイルを選択してください。")
        if not fqbn:
            raise ValueError("ボード / FQBN を選択してください。")
        executable = self.executable or shutil.which("arduino-cli")
        if executable is None:
            raise RuntimeError("Arduino CLI が見つかりません。導入後、アプリを再起動してください。")
        with self._lock:
            if self._busy:
                raise RuntimeError("Arduino の処理が実行中です。")
            self._busy = True
            self._cancel = threading.Event()
            self.run_id += 1
            run_id = self.run_id
        self._thread = threading.Thread(
            target=self._run, args=(run_id, action, executable, folder, fqbn, port),
            daemon=True,
        )
        self._thread.start()
        return run_id

    def _run(self, run_id, action, executable, folder, fqbn, port):
        status = 1
        try:
            with tempfile.TemporaryDirectory(prefix="circuitlab-arduino-") as build_path:
                compile_args = [
                    executable, "compile", "--fqbn", fqbn, "--jobs", "1",
                    "--build-path", build_path, str(folder),
                ]
                self._emit((run_id, "stage", "コンパイル中"))
                status, missing_core = self._command(run_id, compile_args, folder)
                if self._cancel.is_set() and status == 0:
                    status = 1
                if status != 0:
                    if missing_core:
                        core = ":".join(fqbn.split(":", 2)[:2])
                        self._emit((
                            run_id, "output",
                            f"Arduino Core が未導入の可能性があります。"
                            f"端末で arduino-cli core install {core} を実行してください。\n",
                        ))
                elif action == "upload":
                    if self._cancel.is_set():
                        status = 1
                    else:
                        self._emit((run_id, "stage", "書き込み中"))
                        upload_args = [
                            executable, "upload", "--port", port, "--fqbn", fqbn,
                            "--build-path", build_path, str(folder),
                        ]
                        status, _ = self._command(run_id, upload_args, folder)
                        if self._cancel.is_set() and status == 0:
                            status = 1
        except OSError as error:
            status = 1
            self._emit((run_id, "output", f"Arduino CLI を実行できません: {error}\n"))
        finally:
            with self._lock:
                self.process = None
                self._busy = False
            self._emit((run_id, "done", status))

    def _emit(self, event):
        self.dropped_chunks += put_bounded(self.events, event)

    def _command(self, run_id, args, folder):
        if self._cancel.is_set():
            return 1, False
        process = subprocess.Popen(
            args, cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            start_new_session=True,
        )
        with self._lock:
            self.process = process
        if self._cancel.is_set():
            self._signal_process(process, signal.SIGTERM)
        saw_core = False
        saw_missing = False
        with process.stdout:
            while chunk := process.stdout.readline(4096):
                self._emit((run_id, "output", chunk))
                lowered = chunk.lower()
                saw_core = saw_core or "platform" in lowered or "core" in lowered
                saw_missing = saw_missing or any(
                    phrase in lowered for phrase in ("not installed", "not found", "missing")
                )
        status = process.wait()
        with self._lock:
            if self.process is process:
                self.process = None
        return status, saw_core and saw_missing

    def stop(self):
        self._cancel.set()
        with self._lock:
            process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            self._signal_process(process, signal.SIGTERM)
        except ProcessLookupError:
            return
        timer = threading.Timer(1.0, self._kill_if_running, args=(process,))
        timer.daemon = True
        timer.start()

    def shutdown(self, timeout=2.0):
        """Stop the CLI and wait for its worker before the app exits."""
        self.stop()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        if thread is not None and thread.is_alive():
            with self._lock:
                process = self.process
            if process is not None:
                self._kill_if_running(process)
            thread.join(timeout=timeout)

    @staticmethod
    def _signal_process(process, signum):
        os.killpg(process.pid, signum)

    @classmethod
    def _kill_if_running(cls, process):
        if process.poll() is None:
            try:
                cls._signal_process(process, signal.SIGKILL)
            except ProcessLookupError:
                pass
