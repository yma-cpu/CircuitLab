import queue
import subprocess
import sys
import threading


class PythonRunner:
    def __init__(self):
        self.process = None
        self.events = queue.Queue()
        self.run_id = 0
        self._thread = None

    def start(self, path):
        if self.process is not None and self.process.poll() is None:
            raise RuntimeError("Python は実行中です。")
        self.process = subprocess.Popen(
            [sys.executable, "-u", str(path)],
            cwd=str(path.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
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
            for line in process.stdout:
                self.events.put((run_id, "output", line))
        self.events.put((run_id, "done", process.wait()))

    def stop(self):
        process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
        except ProcessLookupError:
            return
        timer = threading.Timer(1.0, self._kill_if_running, args=(process,))
        timer.daemon = True
        timer.start()

    @staticmethod
    def _kill_if_running(process):
        if process.poll() is None:
            try:
                process.kill()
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
                process.kill()
                process.wait()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
