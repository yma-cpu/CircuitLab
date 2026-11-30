import queue
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from circuit_lab.app import CircuitLabApp
from circuit_lab.pi_targets import validate_target
from circuit_lab.pi_tools import PiToolRunner, parse_system_info, validate_gpio_pin
from circuit_lab.pi_tools_window import format_system_info


def collect(runner, request_id):
    events = []
    while True:
        event = runner.events.get(timeout=8)
        if event[0] == request_id:
            events.append(event)
            if event[1] == "done":
                return events


class PiToolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.ssh = self.root / "fake-ssh"
        self.ssh.write_text(
            f"#!{sys.executable}\n"
            "import os, shlex, sys\n"
            "args = shlex.split(sys.argv[-1])\n"
            f"os.environ['PYTHONPATH'] = {str(self.root)!r}\n"
            "os.execv(sys.executable, [sys.executable, *args[1:]])\n",
            encoding="utf-8",
        )
        self.ssh.chmod(0o700)
        self.target = validate_target("Pi", "pi.local", 22, "maker", "", "/home/maker/CircuitLab")

    def test_gpio_pin_validation_and_system_response(self):
        self.assertEqual(validate_gpio_pin(17), 17)
        for pin in (0, 1, 2, 3, 7, 11, 14, 15, 28, "17", True):
            with self.assertRaises(ValueError):
                validate_gpio_pin(pin)
        with self.assertRaises(ValueError):
            parse_system_info('{"hostname": "bad\\nname"}')
        with self.assertRaises(ValueError):
            parse_system_info("x" * 8193)
        with self.assertRaises(ValueError):
            parse_system_info('{"hostname":"pi","os":"Linux","arch":"arm64","python":"3.13","load_1":-1}')

    def test_system_info_is_on_demand_and_handles_missing_temperature(self):
        runner = PiToolRunner(str(self.ssh))
        events = collect(runner, runner.start(self.target, "system"))
        runner.shutdown()
        self.assertEqual(events[-1][2][0], "success")
        info = next(event[2] for event in events if event[1] == "system")
        self.assertIn("hostname", info)
        self.assertIn("CPU温度", format_system_info(info))
        self.assertIn("CPU負荷", format_system_info(info))
        self.assertFalse(runner.busy)
        self.assertIsNone(runner.process)

    def test_gpio_input_and_output_off_are_acknowledged(self):
        marker = self.root / "state.txt"
        (self.root / "gpiozero.py").write_text(
            "from pathlib import Path\n"
            f"MARKER = Path({str(marker)!r})\n"
            "class LED:\n"
            "    def __init__(self, pin): self.pin = pin\n"
            "    def on(self): MARKER.write_text('on')\n"
            "    def off(self): MARKER.write_text('off')\n"
            "    def close(self): pass\n"
            "class Button:\n"
            "    def __init__(self, pin, pull_up): self.is_pressed = True\n"
            "    def close(self): pass\n",
            encoding="utf-8",
        )
        runner = PiToolRunner(str(self.ssh))
        events = collect(runner, runner.start(self.target, "read", 27))
        self.assertIn((27, True), [event[2] for event in events if event[1] == "read"])
        self.assertEqual(events[-1][2][0], "success")
        request_id = runner.start(self.target, "on", 17)
        first = runner.events.get(timeout=8)
        self.assertEqual(first[:2], (request_id, "on"))
        self.assertEqual(marker.read_text(), "on")
        runner.stop()
        events = collect(runner, request_id)
        runner.shutdown()
        self.assertTrue(any(event[1] == "off" for event in events))
        self.assertEqual(events[-1][2][0], "off")
        self.assertEqual(marker.read_text(), "off")

    def test_missing_gpio_library_is_a_clear_failure(self):
        (self.root / "gpiozero.py").write_text("raise ImportError('missing')\n", encoding="utf-8")
        runner = PiToolRunner(str(self.ssh))
        events = collect(runner, runner.start(self.target, "on", 17))
        runner.shutdown()
        self.assertEqual(events[-1][2][0], "failed")
        self.assertIn("GPIO Zero", events[-1][2][1])

    def test_lost_ssh_after_on_is_not_reported_as_off(self):
        self.ssh.write_text(
            f"#!{sys.executable}\nimport json, sys\n"
            "print(json.dumps({'kind': 'on'}), flush=True)\n"
            "sys.exit(255)\n",
            encoding="utf-8",
        )
        runner = PiToolRunner(str(self.ssh))
        events = collect(runner, runner.start(self.target, "on", 17))
        runner.shutdown()
        self.assertTrue(any(event[1] == "on" for event in events))
        self.assertFalse(any(event[1] == "off" for event in events))
        self.assertEqual(events[-1][2][0], "unknown")


class PiToolUiTests(unittest.TestCase):
    def test_unknown_gpio_output_keeps_warning_and_blocks_off_success(self):
        events = queue.Queue()
        events.put((3, "on", 17))
        events.put((3, "done", ("unknown", "OFFを確認できません。")))
        fake = SimpleNamespace(
            pi_tool_runner=SimpleNamespace(events=events), pi_tool_request_id=3,
            pi_tool_operation="on", pi_tool_off_pending=True, pi_tool_close_pending=False,
            pi_tool_uncertain=False, pi_enabled=True, pi_switch_var=Mock(),
            pi_tools_window=Mock(), _write_console=Mock(), _set_pi_state=Mock(),
            target=Mock(), pi_choice=Mock(), run_button=Mock(), pi_switch=Mock(),
            pi_targets=["Pi"], _refresh_pi_manager=Mock(), disconnect_pi=Mock(),
        )
        CircuitLabApp._drain_pi_tool_events(fake)
        self.assertTrue(fake.pi_tool_uncertain)
        self.assertFalse(fake.pi_enabled)
        fake._set_pi_state.assert_called_with("error", "GPIO出力状態は不明。Pi側を確認してください")
        fake.disconnect_pi.assert_not_called()

    def test_connection_off_requests_gpio_stop_and_waits_for_result(self):
        fake = SimpleNamespace(
            pi_tool_runner=SimpleNamespace(busy=True, stop=Mock()),
            pi_tool_off_pending=False, pi_enabled=True, _set_pi_state=Mock(),
            pi_switch=Mock(),
        )
        with patch("circuit_lab.app.messagebox.askyesno", return_value=False):
            self.assertFalse(CircuitLabApp.disconnect_pi(fake))
        fake.pi_tool_runner.stop.assert_not_called()
        with patch("circuit_lab.app.messagebox.askyesno", return_value=True):
            self.assertTrue(CircuitLabApp.disconnect_pi(fake))
        self.assertTrue(fake.pi_tool_off_pending)
        fake.pi_tool_runner.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
