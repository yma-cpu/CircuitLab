import io
import subprocess
import sys
import tempfile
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
        with patch("circuit_lab.runner.threading.Timer"):
            runner.stop()
        self.assertTrue(process.terminated)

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
