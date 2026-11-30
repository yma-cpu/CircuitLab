"""Run explicitly on a desktop: python3.12 tests/gui_smoke.py"""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from circuit_lab.app import CircuitLabApp
from circuit_lab.panel_layout import default_panel_layout
from circuit_lab.pi_targets import validate_target
from circuit_lab.theme import THEMES


def main():
    with patch("circuit_lab.app.load_settings", return_value={"theme": "dark", "last_project": None}) as load:
        with patch("circuit_lab.app.save_settings"):
            app = CircuitLabApp()
            try:
                app.update()
                app.pi_targets.append(validate_target(
                    "作業用Pi", "pi.local", 22, "maker", "", "/home/maker/CircuitLab",
                ))
                app._update_pi_choices()
                app.target.set("Raspberry Pi")
                app._on_target_changed()
                app.update()
                assert app.mode == "pi"
                assert app.pi_panel.winfo_manager() == "pack"
                assert app.run_button.winfo_manager() == "pack"
                assert app.run_button.cget("text") == "Piで実行"
                assert "作業用Pi" in app.target_label.cget("text")
                app.target.set("Arduino")
                app._on_target_changed()
                assert app.arduino_panel.winfo_manager() == "pack"
                app.target.set("このPC（Python）")
                app._on_target_changed()
                assert app.mode == "python"
                assert app.run_button.winfo_manager() == "pack"
                assert app.run_button.cget("text") == "Python を実行"
                app._write_console("console smoke\n")
                app._append_serial("serial smoke\n")
                app.serial_status.configure(text="接続中: テスト", style="Connected.Console.TLabel")
                assert [app.output_tabs.tab(tab, "text") for tab in app.output_tabs.tabs()] == [
                    "コンソール", "シリアルモニター",
                ]
                app.float_panel("console")
                app.float_panel("serial")
                app.update()
                assert len(app.panel_windows) == 2
                for theme in ("light", "cyberpunk", "dark", "cyberpunk"):
                    app._set_theme(theme, save=False)
                    app.update()
                    colors = THEMES[theme]
                    assert app.editor.text.cget("background") == colors["editor_background"]
                    assert app.console.cget("background") == colors["console_background"]
                    assert app.serial_text.cget("background") == colors["console_background"]
                    for window in app.panel_windows.values():
                        assert window.cget("background") == colors["background"]
                assert "console smoke" in app.console.get("1.0", "end")
                assert "serial smoke" in app.serial_text.get("1.0", "end")
                assert app.serial_status.cget("style") == "Connected.Console.TLabel"
                app.dock_panel("serial")
                app.dock_panel("console")
                assert app.serial_status.cget("style") == "Connected.Console.TLabel"
                assert [app.output_tabs.tab(tab, "text") for tab in app.output_tabs.tabs()] == [
                    "コンソール", "シリアルモニター",
                ]
                app.toggle_output_panel()
                app.toggle_output_panel()
                app.update()
                assert not app.panel_layout["collapsed"]
                assert len(app.panel_windows) == 0
            finally:
                if app.winfo_exists():
                    app._close()
            panels = default_panel_layout()
            panels["collapsed"] = True
            for name in ("console", "serial"):
                panels[name]["floating"] = True
                panels[name]["geometry"] = "900x700+9000+9000"
            load.return_value = {"theme": "cyberpunk", "last_project": None, "panels": panels}
            restored = CircuitLabApp()
            try:
                restored.update()
                assert len(restored.panel_windows) == 2
                assert restored.panel_layout["collapsed"]
                assert restored.editor.text.cget("background") == THEMES["cyberpunk"]["editor_background"]
                for window in restored.panel_windows.values():
                    assert window.winfo_x() < restored.winfo_screenwidth()
                    assert window.winfo_y() < restored.winfo_screenheight()
                print("GUI smoke: OK")
            finally:
                if restored.winfo_exists():
                    restored._close()


if __name__ == "__main__":
    main()
