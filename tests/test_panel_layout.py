import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from circuit_lab.app import CircuitLabApp
from circuit_lab.panel_layout import (
    clamp_geometry, default_panel_layout, initial_main_size, normalize_panel_layout,
)
from circuit_lab.settings import load_settings, save_settings


class PanelSettingsTests(unittest.TestCase):
    def test_main_window_leaves_room_for_desktop_panels(self):
        self.assertEqual(initial_main_size(1024, 600), (1003, 500))
        self.assertEqual(initial_main_size(1366, 768), (1100, 640))
        self.assertEqual(initial_main_size(1440, 900), (1100, 720))

    def test_window_manager_overflow_is_corrected_once(self):
        fake = SimpleNamespace(
            winfo_screenheight=lambda: 600, winfo_rooty=lambda: 40,
            winfo_height=lambda: 600, winfo_width=lambda: 1003,
            winfo_x=lambda: 10, minsize=lambda: (800, 460),
            geometry=Mock(), after_idle=Mock(), _set_panel_height=Mock(),
        )
        CircuitLabApp._fit_main_window(fake)
        fake.geometry.assert_called_once_with("1003x536")
        fake.after_idle.assert_called_once_with(fake._set_panel_height)
        fake.geometry.reset_mock()
        fake.winfo_height = lambda: 500
        CircuitLabApp._fit_main_window(fake)
        fake.geometry.assert_not_called()

    def test_old_settings_remain_valid_and_new_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.json"
            save_settings({"theme": "dark", "last_project": None}, path)
            self.assertNotIn("panels", load_settings(path))
            panels = default_panel_layout()
            panels["console"].update({"floating": True, "font_size": 13})
            panels["sidebar_width"] = 275
            panels["collapsed"] = True
            panels["maximized"] = True
            save_settings({"theme": "light", "last_project": None, "panels": panels}, path)
            self.assertEqual(load_settings(path)["panels"], panels)

    def test_invalid_values_use_safe_defaults(self):
        panels = normalize_panel_layout({
            "height": -10, "collapsed": "yes",
            "console": {"font_size": 200, "geometry": "bad", "floating": 1},
            "serial": {"font_size": 16, "topmost": True},
        })
        self.assertEqual(panels["height"], 180)
        self.assertFalse(panels["collapsed"])
        self.assertFalse(panels["maximized"])
        self.assertEqual(panels["console"], default_panel_layout()["console"])
        self.assertEqual(panels["serial"]["font_size"], 16)
        self.assertTrue(panels["serial"]["topmost"])

    def test_old_full_width_panel_height_is_reset_for_compact_layout(self):
        old = {"height": 330, "collapsed": False, "console": {"font_size": 14}}
        panels = normalize_panel_layout(old)
        self.assertEqual(panels["height"], 180)
        self.assertEqual(panels["console"]["font_size"], 14)
        self.assertEqual(panels["layout_version"], 2)
        self.assertEqual(panels["sidebar_width"], 240)

    def test_saved_window_is_clamped_after_resolution_change(self):
        self.assertEqual(clamp_geometry("900x700+2000+900", 1024, 600), "900x600+124+0")
        self.assertEqual(clamp_geometry("640x360-100-100", 1024, 600), "640x360+0+0")
        self.assertEqual(clamp_geometry("bad", 1024, 600), "640x360+0+0")


class PanelTransitionTests(unittest.TestCase):
    def test_first_tabs_and_reverse_redocking_keep_order(self):
        class NotebookStub:
            def __init__(self):
                self.children = []

            def add(self, child, **_options):
                self.children.append(child)

            def tabs(self):
                return tuple(self.children)

            def insert(self, index, child):
                if child not in self.children:
                    raise IndexError("Slave index 0 out of bounds")
                self.children.remove(child)
                self.children.insert(index, child)

            def forget(self, child):
                self.children.remove(child)

        notebook = NotebookStub()
        fake = SimpleNamespace(
            output_tabs=notebook, panel_frames={}, panel_windows={},
            _build_console_panel=Mock(), _build_serial_tab=Mock(), console_auto_scroll=Mock(),
            clear_console_log=Mock(),
        )
        with patch("circuit_lab.app.ttk.Frame", side_effect=lambda *_a, **_k: Mock()):
            with patch("circuit_lab.app.ttk.Button", side_effect=lambda *_a, **_k: Mock()), \
                 patch("circuit_lab.app.ttk.Checkbutton", side_effect=lambda *_a, **_k: Mock()):
                CircuitLabApp._create_panel(fake, "console", notebook)
                CircuitLabApp._create_panel(fake, "serial", notebook)
                self.assertEqual(
                    notebook.tabs(), (fake.panel_frames["console"], fake.panel_frames["serial"]),
                )
                notebook.forget(fake.panel_frames["console"])
                notebook.forget(fake.panel_frames["serial"])
                CircuitLabApp._create_panel(fake, "serial", notebook)
                CircuitLabApp._create_panel(fake, "console", notebook)
        self.assertEqual(
            notebook.tabs(), (fake.panel_frames["console"], fake.panel_frames["serial"]),
        )

    def test_console_text_is_restored_once(self):
        old_text = Mock()
        old_text.get.return_value = "first\nsecond\n"
        old_text.yview.return_value = (0.25, 0.75)
        fake = SimpleNamespace(console=old_text, console_label=Mock())
        fake.console_label.cget.return_value = "コンソール（Arduino CLI）"
        snapshot = CircuitLabApp._panel_snapshot(fake, "console")
        self.assertEqual(snapshot["text"], "first\nsecond\n")
        new_text = Mock()
        fake.console = new_text
        fake._set_theme = Mock()
        fake.settings = {"theme": "dark"}
        CircuitLabApp._restore_panel_view(fake, "console", snapshot)
        new_text.insert.assert_called_once_with("1.0", "first\nsecond\n")
        new_text.yview_moveto.assert_called_once_with(0.25)

    def test_serial_controls_survive_recreation(self):
        fake = SimpleNamespace(
            serial_text=Mock(), baud_choice=Mock(), serial_ending=Mock(),
            serial_input=Mock(), serial_status=Mock(), serial_connect_button=Mock(),
            serial_disconnect_button=Mock(), serial_send_button=Mock(),
        )
        fake.serial_text.get.return_value = "[12:00] hello\n"
        fake.serial_text.yview.return_value = (0.5, 1.0)
        fake.baud_choice.get.return_value = "115200"
        fake.serial_ending.get.return_value = "CRLF"
        fake.serial_input.get.return_value = "pending"
        fake.serial_status.cget.return_value = "接続中"
        fake.serial_connect_button.cget.return_value = "disabled"
        fake.serial_disconnect_button.cget.return_value = "normal"
        fake.serial_send_button.cget.return_value = "normal"
        fake.baud_choice.cget.return_value = "disabled"
        snapshot = CircuitLabApp._panel_snapshot(fake, "serial")
        fake.serial_text = Mock()
        fake._set_theme = Mock()
        fake._draw_serial_led = Mock()
        fake.settings = {"theme": "dark"}
        CircuitLabApp._restore_panel_view(fake, "serial", snapshot)
        fake.serial_text.insert.assert_called_once_with("1.0", "[12:00] hello\n")
        fake.baud_choice.set.assert_called_once_with("115200")
        fake.serial_ending.set.assert_called_once_with("CRLF")
        fake.serial_input.insert.assert_called_once_with(0, "pending")
        fake.serial_send_button.configure.assert_called_once_with(state="normal")

    def test_float_and_dock_recreate_only_the_panel_view(self):
        old = Mock()
        window = Mock()
        fake = SimpleNamespace(
            panel_windows={}, panel_frames={"console": old}, output_tabs=Mock(),
            panel_layout={"console": {"floating": False, "geometry": "640x360+80+80"},
                          "collapsed": False},
            panel_topmost={"console": SimpleNamespace(get=lambda: False)},
            _panel_snapshot=Mock(return_value={"text": "kept\n", "scroll": 0.5}),
            _create_panel=Mock(), _restore_panel_view=Mock(), _save_panel_layout=Mock(),
            winfo_screenwidth=lambda: 1024, winfo_screenheight=lambda: 600,
            _schedule_geometry_save=Mock(), _remember_window_geometry=Mock(),
            _geometry_save_ids={}, serial_monitor=Mock(), runner=Mock(),
        )
        with patch("circuit_lab.app.tk.Toplevel", return_value=window):
            CircuitLabApp.float_panel(fake, "console")
        old.destroy.assert_called_once()
        self.assertTrue(fake.panel_layout["console"]["floating"])
        self.assertIs(fake.panel_windows["console"], window)
        fake._restore_panel_view.assert_called_with("console", {"text": "kept\n", "scroll": 0.5})
        new = Mock()
        fake.panel_frames["console"] = new
        CircuitLabApp.dock_panel(fake, "console")
        new.destroy.assert_not_called()
        window.destroy.assert_called_once()
        self.assertFalse(fake.panel_layout["console"]["floating"])
        fake.serial_monitor.disconnect.assert_not_called()

    def test_font_size_is_bounded_and_saved(self):
        font = Mock()
        fake = SimpleNamespace(
            panel_layout={"console": {"font_size": 24}},
            panel_fonts={"console": font}, _save_panel_layout=Mock(),
        )
        CircuitLabApp.change_panel_font(fake, "console", 1)
        self.assertEqual(fake.panel_layout["console"]["font_size"], 24)
        fake.panel_layout["console"]["font_size"] = 10
        CircuitLabApp.change_panel_font(fake, "console", -1)
        self.assertEqual(fake.panel_layout["console"]["font_size"], 9)
        font.configure.assert_called_with(size=9)

    def test_collapse_and_restore_remember_height(self):
        fake = SimpleNamespace(
            panel_layout={"collapsed": False, "height": 180},
            vertical_pane=Mock(), output_frame=Mock(), panel_toggle_button=Mock(),
            _remember_panel_height=Mock(), _set_panel_height=Mock(),
            _save_panel_layout=Mock(), after_idle=Mock(),
        )
        CircuitLabApp.toggle_output_panel(fake)
        self.assertTrue(fake.panel_layout["collapsed"])
        fake.vertical_pane.forget.assert_called_once_with(fake.output_frame)
        CircuitLabApp.toggle_output_panel(fake)
        self.assertFalse(fake.panel_layout["collapsed"])
        fake.vertical_pane.add.assert_called_once_with(fake.output_frame, weight=2)
        fake.after_idle.assert_called_once_with(fake._set_panel_height)


if __name__ == "__main__":
    unittest.main()
