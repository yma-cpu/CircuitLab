"""Run explicitly on a desktop: python3.12 tests/gui_smoke.py"""

import sys
import queue
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from circuit_lab.app import CircuitLabApp
from circuit_lab.panel_layout import default_panel_layout
from circuit_lab.project_transfer_dialog import ProjectTransferDialog
from circuit_lab.pi_targets import validate_target
from circuit_lab.theme import THEMES
from circuit_lab.user_library_dialogs import ImportConflictDialog, ItemDialog
from circuit_lab.template_dialogs import ParameterDefinitionDialog, ParameterManager, TemplateValuesDialog


def main():
    with patch("circuit_lab.app.load_settings", return_value={"theme": "dark", "last_project": None}) as load:
        with patch("circuit_lab.app.save_settings"), tempfile.TemporaryDirectory() as library_root, \
             patch("circuit_lab.user_library.library_path", return_value=Path(library_root) / "user_library.json"):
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
                assert "デバイス" in [app.menus[0].entrycget(i, "label") for i in range(app.menus[0].index("end") + 1)]
                assert app.pi_panel.winfo_manager() == "pack"
                assert app.main_pane.panes()[0] == str(app.tree_frame)
                assert app.main_pane.panes()[1] == str(app.vertical_pane)
                assert 200 <= app.main_pane.sashpos(0) <= 250
                assert app.tree_frame.winfo_height() > app.output_frame.winfo_height()
                assert app.pi_panel.winfo_height() > 50
                with tempfile.TemporaryDirectory() as temporary:
                    project = Path(temporary)
                    (project / "main.py").write_text("print('ok')\n", encoding="utf-8")
                    (project / "data.txt").write_text("data", encoding="utf-8")
                    def accept_transfer():
                        dialog = next(child for child in app.winfo_children() if isinstance(child, ProjectTransferDialog))
                        assert len(dialog.list.selection()) == 1
                        dialog.list.selection_set("0", "1")
                        dialog._accept()
                    app.after(100, accept_transfer)
                    transfer = ProjectTransferDialog(app, project, Path("main.py"))
                    assert transfer.result is not None and len(transfer.result.files) == 2
                assert app.run_button.winfo_manager() == "pack"
                assert app.run_button.cget("text") == "Piで実行"
                assert "作業用Pi" in app.target_label.cget("text")
                app.manage_pi_targets()
                app.update()
                assert app.pi_manager["list"].size() == 1
                second = validate_target("予備Pi", "backup.local", 22, "maker", "", "/home/maker/CircuitLab")
                with patch("circuit_lab.app.PiTargetDialog", return_value=Mock(result=second)):
                    app.pi_manager["add"].invoke()
                assert app.pi_manager["list"].size() == 2
                edited = validate_target("更新済みPi", "backup.local", 22, "maker", "", "/home/maker/CircuitLab", target_id=second.id)
                with patch("circuit_lab.app.PiTargetDialog", return_value=Mock(result=edited)):
                    app.pi_manager["edit"].invoke()
                assert app.pi_targets[1].name == "更新済みPi"
                with patch("circuit_lab.app.messagebox.askyesno", return_value=True):
                    app.pi_manager["delete"].invoke()
                assert len(app.pi_targets) == 1
                app._close_pi_manager()
                probe = Mock(busy=False, events=queue.Queue())
                probe.start.return_value = 42
                app.pi_probe = probe
                app.pi_switch_var.set(True)
                app._toggle_pi_connection()
                assert app.pi_state == "checking" and app._pi_blink_id is not None
                probe.events.put((42, "verified", "接続確認に成功しました。", {
                    "hostname": "pi", "os": "Linux", "arch": "aarch64", "python": "3.12",
                    "user": "maker", "home": "/home/maker",
                }))
                app._drain_pi_events()
                assert app.pi_enabled and app.pi_state == "ready" and app._pi_blink_id is None
                app.open_pi_tools()
                app.update()
                assert app.pi_tools_window is not None
                assert str(app.pi_tools_window.on_button.cget("state")) == "normal"
                assert app.pi_tools_window.pin_position.cget("text") == "物理ピン11番"
                for theme in ("light", "cyberpunk", "dark"):
                    app._set_theme(theme, save=False)
                    assert app.pi_tools_window.cget("background") == THEMES[theme]["background"]
                app.close_pi_tools()
                app.pi_switch_var.set(False)
                app._toggle_pi_connection()
                assert not app.pi_enabled and app.pi_state == "off" and len(app.pi_targets) == 1
                probe.start.return_value = 43
                app.pi_switch_var.set(True)
                app._toggle_pi_connection()
                probe.events.put((43, "auth_failed", "公開鍵認証に失敗しました。", None))
                app._drain_pi_events()
                assert app.pi_state == "error" and not app.pi_enabled
                app.geometry("1003x500")
                app.update()
                app._set_panel_height()
                app.update()
                assert app.console.winfo_height() >= 7 * app.panel_fonts["console"].metrics("linespace")
                app.geometry("1024x600")
                app.update()
                app._set_panel_height()
                app.update()
                assert app.console.winfo_height() >= 7 * app.panel_fonts["console"].metrics("linespace")
                app.target.set("Arduino")
                app._on_target_changed()
                assert app.arduino_panel.winfo_manager() == "pack"
                app.open_assist()
                assist = app.assist_window
                assert assist is not None
                assist.geometry("850x500")
                app.update()
                assert assist.listbox.winfo_height() >= 180
                assert assist.preview.winfo_height() >= 100
                assert len(assist.items) >= 50
                assist.level_filter.set("中級")
                assist.refresh()
                assert assist.visible_items and all(item.level == "intermediate" for item in assist.visible_items)
                assert "件表示" in assist.status.cget("text")
                with patch("circuit_lab.assist_window.messagebox.showinfo") as guide:
                    assist.show_learning_guide()
                    assert "初級" in guide.call_args.args[1]
                assist.level_filter.set("すべての難易度")
                assist.refresh()
                assist.query.set("空のArduinoスケッチ")
                assert len(assist.visible_items) == 1
                app.editor.text.insert("1.0", "keep")
                app.editor.text.edit_modified(True)
                app._on_modified()
                with patch("circuit_lab.app.messagebox.askyesnocancel", return_value=None):
                    assist.insert_selected()
                assert app.editor.text.get("1.0", "end-1c") == "keep"
                with patch("circuit_lab.app.messagebox.askyesnocancel", return_value=False):
                    assist.insert_selected()
                assert app.editor.text.get("1.0", "end-1c").startswith("void setup()")
                assert app.dirty and app.path is None
                app._replace_text("")
                for theme in ("light", "dark", "cyberpunk"):
                    app._set_theme(theme, save=False)
                    assert assist.preview.cget("background") == THEMES[theme]["editor_background"]
                assist.close()
                assert app.assist_window is None
                app.output_tabs.select(app.panel_frames["serial"])
                app.update()
                app._set_panel_height()
                app.update()
                assert app.serial_text.winfo_height() >= 7 * app.panel_fonts["serial"].metrics("linespace")
                app.geometry("1003x500")
                app.update()
                app._set_panel_height()
                app.update()
                assert app.serial_text.winfo_height() >= 7 * app.panel_fonts["serial"].metrics("linespace")
                app.geometry("1366x768")
                app.update()
                app._set_panel_height()
                app.update()
                assert app.serial_text.winfo_height() >= 7 * app.panel_fonts["serial"].metrics("linespace")
                app.target.set("このPC（Python）")
                app._on_target_changed()
                assert app.mode == "python"
                app.open_assist()
                assist = app.assist_window
                assist.query.set("文字を表示")
                assert len(assist.visible_items) == 1
                assert assist.library_menu.entrycget("選択項目を編集...", "state") == "disabled"
                assist.clone_selected()
                assert assist.source_filter.get() == "マイライブラリ"
                assert len(assist.visible_items) == 1
                copied = assist.visible_items[0]
                assert copied.id.startswith("user:") and copied.source_id == "std:python_print"
                assist.toggle_favorite()
                assist.source_filter.set("お気に入り")
                assist.refresh()
                assert copied.id in [item.id for item in assist.visible_items]
                assist.source_filter.set("標準")
                assist.refresh()
                assert app.editor.text.bind("<Button-3>")
                app.editor.text.insert("1.0", "print('選択コード')\n")
                app.editor.text.tag_add("sel", "1.0", "1.end")
                with patch("tkinter.Menu.tk_popup"):
                    assert app._show_editor_context(Mock(x_root=10, y_root=10)) == "break"
                assert app._context_selection == "print('選択コード')"
                def accept_selected_code():
                    dialog = next(child for child in assist.winfo_children() if isinstance(child, ItemDialog))
                    dialog.name.set("選択から登録")
                    dialog.confirmed.set(True)
                    dialog._accept()
                app.after(100, accept_selected_code)
                app.register_selected_code()
                assert any(row["name"] == "選択から登録" for row in assist.user_library.data["items"])
                export_path = Path(library_root) / "export.json"
                assist.user_library.export_to(export_path)
                def accept_import_conflicts():
                    dialog = next(child for child in assist.winfo_children() if isinstance(child, ImportConflictDialog))
                    assert len(dialog.conflicts) == 2
                    dialog._duplicate_all()
                    dialog._accept()
                app.after(100, accept_import_conflicts)
                with patch("circuit_lab.assist_window.filedialog.askopenfilename", return_value=str(export_path)), \
                     patch("circuit_lab.assist_window.messagebox.askyesno", return_value=True):
                    assist.import_library()
                assert len(assist.user_library.data["items"]) == 4
                def accept_template_item():
                    dialog = next(child for child in assist.winfo_children() if isinstance(child, ItemDialog))
                    dialog.name.set("値を選ぶひな形")
                    dialog.kind.set("ひな形")
                    dialog.code.delete("1.0", "end")
                    dialog.code.insert("1.0", "print({{COUNT}})\n")
                    def accept_parameter_manager():
                        manager = next(child for child in dialog.winfo_children() if isinstance(child, ParameterManager))
                        def accept_definition():
                            definition = next(child for child in manager.winfo_children() if isinstance(child, ParameterDefinitionDialog))
                            definition.variables["name"].set("COUNT")
                            definition.variables["label"].set("回数")
                            definition.variables["default"].set("3")
                            definition.variables["min"].set("0")
                            definition.variables["max"].set("10")
                            definition._accept()
                        app.after(100, accept_definition)
                        manager._add()
                        assert len(manager.parameters) == 1
                        manager._accept()
                    app.after(100, accept_parameter_manager)
                    dialog._edit_parameters()
                    dialog.confirmed.set(True)
                    dialog._accept()
                app.after(100, accept_template_item)
                assist.create_item()
                assert assist._selected().name == "値を選ぶひな形"
                app._replace_text("")
                def accept_template_values():
                    dialog = next(child for child in assist.winfo_children() if isinstance(child, TemplateValuesDialog))
                    assert dialog.winfo_height() <= dialog.winfo_screenheight()
                    dialog.variables["COUNT"].set("20")
                    assert str(dialog.create_button.cget("state")) == "disabled"
                    dialog.variables["COUNT"].set("7")
                    assert "print(7)" in dialog.preview.get("1.0", "end")
                    dialog._accept()
                app.after(100, accept_template_values)
                with patch("circuit_lab.app.messagebox.askyesnocancel", return_value=False):
                    assist.insert_selected()
                assert app.editor.text.get("1.0", "end-1c") == "print(7)\n"
                app._replace_text("")
                assist.source_filter.set("標準")
                assist.query.set("文字を表示")
                assist.refresh()
                app.editor.text.insert("1.0", "before\n")
                app.editor.text.mark_set("insert", "2.0")
                assist.insert_selected()
                assert app.editor.text.get("2.0", "2.end") == "print('こんにちは')"
                app._replace_text("")
                assist.close()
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
                assert app.output_tabs.tab(app.panel_frames["serial"], "state") == "hidden"
                assert app.serial_status.cget("style") == "Connected.Console.TLabel"
                assert [app.output_tabs.tab(tab, "text") for tab in app.output_tabs.tabs()] == [
                    "コンソール", "シリアルモニター",
                ]
                app.toggle_output_panel()
                app.toggle_output_panel()
                app.update()
                assert not app.panel_layout["collapsed"]
                app.toggle_panel_maximized()
                app.update()
                assert app.panel_layout["maximized"]
                app.toggle_panel_maximized()
                app.reset_output_layout()
                app.update()
                assert 200 <= app.main_pane.sashpos(0) <= 250
                assert not app.panel_layout["maximized"]
                assert "console smoke" in app.console.get("1.0", "end")
                assert "serial smoke" in app.serial_text.get("1.0", "end")
                assert len(app.panel_windows) == 0
            finally:
                if app.winfo_exists():
                    with patch("circuit_lab.app.messagebox.askyesnocancel", return_value=False):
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
