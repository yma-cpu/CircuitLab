"""Regressions for the compact device controls and panel state."""

import queue
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from circuit_lab.app import CircuitLabApp


class DeviceUiTests(unittest.TestCase):
    def test_pi_blink_timer_is_cancelled_when_check_finishes(self):
        fake = SimpleNamespace(
            _pi_blink_id=None, _pi_blink_visible=False, pi_state="off",
            pi_status=Mock(), pi_manager=None, after=Mock(return_value="timer"),
            after_cancel=Mock(), _draw_pi_led=Mock(), _hide_pi_tooltip=Mock(),
            _blink_pi_led=Mock(),
        )
        CircuitLabApp._set_pi_state(fake, "checking", "確認中")
        self.assertEqual(fake._pi_blink_id, "timer")
        fake.after.assert_called_once_with(650, fake._blink_pi_led)
        CircuitLabApp._set_pi_state(fake, "ready", "利用可能（持続接続なし）")
        fake.after_cancel.assert_called_once_with("timer")
        self.assertIsNone(fake._pi_blink_id)
        self.assertEqual(fake.pi_state, "ready")

    def test_target_change_does_not_disconnect_active_serial_monitor(self):
        fake = SimpleNamespace(
            mode="pi", _last_mode="arduino", active_run_id=None,
            serial_monitor=SimpleNamespace(busy=True), pi_request_id=None,
            target=Mock(), disconnect_serial=Mock(),
        )
        with patch("circuit_lab.app.messagebox.showinfo"):
            CircuitLabApp._on_target_changed(fake)
        fake.target.set.assert_called_once_with("Arduino")
        fake.disconnect_serial.assert_not_called()

    def test_opening_python_file_does_not_replace_active_arduino_session(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.py"
            path.write_text("print('hello')\n", encoding="utf-8")
            fake = SimpleNamespace(
                mode="arduino", active_run_mode=None, active_run_id=None,
                serial_upload_pending=False, serial_monitor=SimpleNamespace(busy=True),
                pi_request_id=None, path=None, _replace_text=Mock(), target=Mock(),
            )
            with patch("circuit_lab.app.messagebox.showinfo"):
                CircuitLabApp._open_path(fake, path, confirmed=True)
            self.assertIsNone(fake.path)
            fake.target.set.assert_not_called()
            fake._replace_text.assert_not_called()

    def test_pi_off_during_run_requires_confirmation_and_stop(self):
        fake = SimpleNamespace(
            active_run_mode="pi", remote_runner=Mock(), pi_off_pending=False,
            pi_enabled=True, _set_pi_state=Mock(), pi_switch=Mock(),
        )
        with patch("circuit_lab.app.messagebox.askyesno", return_value=False):
            self.assertFalse(CircuitLabApp.disconnect_pi(fake))
        fake.remote_runner.stop.assert_not_called()
        self.assertTrue(fake.pi_enabled)
        with patch("circuit_lab.app.messagebox.askyesno", return_value=True):
            self.assertTrue(CircuitLabApp.disconnect_pi(fake))
        fake.remote_runner.stop.assert_called_once()
        self.assertTrue(fake.pi_off_pending)
        self.assertFalse(fake.pi_enabled)

    def test_pi_off_waits_for_remote_result_before_releasing(self):
        events = queue.Queue()
        events.put((7, "done", ("stopped", -15, "停止を確認しました。")))
        fake = SimpleNamespace(
            remote_runner=SimpleNamespace(events=events, dropped_chunks=0),
            _remote_dropped_seen=0, active_run_id=7, active_run_mode="pi",
            remote_uncertain=False, pi_off_pending=True, pi_targets=["saved"],
            _write_console=Mock(), run_button=Mock(), stop_button=Mock(),
            target=Mock(), pi_choice=Mock(), pi_switch=Mock(),
            disconnect_pi=Mock(), _refresh_pi_manager=Mock(),
            _set_file_editing_enabled=Mock(),
        )
        CircuitLabApp._drain_remote_events(fake)
        fake.disconnect_pi.assert_called_once()
        self.assertFalse(fake.pi_off_pending)
        self.assertIsNone(fake.active_run_id)


if __name__ == "__main__":
    unittest.main()
