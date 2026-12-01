import io
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from circuit_lab.arduino_runner import ArduinoRunner
from circuit_lab.sketch import file_mode, sketch_folder, sketch_save_path


class FakeProcess:
    def __init__(self, output="ok\n", status=0):
        self.stdout = io.StringIO(output)
        self.status = status
        self.pid = 123456

    def wait(self):
        return self.status

    def poll(self):
        return None


def collect(runner, run_id):
    events = []
    while True:
        item = runner.events.get(timeout=3)
        if item[0] == run_id:
            events.append(item)
        if item[:2] == (run_id, "done"):
            return events


class SketchTests(unittest.TestCase):
    def test_file_modes_and_matching_sketch_folder(self):
        self.assertEqual(file_mode("example.py"), "python")
        self.assertEqual(file_mode("Blink.ino"), "arduino")
        self.assertIsNone(file_mode("notes.txt"))
        self.assertEqual(sketch_folder("/work/Blink/Blink.ino"), Path("/work/Blink"))
        with self.assertRaisesRegex(ValueError, "フォルダ名"):
            sketch_folder("/work/Blink.ino")

    def test_arduino_save_path_never_adds_py(self):
        self.assertEqual(
            sketch_save_path("/work/Blink.ino"), Path("/work/Blink/Blink.ino"),
        )
        self.assertEqual(
            sketch_save_path("/work/Blink/Blink.ino"), Path("/work/Blink/Blink.ino"),
        )
        with self.assertRaises(ValueError):
            sketch_save_path("/work/Blink.ino.py")


class ArduinoRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "Blink" / "Blink.ino"
        self.path.parent.mkdir()
        self.path.write_text("void setup() {}\n", encoding="utf-8")

    def test_compile_uses_selected_fqbn_and_sketch_folder_without_shell(self):
        runner = ArduinoRunner("arduino-cli")
        with patch("circuit_lab.arduino_runner.subprocess.Popen", return_value=FakeProcess()) as popen:
            run_id = runner.start_compile(self.path, "arduino:avr:uno")
            events = collect(runner, run_id)
        args = popen.call_args.args[0]
        self.assertEqual(args[:5], ["arduino-cli", "compile", "--fqbn", "arduino:avr:uno", "--jobs"])
        self.assertEqual(args[-1], str(self.path.parent))
        self.assertEqual(popen.call_args.kwargs["cwd"], str(self.path.parent))
        self.assertNotIn("shell", popen.call_args.kwargs)
        self.assertEqual(events[-1], (run_id, "done", 0))

    def test_upload_compiles_fresh_then_uses_same_build_and_selected_port(self):
        runner = ArduinoRunner("arduino-cli")
        with patch("circuit_lab.arduino_runner.subprocess.Popen", side_effect=[FakeProcess(), FakeProcess()]) as popen:
            run_id = runner.start_upload(self.path, "arduino:avr:uno", "/dev/ttyACM0")
            events = collect(runner, run_id)
        compile_args = popen.call_args_list[0].args[0]
        upload_args = popen.call_args_list[1].args[0]
        self.assertEqual(compile_args[1], "compile")
        self.assertEqual(upload_args[:6], [
            "arduino-cli", "upload", "--port", "/dev/ttyACM0", "--fqbn", "arduino:avr:uno",
        ])
        self.assertEqual(
            compile_args[compile_args.index("--build-path") + 1],
            upload_args[upload_args.index("--build-path") + 1],
        )
        self.assertEqual(events[-1], (run_id, "done", 0))

    def test_compile_failure_prevents_upload_and_explains_missing_core(self):
        runner = ArduinoRunner("arduino-cli")
        failure = FakeProcess("Error: platform arduino:avr not installed\n", 1)
        with patch("circuit_lab.arduino_runner.subprocess.Popen", return_value=failure) as popen:
            run_id = runner.start_upload(self.path, "arduino:avr:uno", "/dev/ttyACM0")
            events = collect(runner, run_id)
        popen.assert_called_once()
        self.assertIn("arduino-cli core install arduino:avr", "".join(e[2] for e in events if e[1] == "output"))
        self.assertEqual(events[-1], (run_id, "done", 1))

    def test_upload_failure_reports_nonzero_exit(self):
        runner = ArduinoRunner("arduino-cli")
        with patch("circuit_lab.arduino_runner.subprocess.Popen", side_effect=[FakeProcess(), FakeProcess("port error\n", 2)]):
            run_id = runner.start_upload(self.path, "arduino:avr:uno", "/dev/ttyACM0")
            events = collect(runner, run_id)
        self.assertIn((run_id, "output", "port error\n"), events)
        self.assertEqual(events[-1], (run_id, "done", 2))

    def test_start_failure_and_invalid_path_do_not_start_process(self):
        runner = ArduinoRunner("arduino-cli")
        with self.assertRaisesRegex(ValueError, "フォルダ名"):
            runner.start_compile(self.path.parent.parent / "Blink.ino", "arduino:avr:uno")
        with patch("circuit_lab.arduino_runner.subprocess.Popen", side_effect=OSError("missing")):
            run_id = runner.start_compile(self.path, "arduino:avr:uno")
            events = collect(runner, run_id)
        self.assertEqual(events[-1], (run_id, "done", 1))
        self.assertTrue(any("missing" in str(e[2]) for e in events))

    def test_stop_prevents_upload_after_compile(self):
        gate = threading.Event()

        class SlowProcess(FakeProcess):
            def wait(self):
                gate.wait(3)
                return -15

        runner = ArduinoRunner("arduino-cli")
        started = threading.Event()

        def launch(*args, **kwargs):
            started.set()
            return SlowProcess()

        with patch("circuit_lab.arduino_runner.subprocess.Popen", side_effect=launch) as popen:
            with patch.object(runner, "_signal_process", side_effect=lambda *_: gate.set()):
                run_id = runner.start_upload(self.path, "arduino:avr:uno", "/dev/ttyACM0")
                self.assertTrue(started.wait(3))
                runner.stop()
                events = collect(runner, run_id)
        popen.assert_called_once()
        self.assertEqual(events[-1], (run_id, "done", -15))

    def test_real_subprocess_flow_with_a_local_fake_cli(self):
        cli = Path(self.temporary.name) / "fake-arduino-cli"
        log = Path(self.temporary.name) / "commands.txt"
        cli.write_text(
            f"#!{sys.executable}\n"
            "import pathlib, sys\n"
            f"log = pathlib.Path({str(log)!r})\n"
            "with log.open('a', encoding='utf-8') as output:\n"
            "    output.write(sys.argv[1] + '\\n')\n"
            "print(sys.argv[1] + ' complete', flush=True)\n",
            encoding="utf-8",
        )
        cli.chmod(0o700)
        runner = ArduinoRunner(str(cli))
        run_id = runner.start_upload(self.path, "arduino:avr:uno", "/dev/ttyACM0")
        events = collect(runner, run_id)
        self.assertEqual(log.read_text(encoding="utf-8"), "compile\nupload\n")
        self.assertEqual(events[-1], (run_id, "done", 0))

    def test_shutdown_releases_cli_worker_and_process(self):
        cli = Path(self.temporary.name) / "slow-arduino-cli"
        cli.write_text(
            f"#!{sys.executable}\nimport time\nprint('ready', flush=True)\n"
            "while True: time.sleep(1)\n", encoding="utf-8",
        )
        cli.chmod(0o700)
        runner = ArduinoRunner(str(cli))
        run_id = runner.start_compile(self.path, "arduino:avr:uno")
        self.assertEqual(runner.events.get(timeout=3), (run_id, "stage", "コンパイル中"))
        deadline = time.monotonic() + 3
        while runner.process is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNotNone(runner.process)
        process = runner.process
        runner.shutdown()
        self.assertIsNotNone(process.poll())
        self.assertFalse(runner._thread.is_alive())

    def test_output_flood_keeps_terminal_status(self):
        runner = ArduinoRunner("arduino-cli")
        for _ in range(1000):
            runner._emit((1, "output", "x" * 512))
        runner._emit((1, "done", 0))
        self.assertLessEqual(runner.events.qsize(), 256)
        self.assertGreater(runner.dropped_chunks, 0)
        last = None
        while not runner.events.empty():
            last = runner.events.get_nowait()
        self.assertEqual(last, (1, "done", 0))


if __name__ == "__main__":
    unittest.main()
