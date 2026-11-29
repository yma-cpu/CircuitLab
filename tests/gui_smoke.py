"""Run explicitly on a desktop: python3.12 tests/gui_smoke.py"""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from circuit_lab.app import CircuitLabApp
from circuit_lab.panel_layout import default_panel_layout


def main():
    with patch("circuit_lab.app.load_settings", return_value={"theme": "dark", "last_project": None}) as load:
        with patch("circuit_lab.app.save_settings"):
            app = CircuitLabApp()
            try:
                app.update()
                app._write_console("console smoke\n")
                app._append_serial("serial smoke\n")
                assert [app.output_tabs.tab(tab, "text") for tab in app.output_tabs.tabs()] == [
                    "コンソール", "シリアルモニター",
                ]
                app.float_panel("console")
                app.float_panel("serial")
                app.update()
                assert len(app.panel_windows) == 2
                assert "console smoke" in app.console.get("1.0", "end")
                assert "serial smoke" in app.serial_text.get("1.0", "end")
                app.dock_panel("serial")
                app.dock_panel("console")
                assert [app.output_tabs.tab(tab, "text") for tab in app.output_tabs.tabs()] == [
                    "コンソール", "シリアルモニター",
                ]
                app.toggle_output_panel()
                app.toggle_output_panel()
                app.update()
                assert not app.panel_layout["collapsed"]
                assert len(app.panel_windows) == 0
            finally:
                app.destroy()
            panels = default_panel_layout()
            panels["collapsed"] = True
            for name in ("console", "serial"):
                panels[name]["floating"] = True
                panels[name]["geometry"] = "900x700+9000+9000"
            load.return_value = {"theme": "dark", "last_project": None, "panels": panels}
            restored = CircuitLabApp()
            try:
                restored.update()
                assert len(restored.panel_windows) == 2
                assert restored.panel_layout["collapsed"]
                for window in restored.panel_windows.values():
                    assert window.winfo_x() < restored.winfo_screenwidth()
                    assert window.winfo_y() < restored.winfo_screenheight()
                print("GUI smoke: OK")
            finally:
                restored.destroy()


if __name__ == "__main__":
    main()
