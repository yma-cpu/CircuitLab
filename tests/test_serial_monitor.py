import json
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from circuit_lab.app import CircuitLabApp
from circuit_lab.arduino_cli import BoardInfo, PortInfo
from circuit_lab.serial_monitor import SerialMonitor, encode_message


def wait_for(monitor, session_id, kind):
    while True:
        event = monitor.events.get(timeout=4)
        if event[0] == session_id and event[1] == kind:
            return event[2]


def wait_for_text(monitor, session_id, expected):
    deadline = time.monotonic() + 4
    received = ""
    while expected not in received:
        event = monitor.events.get(timeout=max(0.01, deadline - time.monotonic()))
        if event[0] == session_id and event[1] == "data":
            received += event[2]
        if time.monotonic() >= deadline:
            raise AssertionError(f"受信できませんでした: {expected!r}")
    return received


class SerialMonitorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)

    def fake_cli(self, body):
        cli = self.folder / "fake-arduino-cli"
        cli.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys, time\n"
            f"open({str(self.folder / 'args.json')!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
            + body,
            encoding="utf-8",
        )
        cli.chmod(0o700)
        return str(cli)

    def test_line_endings_and_utf8(self):
        self.assertEqual(encode_message("あ", "なし"), "あ".encode("utf-8"))
        self.assertEqual(encode_message("A", "LF"), b"A\n")
        self.assertEqual(encode_message("A", "CR"), b"A\r")
        self.assertEqual(encode_message("A", "CRLF"), b"A\r\n")
        with self.assertRaises(ValueError):
            encode_message("A", "wrong")
        with self.assertRaisesRegex(ValueError, "4096"):
            SerialMonitor("arduino-cli").send("x" * 4096, "LF")

    def test_short_writes_send_the_entire_message(self):
        written = bytearray()

        def partial_write(data):
            count = min(2, len(data))
            written.extend(data[:count])
            return count

        process = SimpleNamespace(stdin=SimpleNamespace(write=partial_write))
        outgoing = queue.Queue()
        outgoing.put(b"hello\n")
        outgoing.put(None)
        monitor = SerialMonitor("arduino-cli")
        monitor._write_input(1, process, outgoing, threading.Event())
        self.assertEqual(bytes(written), b"hello\n")

    def test_bidirectional_flow_and_disconnect_with_fake_cli(self):
        cli = self.fake_cli(
            "print('ready', flush=True)\n"
            "data = os.read(0, 100)\n"
            f"open({str(self.folder / 'input.bin')!r}, 'wb').write(data)\n"
            "os.write(1, data)\n"
            "while True: time.sleep(1)\n"
        )
        monitor = SerialMonitor(cli)
        session = monitor.connect("/dev/ttyACM0", "arduino:avr:uno", 9600)
        self.assertEqual(wait_for(monitor, session, "connected"), "/dev/ttyACM0")
        self.assertIn("ready", wait_for_text(monitor, session, "ready"))
        monitor.send("hello", "LF")
        self.assertIn("hello\n", wait_for_text(monitor, session, "hello\n"))
        monitor.disconnect()
        status, expected = wait_for(monitor, session, "done")
        self.assertTrue(expected)
        self.assertFalse(monitor.busy)
        self.assertEqual((self.folder / "input.bin").read_bytes(), b"hello\n")
        args = json.loads((self.folder / "args.json").read_text())
        self.assertEqual(args[:4], ["monitor", "--port", "/dev/ttyACM0", "--fqbn"])
        self.assertIn("baudrate=9600", args)
        self.assertIn("--timestamp", args)
        self.assertIn("--raw", args)

    def test_unexpected_exit_is_reported(self):
        cli = self.fake_cli("print('device lost', flush=True)\nsys.exit(2)\n")
        monitor = SerialMonitor(cli)
        session = monitor.connect("/dev/ttyACM0", "arduino:avr:uno", 115200)
        status, expected = wait_for(monitor, session, "done")
        self.assertEqual(status, 2)
        self.assertFalse(expected)
        self.assertFalse(monitor.busy)

    def test_shutdown_releases_monitor_process_and_threads(self):
        cli = self.fake_cli("print('ready', flush=True)\nwhile True: time.sleep(1)\n")
        monitor = SerialMonitor(cli)
        session = monitor.connect("/dev/ttyACM0", "arduino:avr:uno", 9600)
        self.assertEqual(wait_for(monitor, session, "connected"), "/dev/ttyACM0")
        process = monitor.process
        monitor.shutdown()
        self.assertIsNotNone(process.poll())
        self.assertFalse(monitor._thread.is_alive())
        self.assertFalse(monitor._writer.is_alive())
        self.assertFalse(monitor.busy)

    def test_missing_executable_and_invalid_port(self):
        monitor = SerialMonitor(str(self.folder / "missing"))
        with self.assertRaises(ValueError):
            monitor.connect("", "arduino:avr:uno", 9600)
        with self.assertRaises(ValueError):
            monitor.connect("/dev/ttyACM0", "arduino:avr:uno", 9600, "network")
        session = monitor.connect("/dev/ttyACM0", "arduino:avr:uno", 9600)
        self.assertIn("開始できません", wait_for(monitor, session, "error"))
        self.assertEqual(wait_for(monitor, session, "done"), (1, False))
        with self.assertRaises(RuntimeError):
            monitor.send("hello", "LF")

    def test_event_queue_is_bounded_and_keeps_done(self):
        monitor = SerialMonitor("arduino-cli")
        for _ in range(1000):
            monitor._emit(1, "data", "x" * 1024)
        monitor._emit(1, "done", (0, False))
        self.assertLessEqual(monitor.events.qsize(), 256)
        self.assertGreater(monitor.dropped_chunks, 0)
        events = []
        while not monitor.events.empty():
            events.append(monitor.events.get_nowait())
        self.assertEqual(events[-1], (1, "done", (0, False)))


class SerialUiLogicTests(unittest.TestCase):
    def test_unexpected_disconnect_warns_and_refreshes_ports(self):
        monitor = SimpleNamespace(events=queue.Queue(), dropped_chunks=0, busy=False)
        monitor.events.put((3, "done", (2, False)))
        fake = SimpleNamespace(
            serial_monitor=monitor, serial_session_id=3, serial_closing=False,
            serial_upload_pending=False, serial_upload_cancelled=False,
            _serial_error_seen=False, _serial_dropped_seen=0,
            serial_connect_button=Mock(), serial_disconnect_button=Mock(),
            serial_send_button=Mock(), baud_choice=Mock(), arduino_refresh_button=Mock(),
            port_choice=Mock(), board_choice=Mock(), available_ports=(), available_boards=(),
            serial_status=Mock(), mode="arduino", active_run_id=None,
            active_run_mode=None, refresh_arduino=Mock(), _append_serial=Mock(),
            _set_serial_state=Mock(),
        )
        CircuitLabApp._drain_serial_events(fake)
        self.assertEqual(fake.serial_status.configure.call_args.kwargs["style"], "Warning.Console.TLabel")
        fake.refresh_arduino.assert_called_once()

    def test_upload_disconnects_before_starting_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "Blink" / "Blink.ino"
            path.parent.mkdir()
            path.write_text("void setup() {}", encoding="utf-8")
            board = BoardInfo("Arduino Uno", "arduino:avr:uno")
            port = PortInfo("/dev/ttyACM0", "/dev/ttyACM0", "serial", (board,))
            fake = SimpleNamespace(
                mode="arduino", active_run_id=None, serial_upload_pending=False,
                serial_upload_cancelled=False, arduino_busy=False, path=path, dirty=False,
                _selected_board=lambda: board, _selected_port=lambda: port,
                serial_monitor=SimpleNamespace(busy=True),
                arduino_runner=Mock(), _set_file_editing_enabled=Mock(),
                compile_button=Mock(), upload_button=Mock(), stop_button=Mock(),
                target=Mock(), serial_status=Mock(), disconnect_serial=Mock(),
            )
            self.assertTrue(CircuitLabApp._start_arduino(fake, "upload"))
            fake.disconnect_serial.assert_called_once()
            fake.arduino_runner.start_upload.assert_not_called()
            self.assertTrue(fake.serial_upload_pending)

    def test_upload_starts_only_after_monitor_done(self):
        monitor = SimpleNamespace(events=queue.Queue(), dropped_chunks=0, busy=False)
        monitor.events.put((1, "done", (-15, True)))
        fake = SimpleNamespace(
            serial_monitor=monitor, serial_session_id=1, serial_closing=True,
            serial_upload_pending=True, serial_upload_cancelled=False,
            _serial_error_seen=False, _serial_dropped_seen=0,
            serial_connect_button=Mock(), serial_disconnect_button=Mock(),
            serial_send_button=Mock(), baud_choice=Mock(), arduino_refresh_button=Mock(),
            port_choice=Mock(), board_choice=Mock(), available_ports=(), available_boards=(),
            serial_status=Mock(), mode="arduino", active_run_id=None,
            active_run_mode=None, _start_arduino=Mock(return_value=True),
            _set_serial_state=Mock(),
        )
        CircuitLabApp._drain_serial_events(fake)
        fake._start_arduino.assert_called_once_with("upload")
        self.assertFalse(fake.serial_upload_pending)

    def test_log_limit_and_auto_scroll_switch(self):
        fake = SimpleNamespace(
            serial_text=Mock(), serial_log_chars=0, serial_log_lines=0,
            serial_auto_scroll=SimpleNamespace(get=lambda: False),
        )
        fake.serial_text.get.return_value = "x" * 20_001
        CircuitLabApp._append_serial(fake, "x" * 110_000)
        CircuitLabApp._append_serial(fake, "y")
        self.assertEqual(fake.serial_log_chars, 80_000)
        fake.serial_text.delete.assert_called_once()
        fake.serial_text.see.assert_not_called()
        fake.serial_auto_scroll.get = lambda: True
        CircuitLabApp._append_serial(fake, "hello")
        fake.serial_text.see.assert_called_once_with("end")
        CircuitLabApp.clear_serial_log(fake)
        self.assertEqual(fake.serial_log_chars, 0)
        self.assertEqual(fake.serial_log_lines, 0)

    def test_many_short_lines_are_trimmed(self):
        fake = SimpleNamespace(
            serial_text=Mock(), serial_log_chars=0, serial_log_lines=0,
            serial_auto_scroll=SimpleNamespace(get=lambda: True),
        )
        fake.serial_text.get.return_value = "x\n" * 501
        CircuitLabApp._append_serial(fake, "x\n" * 2_001)
        self.assertEqual(fake.serial_log_lines, 1_500)
        fake.serial_text.delete.assert_called_once_with("1.0", "502.0")


if __name__ == "__main__":
    unittest.main()
