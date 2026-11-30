import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from circuit_lab.app import CircuitLabApp
from circuit_lab.arduino_cli import BoardInfo, PortInfo
from circuit_lab.syntax import cpp_spans


class ArduinoModeTests(unittest.TestCase):
    def test_toolbar_switches_actions_without_opening_window(self):
        fake = SimpleNamespace(
            mode="arduino", run_button=Mock(), compile_button=Mock(),
            upload_button=Mock(), _update_target_label=Mock(), _refresh_highlight=Mock(),
            serial_monitor=SimpleNamespace(busy=False), active_run_id=None,
            pi_request_id=None,
            serial_connect_button=Mock(), stop_button=Mock(),
            pi_panel=Mock(), arduino_panel=Mock(),
            device_menu=Mock(), panel_windows={},
            run_code=Mock(), run_pi_code=Mock(),
        )
        CircuitLabApp._on_target_changed(fake)
        fake.run_button.pack_forget.assert_called_once()
        fake.compile_button.pack.assert_called_once()
        fake.upload_button.pack.assert_called_once()
        self.assertEqual(fake.stop_button.configure.call_args.kwargs["text"], "CLI処理停止")
        fake.mode = "python"
        CircuitLabApp._on_target_changed(fake)
        fake.compile_button.pack_forget.assert_called_once()
        fake.upload_button.pack_forget.assert_called_once()
        fake.run_button.pack.assert_called_once()
        self.assertEqual(fake.stop_button.configure.call_args.kwargs["text"], "停止")

    def test_stop_in_arduino_mode_explains_board_keeps_running(self):
        fake = SimpleNamespace(
            serial_upload_pending=False, active_run_mode="arduino",
            arduino_runner=Mock(), runner=Mock(), _write_console=Mock(), stop_button=Mock(),
        )
        CircuitLabApp.stop_code(fake)
        fake.arduino_runner.stop.assert_called_once()
        fake.runner.stop.assert_not_called()
        self.assertIn("Arduino上のプログラムは動作を続けます", fake._write_console.call_args.args[0])

    def test_target_label_shows_selected_board_and_port(self):
        board = BoardInfo("Arduino Uno", "arduino:avr:uno")
        port = PortInfo("/dev/ttyACM0", "/dev/ttyACM0", "serial", (board,))
        fake = SimpleNamespace(
            mode="arduino", _selected_board=lambda: board, _selected_port=lambda: port,
            target_label=Mock(), console_label=Mock(),
        )
        CircuitLabApp._update_target_label(fake)
        fake.target_label.configure.assert_called_once_with(
            text="実行先: Arduino Uno / /dev/ttyACM0",
        )

    def test_ino_open_selects_arduino_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "Blink.ino"
            path.write_text("void setup() {}\n", encoding="utf-8")
            fake = SimpleNamespace(
                active_run_mode=None, path=None, target=Mock(), mode="python",
                _on_target_changed=Mock(), _replace_text=Mock(),
            )
            CircuitLabApp._open_path(fake, path, confirmed=True)
            self.assertEqual(fake.path, path)
            fake.target.set.assert_called_once_with("Arduino")
            fake._replace_text.assert_called_once_with("void setup() {}\n")

    def test_save_as_ino_uses_matching_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            fake = SimpleNamespace(
                active_run_mode=None, mode="arduino", project=None, path=None,
                save_file=Mock(return_value=True), _refresh_highlight=Mock(),
            )
            selected = str(Path(temporary) / "Blink.ino")
            with patch("circuit_lab.app.filedialog.asksaveasfilename", return_value=selected) as dialog:
                with patch("circuit_lab.app.messagebox.askyesno", return_value=True):
                    self.assertTrue(CircuitLabApp.save_as(fake))
            self.assertEqual(fake.path, Path(temporary) / "Blink" / "Blink.ino")
            self.assertTrue(fake.path.parent.is_dir())
            self.assertEqual(dialog.call_args.kwargs["defaultextension"], ".ino")

    def test_python_run_refuses_arduino_mode_and_ino_file(self):
        fake = SimpleNamespace(mode="arduino")
        with patch("circuit_lab.app.messagebox.showinfo") as info:
            CircuitLabApp.run_code(fake)
        info.assert_called_once()
        fake = SimpleNamespace(mode="python", active_run_id=None, path=Path("Blink.ino"))
        with patch("circuit_lab.app.messagebox.showinfo") as info:
            CircuitLabApp.run_code(fake)
        info.assert_called_once()

    def test_arduino_run_refuses_python_file(self):
        fake = SimpleNamespace(
            mode="arduino", active_run_id=None, arduino_busy=False,
            path=Path("demo.py"), serial_upload_pending=False,
        )
        with patch("circuit_lab.app.messagebox.showinfo") as info:
            CircuitLabApp._start_arduino(fake, "compile")
        info.assert_called_once()

    def test_save_in_other_mode_asks_for_new_file(self):
        fake = SimpleNamespace(
            active_run_mode=None, path=Path("demo.py"), mode="arduino",
            save_as=Mock(return_value=True),
        )
        self.assertTrue(CircuitLabApp.save_file(fake))
        fake.save_as.assert_called_once()

    def test_cpp_highlighting_skips_keywords_in_strings_and_comments(self):
        spans = cpp_spans('#include <Arduino.h>\nvoid setup() { // if\n  int pin = 13;\n  char* s = "for"; /* while */\n}\n')
        self.assertIn(("preprocessor", (1, 0), (1, 20)), spans)
        self.assertIn(("keyword", (2, 0), (2, 4)), spans)
        self.assertIn(("keyword", (3, 2), (3, 5)), spans)
        self.assertIn(("comment", (2, 15), (2, 20)), spans)
        self.assertFalse(any(tag == "keyword" and start[0] == 4 and start[1] > 11 for tag, start, _ in spans))


if __name__ == "__main__":
    unittest.main()
