import queue
import os
import signal
import subprocess
import sys
import threading

from circuit_lab.bounded_events import put_bounded


class PythonRunner:
    def __init__(self):
        self.process = None
        self.events = queue.Queue(maxsize=256)
        self.dropped_chunks = 0
        self.run_id = 0
        self._thread = None
        self._stop_timer = None
        self._lock = threading.Lock()

    def start(self, path):
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("前のPython実行が終了していません。")
        if self.process is not None and self.process.poll() is None:
            raise RuntimeError("Python は実行中です。")
        self.process = subprocess.Popen(
            [sys.executable, "-u", str(path)],
            cwd=str(path.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            start_new_session=True,
        )
        self.run_id += 1
        run_id = self.run_id
        self._thread = threading.Thread(
            target=self._collect_output, args=(self.process, run_id), daemon=True,
        )
        self._thread.start()
        return run_id

    def _collect_output(self, process, run_id):
        with process.stdout:
            while chunk := process.stdout.readline(4096):
                self.dropped_chunks += put_bounded(self.events, (run_id, "output", chunk))
        code = process.wait()
        with self._lock:
            if self.process is process:
                self.process = None
            timer = self._stop_timer
            self._stop_timer = None
        if timer is not None:
            timer.cancel()
        self.dropped_chunks += put_bounded(self.events, (run_id, "done", code))

    def stop(self):
        process = self.process
        if process is None:
            return
        try:
            self._signal_process(process, signal.SIGTERM)
        except ProcessLookupError:
            return
        with self._lock:
            if self._stop_timer is None:
                timer = threading.Timer(1.0, self._kill_if_running, args=(process,))
                timer.daemon = True
                self._stop_timer = timer
                timer.start()

    @staticmethod
    def _signal_process(process, signum):
        os.killpg(process.pid, signum)

    @staticmethod
    def _kill_if_running(process):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def shutdown(self, timeout=2.0):
        """Finish the child process and output thread while the app exits."""
        self.stop()
        process = self.process
        if process is not None and process.poll() is None:
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._kill_if_running(process)
                process.wait()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            if self._thread.is_alive() and process is not None:
                self._kill_if_running(process)
                self._thread.join(timeout=timeout)
