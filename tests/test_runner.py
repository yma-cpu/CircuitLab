import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from circuit_lab.runner import PythonRunner


class FakeProcess:
    def __init__(self):
        self.stdout = io.StringIO("hello\n")
        self.terminated = False

    def poll(self):
        return None if not self.terminated else 0

    def wait(self):
        return 0

    def terminate(self):
        self.terminated = True


class PythonRunnerTests(unittest.TestCase):
    def test_runs_a_real_python_file(self):
        runner = PythonRunner()
        path = Path(__file__).parent / "fixtures" / "emit.py"
        run_id = runner.start(path.resolve())
        self.assertEqual(
            runner.events.get(timeout=5), (run_id, "output", "Circuit Lab output\n"),
        )
        self.assertEqual(runner.events.get(timeout=5), (run_id, "done", 0))

    def test_starts_with_current_interpreter_and_collects_output(self):
        runner = PythonRunner()
        process = FakeProcess()
        with patch("circuit_lab.runner.subprocess.Popen", return_value=process) as popen:
            run_id = runner.start(Path("/example/demo.py"))
        self.assertEqual(popen.call_args.args[0][1:], ["-u", "/example/demo.py"])
        self.assertEqual(popen.call_args.kwargs["cwd"], "/example")
        self.assertEqual(runner.events.get(timeout=1), (run_id, "output", "hello\n"))
        self.assertEqual(runner.events.get(timeout=1), (run_id, "done", 0))

    def test_stops_running_process(self):
        runner = PythonRunner()
        process = FakeProcess()
        runner.process = process
        with patch.object(runner, "_signal_process", side_effect=lambda _process, _signal: process.terminate()), \
                patch("circuit_lab.runner.threading.Timer"):
            runner.stop()
        self.assertTrue(process.terminated)

    def test_stop_releases_child_that_inherits_output_pipe(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "parent.py"
            path.write_text(
                "import subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                "print(child.pid, flush=True)\n"
                "while True: time.sleep(1)\n", encoding="utf-8",
            )
            runner = PythonRunner()
            try:
                run_id = runner.start(path)
                self.assertEqual(runner.events.get(timeout=5)[0:2], (run_id, "output"))
                runner.stop()
                self.assertEqual(runner.events.get(timeout=5)[0:2], (run_id, "done"))
                self.assertFalse(runner._thread.is_alive())
            finally:
                runner.shutdown()

    def test_fast_output_is_bounded_and_done_is_retained(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "flood.py"
            path.write_text("for _ in range(2000): print('x' * 512)\n", encoding="utf-8")
            runner = PythonRunner()
            runner.start(path)
            runner._thread.join(timeout=8)
            self.assertFalse(runner._thread.is_alive())
            self.assertLessEqual(runner.events.qsize(), 256)
            self.assertGreater(runner.dropped_chunks, 0)
            last = None
            while not runner.events.empty():
                last = runner.events.get_nowait()
            self.assertEqual(last[1], "done")
            runner.shutdown()

    def test_stop_after_parent_exit_releases_inherited_output_pipe(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "short_parent.py"
            path.write_text(
                "import subprocess, sys\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                "print(child.pid, flush=True)\n", encoding="utf-8",
            )
            runner = PythonRunner()
            try:
                run_id = runner.start(path)
                self.assertEqual(runner.events.get(timeout=5)[0:2], (run_id, "output"))
                deadline = time.monotonic() + 3
                while runner.process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIsNotNone(runner.process.poll())
                runner.stop()
                self.assertEqual(runner.events.get(timeout=5)[0:2], (run_id, "done"))
            finally:
                runner.shutdown()

    def test_shutdown_releases_python_process_and_reader(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "loop.py"
            path.write_text("import time\nwhile True: time.sleep(1)\n", encoding="utf-8")
            runner = PythonRunner()
            runner.start(path)
            process = runner.process
            runner.shutdown()
            self.assertIsNotNone(process.poll())
            self.assertFalse(runner._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
