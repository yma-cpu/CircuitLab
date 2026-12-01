import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter import font as tkfont

from circuit_lab.arduino_cli import ArduinoCli, ArduinoCliError, ArduinoCliUnavailable
from circuit_lab.arduino_runner import ArduinoRunner
from circuit_lab.editor import CodeEditor
from circuit_lab.execution import ExecutionManager
from circuit_lab.project import Project, create_project
from circuit_lab.project_transfer_dialog import ProjectTransferDialog
from circuit_lab.remote_python import RemotePythonRunner
from circuit_lab.panel_layout import (
    clamp_geometry, default_panel_layout, initial_main_size, normalize_panel_layout,
)
from circuit_lab.pi_dialog import PiTargetDialog
from circuit_lab.pi_targets import targets_from_settings
from circuit_lab.pi_tools import PiToolRunner
from circuit_lab.pi_tools_window import PiToolsWindow, format_system_info
from circuit_lab.settings import load_settings, save_settings
from circuit_lab.serial_monitor import BAUD_RATES, SerialMonitor
from circuit_lab.sketch import file_mode, sketch_folder, sketch_save_path
from circuit_lab.ssh_probe import SshProbe
from circuit_lab.syntax import highlight_text
from circuit_lab.theme import THEMES, apply_theme


class CircuitLabApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.path = None
        self.dirty = False
        self.project = None
        self.settings = load_settings()
        self.pi_targets = targets_from_settings(self.settings.get("pi_targets", []))
        self.pi_probe = SshProbe()
        self.remote_runner = RemotePythonRunner()
        self.pi_tool_runner = PiToolRunner()
        self.pi_tool_request_id = None
        self.pi_tool_operation = None
        self.pi_tool_off_pending = False
        self.pi_tool_close_pending = False
        self.pi_tool_uncertain = False
        self.pi_tools_window = None
        self.assist_window = None
        self.user_library = None
        self.remote_uncertain = False
        self._remote_dropped_seen = 0
        self._runner_dropped_seen = 0
        self._arduino_dropped_seen = 0
        self.pi_request_id = None
        self.pi_cancel_requested = False
        self.pi_last_verified = None
        self.pi_enabled = False
        self.pi_off_pending = False
        self.pi_state = "off"
        self._pi_blink_id = None
        self._pi_blink_visible = True
        self.pi_manager = None
        self._manager_refreshing = False
        self._last_mode = "python"
        self.panel_layout = normalize_panel_layout(self.settings.get("panels"))
        self._restoring_layout = True
        self.panel_frames = {}
        self.panel_windows = {}
        self.panel_fonts = {}
        self._geometry_save_ids = {}
        fixed = tkfont.nametofont("TkFixedFont")
        for name in ("console", "serial"):
            self.panel_fonts[name] = tkfont.Font(
                family=fixed.actual("family"), size=self.panel_layout[name]["font_size"],
            )
        self.panel_topmost = {
            name: tk.BooleanVar(value=self.panel_layout[name]["topmost"])
            for name in ("console", "serial")
        }
        self.serial_auto_scroll = tk.BooleanVar(value=True)
        self.console_auto_scroll = tk.BooleanVar(value=True)
        self.serial_state = "off"
        self.runner = ExecutionManager()
        self.arduino_runner = ArduinoRunner()
        self.serial_monitor = SerialMonitor()
        self.arduino_cli = ArduinoCli()
        self.arduino_events = queue.Queue()
        self.arduino_busy = False
        self.available_ports = ()
        self.available_boards = ()
        self.active_run_id = None
        self.active_run_mode = None
        self.serial_session_id = None
        self.serial_closing = False
        self.serial_upload_pending = False
        self.serial_upload_cancelled = False
        self.serial_log_chars = 0
        self.serial_log_lines = 0
        self.console_log_chars = 0
        self.console_log_lines = 0
        self._serial_dropped_seen = 0
        self._serial_error_seen = False
        self._highlight_id = None
        self._loaded_directories = set()

        self.title("Circuit Lab - 無題")
        width, height = initial_main_size(self.winfo_screenwidth(), self.winfo_screenheight())
        self.geometry(f"{width}x{height}")
        self.minsize(min(800, width), min(460, height))
        self._build_menu()
        self._build_layout()
        self._on_target_changed()
        self._set_theme(self.settings["theme"], save=False)
        self.after_idle(self._restore_panel_layout)
        self.after(100, self._fit_main_window)
        if self.settings["last_project"]:
            try:
                self._set_project(self.settings["last_project"], save=False)
            except ValueError:
                pass
        self.editor.text.bind("<<Modified>>", self._on_modified)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(50, self._drain_runner_events)
        self.editor.text.focus_set()

    def _build_menu(self):
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="新規", command=self.new_file, accelerator="Ctrl+N")
        file_menu.add_command(label="開く...", command=self.open_file, accelerator="Ctrl+O")
        file_menu.add_command(label="保存", command=self.save_file, accelerator="Ctrl+S")
        file_menu.add_command(label="名前を付けて保存...", command=self.save_as)
        file_menu.add_separator()
        file_menu.add_command(label="終了", command=self._close)
        menu.add_cascade(label="ファイル", menu=file_menu)
        self.file_menu = file_menu
        project_menu = tk.Menu(menu, tearoff=False)
        project_menu.add_command(label="新規プロジェクト...", command=self.new_project)
        project_menu.add_command(label="フォルダを開く...", command=self.open_project)
        project_menu.add_command(label="プロジェクトを閉じる", command=self.close_project)
        project_menu.add_command(label="ツリーを更新", command=self.refresh_tree)
        project_menu.add_separator()
        project_menu.add_command(label="Piプロジェクトで実行...", command=self.run_pi_project)
        menu.add_cascade(label="プロジェクト", menu=project_menu)
        device_menu = tk.Menu(menu, tearoff=False)
        device_menu.add_command(label="デバイスを登録（Raspberry Pi）...", command=self.add_pi_target)
        device_menu.add_command(label="登録デバイスの管理...", command=self.manage_pi_targets)
        device_menu.add_separator()
        device_menu.add_command(label="Raspberry Pi関連設定...", command=self.manage_pi_targets)
        device_menu.add_command(label="GPIO / Pi情報...", command=self.open_pi_tools)
        device_menu.add_command(label="Pi初回接続の案内", command=self.show_pi_first_connection)
        device_menu.add_command(label="Arduino関連設定...", command=self.show_arduino_settings)
        device_menu.add_command(label="デバイスの再検出", command=self.redetect_devices)
        device_menu.add_command(label="接続診断", command=self.diagnose_device_connection)
        menu.add_cascade(label="デバイス", menu=device_menu)
        self.device_menu = device_menu
        assist_menu = tk.Menu(menu, tearoff=False)
        assist_menu.add_command(label="標準辞書を開く...", command=self.open_assist)
        menu.add_cascade(label="アシスト", menu=assist_menu)
        theme_menu = tk.Menu(menu, tearoff=False)
        self.theme_choice = tk.StringVar(value=self.settings["theme"])
        theme_menu.add_radiobutton(label="ライト", variable=self.theme_choice, value="light", command=self.change_theme)
        theme_menu.add_radiobutton(label="ダーク", variable=self.theme_choice, value="dark", command=self.change_theme)
        theme_menu.add_radiobutton(label="サイバーパンク", variable=self.theme_choice, value="cyberpunk", command=self.change_theme)
        theme_menu.add_separator()
        theme_menu.add_command(label="下部パネルを最大化・復元", command=self.toggle_panel_maximized)
        theme_menu.add_command(label="初期レイアウトに戻す", command=self.reset_output_layout)
        menu.add_cascade(label="表示", menu=theme_menu)
        self.menus = (menu, file_menu, project_menu, device_menu, assist_menu, theme_menu)
        self.config(menu=menu)
        for key, action in (("n", self.new_file), ("o", self.open_file), ("s", self.save_file)):
            self.bind_all(f"<Control-{key}>", self._shortcut(action))
            self.bind_all(f"<Command-{key}>", self._shortcut(action))

    @staticmethod
    def _shortcut(action):
        def handler(_event):
            action()
            return "break"
        return handler

    def _build_layout(self):
        header = ttk.Frame(self, style="Header.TFrame", padding=(8, 4))
        header.pack(fill="x")
        ttk.Label(header, text="Circuit Lab", style="Brand.TLabel").pack(side="left")
        self.target = ttk.Combobox(
            header, values=("このPC（Python）", "Arduino", "Raspberry Pi"), state="readonly", width=17,
        )
        self.target.current(0)
        self.target.pack(side="right", padx=(4, 0))
        self.target.bind("<<ComboboxSelected>>", self._on_target_changed)
        ttk.Label(header, text="対象機器:", style="Header.TLabel").pack(side="right")

        toolbar = ttk.Frame(self, style="Toolbar.TFrame", padding=(5, 3))
        toolbar.pack(fill="x")
        self.new_button = ttk.Button(toolbar, text="新規", command=self.new_file)
        self.new_button.pack(side="left", padx=2)
        self.open_button = ttk.Button(toolbar, text="開く", command=self.open_file)
        self.open_button.pack(side="left", padx=2)
        self.save_button = ttk.Button(toolbar, text="保存", command=self.save_file)
        self.save_button.pack(side="left", padx=2)
        self.assist_button = ttk.Button(toolbar, text="ASSIST", command=self.open_assist)
        self.assist_button.pack(side="left", padx=(6, 2))
        action_slot = ttk.Frame(toolbar, style="Toolbar.TFrame")
        action_slot.pack(side="left", padx=(10, 0))
        self.run_button = ttk.Button(action_slot, text="Python を実行", command=self.run_code)
        self.run_button.pack(side="left", padx=2)
        self.compile_button = ttk.Button(action_slot, text="コンパイル", command=self.compile_code)
        self.upload_button = ttk.Button(action_slot, text="書込", command=self.upload_code)
        self.stop_button = ttk.Button(toolbar, text="停止", command=self.stop_code, state="disabled")
        self.stop_button.pack(side="left", padx=2)
        self.panel_toggle_button = ttk.Button(
            toolbar, text="下部を隠す", command=self.toggle_output_panel,
        )
        self.panel_toggle_button.pack(side="left", padx=(8, 2))
        self.panel_max_button = ttk.Button(toolbar, text="下部を最大化", command=self.toggle_panel_maximized)
        self.panel_max_button.pack(side="left", padx=2)
        self.target_label = ttk.Label(toolbar, text="実行先: この PC", style="Toolbar.TLabel")
        self.target_label.pack(side="right", padx=5)

        self.main_pane = ttk.PanedWindow(self, orient="horizontal")
        self.main_pane.pack(fill="both", expand=True)
        self.main_pane.bind("<ButtonRelease-1>", self._remember_sidebar_width)
        self.tree_frame = ttk.Frame(self.main_pane, style="Sidebar.TFrame")
        self._build_arduino_panel()
        self._build_pi_panel()
        tree_header = ttk.Frame(self.tree_frame, style="Sidebar.TFrame")
        tree_header.pack(fill="x")
        self.project_label = ttk.Label(tree_header, text="プロジェクトなし", style="Sidebar.TLabel")
        self.project_label.pack(side="left", padx=5)
        ttk.Button(tree_header, text="更新", command=self.refresh_tree).pack(side="right")
        tree_body = ttk.Frame(self.tree_frame, style="Sidebar.TFrame")
        tree_body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_body, show="tree")
        self.tree.column("#0", width=200, minwidth=120)
        tree_scroll = ttk.Scrollbar(tree_body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tree_scroll.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewOpen>>", self._on_tree_open)
        self.tree.bind("<Double-1>", self._on_tree_double_click)
        self.main_pane.add(self.tree_frame, weight=0)
        self.vertical_pane = ttk.PanedWindow(self.main_pane, orient="vertical")
        self.vertical_pane.bind("<ButtonRelease-1>", self._remember_panel_height)
        self.editor = CodeEditor(self.vertical_pane)
        self.editor_context_menu = None
        self.editor.text.bind("<Button-3>", self._show_editor_context, add="+")
        self.editor.text.bind("<Control-Button-1>", self._show_editor_context, add="+")
        self._context_selection = ""
        self.vertical_pane.add(self.editor, weight=4)
        self.output_frame = ttk.Frame(self.vertical_pane, style="Console.TFrame")
        self.output_tabs = ttk.Notebook(self.output_frame)
        self.output_tabs.pack(fill="both", expand=True)
        self._create_panel("console", self.output_tabs)
        self._create_panel("serial", self.output_tabs)
        self.vertical_pane.add(self.output_frame, weight=2)
        self.main_pane.add(self.vertical_pane, weight=1)
        self.after_idle(self._set_sidebar_width)

    def _set_sidebar_width(self):
        if len(self.main_pane.panes()) == 2:
            maximum = max(180, self.main_pane.winfo_width() - 420)
            self.main_pane.sashpos(0, min(self.panel_layout["sidebar_width"], maximum))

    def _remember_sidebar_width(self, _event=None):
        if len(self.main_pane.panes()) == 2:
            width = self.main_pane.sashpos(0)
            if width >= 180:
                self.panel_layout["sidebar_width"] = min(450, width)
                self._save_panel_layout()

    def _create_panel(self, name, parent):
        frame = ttk.Frame(parent, style="Console.TFrame")
        self.panel_frames[name] = frame
        if parent is self.output_tabs:
            self.output_tabs.add(
                frame, text="コンソール" if name == "console" else "シリアルモニター",
            )
            if name == "console" and len(self.output_tabs.tabs()) > 1:
                self.output_tabs.insert(0, frame)
        else:
            frame.pack(fill="both", expand=True)
        heading = ttk.Frame(frame, style="Console.TFrame")
        heading.pack(fill="x")
        if name == "console":
            self._build_console_panel(frame, heading)
        else:
            self._build_serial_tab(frame, heading)
        ttk.Button(
            heading, text="格納" if name in self.panel_windows else "別ウィンドウ",
            command=lambda: self.dock_panel(name) if name in self.panel_windows else self.float_panel(name),
        ).pack(side="right", padx=2)
        ttk.Button(heading, text="A+", width=3, command=lambda: self.change_panel_font(name, 1)).pack(side="right")
        ttk.Button(heading, text="A-", width=3, command=lambda: self.change_panel_font(name, -1)).pack(side="right")
        if name == "console":
            ttk.Button(heading, text="ログ消去", command=self.clear_console_log).pack(side="right", padx=2)
            ttk.Checkbutton(heading, text="追従", variable=self.console_auto_scroll).pack(side="right", padx=2)
        if name in self.panel_windows:
            ttk.Checkbutton(
                heading, text="常に手前", variable=self.panel_topmost[name],
                command=lambda: self.change_topmost(name),
            ).pack(side="right", padx=4)
        return frame

    def _build_console_panel(self, parent, heading):
        self.console_label = ttk.Label(
            heading, text="コンソール（この PC で実行）", style="Console.TLabel",
        )
        self.console_label.pack(side="left", padx=5)
        body = ttk.Frame(parent, style="Console.TFrame")
        body.pack(fill="both", expand=True)
        self.console = tk.Text(body, height=10, wrap="word", state="disabled", font=self.panel_fonts["console"])
        console_scroll = ttk.Scrollbar(body, orient="vertical", command=self.console.yview)
        self.console.configure(yscrollcommand=console_scroll.set)
        self.console.pack(side="left", fill="both", expand=True)
        console_scroll.pack(side="right", fill="y")

    def _build_serial_tab(self, parent, heading):
        settings = ttk.Frame(parent, style="Console.TFrame", padding=(4, 2))
        settings.pack(fill="x")
        ttk.Label(settings, text="通信速度", style="Console.TLabel").pack(side="left")
        self.baud_choice = ttk.Combobox(
            settings, values=BAUD_RATES, width=8, state="readonly",
        )
        self.baud_choice.set("9600")
        self.baud_choice.pack(side="left", padx=(4, 8))
        self.serial_connect_button = ttk.Button(
            settings, text="ON", command=self.connect_serial, state="disabled", width=4,
        )
        self.serial_connect_button.pack(side="left", padx=2)
        self.serial_disconnect_button = ttk.Button(
            settings, text="OFF", command=self.disconnect_serial, state="disabled", width=4,
        )
        self.serial_disconnect_button.pack(side="left", padx=2)
        self.serial_led = ttk.Label(settings, text="●", style="Off.ConsoleLed.TLabel")
        self.serial_led.pack(side="left", padx=(5, 0))
        self.serial_status = ttk.Label(settings, text="未接続", style="Console.TLabel")
        self.serial_status.pack(side="left", padx=8)
        ttk.Checkbutton(
            settings, text="追従", variable=self.serial_auto_scroll,
        ).pack(side="right", padx=2)
        ttk.Button(settings, text="ログ消去", command=self.clear_serial_log).pack(side="right", padx=2)
        self._draw_serial_led()

        send_row = ttk.Frame(parent, style="Console.TFrame", padding=(4, 2))
        send_row.pack(side="bottom", fill="x")
        self.serial_input = ttk.Entry(send_row)
        self.serial_input.pack(side="left", fill="x", expand=True, padx=4)
        self.serial_input.bind("<Return>", self.send_serial)
        self.serial_ending = ttk.Combobox(
            send_row, values=("なし", "LF", "CR", "CRLF"), width=5, state="readonly",
        )
        self.serial_ending.set("LF")
        self.serial_ending.pack(side="left", padx=2)
        self.serial_send_button = ttk.Button(
            send_row, text="送信", command=self.send_serial, state="disabled",
        )
        self.serial_send_button.pack(side="left", padx=2)

        output_frame = ttk.Frame(parent, style="Console.TFrame")
        output_frame.pack(fill="both", expand=True)
        self.serial_text = tk.Text(
            output_frame, height=10, wrap="word", state="disabled", font=self.panel_fonts["serial"],
        )
        serial_scroll = ttk.Scrollbar(output_frame, orient="vertical", command=self.serial_text.yview)
        self.serial_text.configure(yscrollcommand=serial_scroll.set)
        self.serial_text.pack(side="left", fill="both", expand=True)
        serial_scroll.pack(side="right", fill="y")

    def _panel_snapshot(self, name):
        widget = self.console if name == "console" else self.serial_text
        snapshot = {"text": widget.get("1.0", "end-1c"), "scroll": widget.yview()[0]}
        if name == "console":
            snapshot["label"] = self.console_label.cget("text")
        else:
            snapshot.update({
                "baud": self.baud_choice.get(), "ending": self.serial_ending.get(),
                "input": self.serial_input.get(), "status": self.serial_status.cget("text"),
                "status_style": self.serial_status.cget("style"),
                "connect_state": self.serial_connect_button.cget("state"),
                "disconnect_state": self.serial_disconnect_button.cget("state"),
                "send_state": self.serial_send_button.cget("state"),
                "baud_state": self.baud_choice.cget("state"),
            })
        return snapshot

    def _restore_panel_view(self, name, snapshot):
        widget = self.console if name == "console" else self.serial_text
        widget.configure(state="normal")
        widget.insert("1.0", snapshot["text"])
        widget.yview_moveto(snapshot["scroll"])
        widget.configure(state="disabled")
        if name == "console":
            self.console_label.configure(text=snapshot["label"])
        else:
            self.baud_choice.set(snapshot["baud"])
            self.serial_ending.set(snapshot["ending"])
            self.serial_input.insert(0, snapshot["input"])
            self.serial_status.configure(
                text=snapshot["status"], style=snapshot.get("status_style", "Console.TLabel"),
            )
            self.serial_connect_button.configure(state=snapshot["connect_state"])
            self.serial_disconnect_button.configure(state=snapshot["disconnect_state"])
            self.serial_send_button.configure(state=snapshot["send_state"])
            self.baud_choice.configure(state=snapshot["baud_state"])
            self._draw_serial_led()
        self._set_theme(self.settings["theme"], save=False)

    def _draw_serial_led(self):
        self.serial_led.configure(style=f"{self.serial_state.title()}.ConsoleLed.TLabel")

    def _set_serial_state(self, state):
        self.serial_state = state
        self._draw_serial_led()

    def float_panel(self, name):
        if name in self.panel_windows:
            self.panel_windows[name].lift()
            return
        snapshot = self._panel_snapshot(name)
        old = self.panel_frames[name]
        self.output_tabs.forget(old)
        old.destroy()
        window = tk.Toplevel(self)
        self.panel_windows[name] = window
        window.title("Circuit Lab - " + ("コンソール" if name == "console" else "シリアルモニター"))
        window.minsize(320, 200)
        window.geometry(clamp_geometry(
            self.panel_layout[name]["geometry"], self.winfo_screenwidth(), self.winfo_screenheight(),
        ))
        window.attributes("-topmost", self.panel_topmost[name].get())
        window.protocol("WM_DELETE_WINDOW", lambda: self.dock_panel(name))
        window.bind("<Configure>", lambda event: self._schedule_geometry_save(name) if event.widget is window else None)
        self._create_panel(name, window)
        self._restore_panel_view(name, snapshot)
        self.panel_layout[name]["floating"] = True
        self._save_panel_layout()

    def dock_panel(self, name):
        window = self.panel_windows.get(name)
        if window is None:
            return
        snapshot = self._panel_snapshot(name)
        self._remember_window_geometry(name)
        pending = self._geometry_save_ids.pop(name, None)
        if pending is not None:
            self.after_cancel(pending)
        self.panel_windows.pop(name)
        window.destroy()
        self._create_panel(name, self.output_tabs)
        self._restore_panel_view(name, snapshot)
        self.panel_layout[name]["floating"] = False
        if self.panel_layout["collapsed"]:
            self.toggle_output_panel()
        self.output_tabs.select(self.panel_frames[name])
        if name == "serial" and self.mode != "arduino":
            self.output_tabs.tab(self.panel_frames[name], state="hidden")
        self._save_panel_layout()

    def _schedule_geometry_save(self, name):
        pending = self._geometry_save_ids.get(name)
        if pending is not None:
            self.after_cancel(pending)
        self._geometry_save_ids[name] = self.after(500, lambda: self._remember_window_geometry(name))

    def _remember_window_geometry(self, name):
        self._geometry_save_ids.pop(name, None)
        window = self.panel_windows.get(name)
        if window is not None:
            self.panel_layout[name]["geometry"] = window.wm_geometry()
            self._save_panel_layout()

    def change_topmost(self, name):
        enabled = self.panel_topmost[name].get()
        self.panel_layout[name]["topmost"] = enabled
        window = self.panel_windows.get(name)
        if window is not None:
            window.attributes("-topmost", enabled)
        self._save_panel_layout()

    def change_panel_font(self, name, change):
        size = min(24, max(8, self.panel_layout[name]["font_size"] + change))
        self.panel_layout[name]["font_size"] = size
        self.panel_fonts[name].configure(size=size)
        self._save_panel_layout()

    def _remember_panel_height(self, _event=None):
        if not self.panel_layout["collapsed"] and not self.panel_layout.get("maximized") and len(self.vertical_pane.panes()) == 2:
            height = self.vertical_pane.winfo_height() - self.vertical_pane.sashpos(0)
            if height >= 100:
                self.panel_layout["height"] = height
                self._save_panel_layout()

    def _set_panel_height(self):
        if len(self.vertical_pane.panes()) == 2:
            full = self.vertical_pane.winfo_height()
            minimum = self._minimum_panel_height()
            height = full - 100 if self.panel_layout.get("maximized") else max(self.panel_layout["height"], minimum)
            height = min(height, max(100, full - 120))
            self.vertical_pane.sashpos(0, full - height)

    def _fit_main_window(self):
        """Correct a window manager placement that leaves the console off screen."""
        safe_bottom = self.winfo_screenheight() - max(16, self.winfo_screenheight() // 25)
        available = safe_bottom - self.winfo_rooty()
        if self.winfo_height() <= available:
            return
        minimum = self.minsize()[1]
        width = self.winfo_width()
        if available >= minimum:
            self.geometry(f"{width}x{available}")
        else:
            self.geometry(f"{width}x{minimum}+{max(0, self.winfo_x())}+0")
        self.after_idle(self._set_panel_height)

    def _minimum_panel_height(self):
        """Keep seven log lines visible in the compact default layout."""
        lines = max(self.panel_fonts[name].metrics("linespace") for name in ("console", "serial"))
        text_height = max(self.console.winfo_reqheight(), self.serial_text.winfo_reqheight())
        controls = max(0, self.output_frame.winfo_reqheight() - text_height)
        chrome = max(0, text_height - 10 * lines)
        return 7 * lines + controls + chrome + lines

    def toggle_panel_maximized(self):
        if self.panel_layout["collapsed"]:
            self.toggle_output_panel()
        if not self.panel_layout.get("maximized"):
            self._remember_panel_height()
        self.panel_layout["maximized"] = not self.panel_layout.get("maximized", False)
        self.panel_max_button.configure(
            text="下部を復元" if self.panel_layout["maximized"] else "下部を最大化",
        )
        self.after_idle(self._set_panel_height)
        self._save_panel_layout()

    def reset_output_layout(self):
        for name in tuple(self.panel_windows):
            self.dock_panel(name)
        if self.panel_layout["collapsed"]:
            self.toggle_output_panel()
        self.panel_layout = default_panel_layout()
        for name in ("console", "serial"):
            self.panel_fonts[name].configure(size=self.panel_layout[name]["font_size"])
            self.panel_topmost[name].set(False)
        self.serial_auto_scroll.set(True)
        self.console_auto_scroll.set(True)
        self.panel_max_button.configure(text="下部を最大化")
        self.after_idle(self._set_panel_height)
        self.after_idle(self._set_sidebar_width)
        self._save_panel_layout()

    def toggle_output_panel(self):
        if self.panel_layout["collapsed"]:
            self.vertical_pane.add(self.output_frame, weight=2)
            self.panel_layout["collapsed"] = False
            self.panel_toggle_button.configure(text="下部を隠す")
            self.after_idle(self._set_panel_height)
        else:
            self._remember_panel_height()
            self.vertical_pane.forget(self.output_frame)
            self.panel_layout["collapsed"] = True
            self.panel_toggle_button.configure(text="下部を表示")
        self._save_panel_layout()

    def _restore_panel_layout(self):
        self._set_panel_height()
        if self.panel_layout.get("maximized"):
            self.panel_max_button.configure(text="下部を復元")
        for name in ("console", "serial"):
            if self.panel_layout[name]["floating"]:
                self.float_panel(name)
        if self.panel_layout["collapsed"]:
            self.panel_layout["collapsed"] = False
            self.toggle_output_panel()
        self._restoring_layout = False

    def _show_panel(self, name):
        if name in self.panel_windows:
            window = self.panel_windows[name]
            window.deiconify()
            window.lift()
        else:
            if self.panel_layout["collapsed"]:
                self.toggle_output_panel()
            self.output_tabs.select(self.panel_frames[name])

    def _save_panel_layout(self):
        self.settings["panels"] = self.panel_layout
        if not self._restoring_layout:
            self._save_settings()

    def _build_arduino_panel(self):
        panel = ttk.Frame(self.tree_frame, style="Sidebar.TFrame", padding=(5, 4))
        self.arduino_panel = panel
        panel.pack(fill="x")
        heading = ttk.Frame(panel, style="Sidebar.TFrame")
        heading.pack(fill="x")
        ttk.Label(heading, text="Arduino 接続", style="Sidebar.TLabel").pack(side="left")
        self.arduino_refresh_button = ttk.Button(heading, text="更新", command=self.refresh_arduino)
        self.arduino_refresh_button.pack(side="right")
        self.arduino_status = ttk.Label(
            panel, text="更新を押して接続を確認", style="Sidebar.TLabel", wraplength=210,
        )
        self.arduino_status.pack(fill="x", pady=(3, 2))
        ttk.Label(panel, text="ポート", style="Sidebar.TLabel").pack(anchor="w")
        self.port_choice = ttk.Combobox(panel, state="disabled", width=22)
        self.port_choice.pack(fill="x", pady=(0, 3))
        self.port_choice.bind("<<ComboboxSelected>>", self._on_port_selected)
        ttk.Label(panel, text="ボード / FQBN", style="Sidebar.TLabel").pack(anchor="w")
        self.board_choice = ttk.Combobox(panel, state="disabled", width=22)
        self.board_choice.pack(fill="x")
        self.board_choice.bind("<<ComboboxSelected>>", self._update_target_label)

    def _build_pi_panel(self):
        panel = ttk.Frame(self.tree_frame, style="Sidebar.TFrame", padding=(5, 4))
        self.pi_panel = panel
        panel.pack(fill="x")
        ttk.Label(panel, text="Raspberry Pi 接続先", style="Sidebar.TLabel").pack(anchor="w")
        self.pi_choice = ttk.Combobox(panel, state="readonly", width=22)
        self.pi_choice.pack(fill="x", pady=3)
        self.pi_choice.bind("<<ComboboxSelected>>", self._on_pi_selected)
        row = ttk.Frame(panel, style="Sidebar.TFrame")
        row.pack(fill="x", pady=(2, 0))
        self.pi_led = ttk.Label(row, text="●", style="Off.SidebarLed.TLabel")
        self.pi_led.pack(side="left", padx=(0, 4))
        self.pi_led.bind("<Enter>", self._show_pi_tooltip)
        self.pi_led.bind("<Leave>", self._hide_pi_tooltip)
        self.pi_tooltip = None
        self.pi_switch_var = tk.BooleanVar(value=False)
        self.pi_switch = ttk.Checkbutton(
            row, text="接続 ON/OFF", variable=self.pi_switch_var, command=self._toggle_pi_connection,
            style="Sidebar.TCheckbutton",
        )
        self.pi_switch.pack(side="left")
        self.pi_status = ttk.Label(
            panel, text="OFF", style="Sidebar.TLabel", wraplength=210,
        )
        self.pi_status.pack(fill="x", pady=(2, 0))
        ttk.Button(panel, text="GPIO / Pi情報...", command=self.open_pi_tools).pack(anchor="w", pady=(4, 0))
        self._update_pi_choices()
        panel.pack_forget()

    def _show_pi_tooltip(self, _event=None):
        if self.pi_tooltip is not None:
            return
        tooltip = tk.Toplevel(self)
        tooltip.overrideredirect(True)
        tooltip.geometry(f"+{self.pi_led.winfo_rootx() + 18}+{self.pi_led.winfo_rooty() + 18}")
        ttk.Label(tooltip, text=self.pi_status.cget("text"), padding=5).pack()
        self.pi_tooltip = tooltip

    def _hide_pi_tooltip(self, _event=None):
        if self.pi_tooltip is not None:
            self.pi_tooltip.destroy()
            self.pi_tooltip = None

    def _set_pi_state(self, state, message):
        self._hide_pi_tooltip()
        if self._pi_blink_id is not None:
            self.after_cancel(self._pi_blink_id)
            self._pi_blink_id = None
        self.pi_state = state
        self.pi_status.configure(
            text=message,
            style="Connected.Sidebar.TLabel" if state == "ready" else
                  "Warning.Sidebar.TLabel" if state == "error" else "Sidebar.TLabel",
        )
        self._pi_blink_visible = True
        self._draw_pi_led()
        if self.pi_manager is not None:
            self.pi_manager["status"].configure(text=message)
        if state == "checking":
            self._pi_blink_id = self.after(650, self._blink_pi_led)
        if getattr(self, "pi_tools_window", None) is not None:
            self.pi_tools_window.update_controls()

    def _draw_pi_led(self):
        state = "off" if self.pi_state == "checking" and not self._pi_blink_visible else self.pi_state
        self.pi_led.configure(style=f"{state.title()}.SidebarLed.TLabel")

    def _blink_pi_led(self):
        self._pi_blink_id = None
        if self.pi_state != "checking":
            return
        self._pi_blink_visible = not self._pi_blink_visible
        self._draw_pi_led()
        self._pi_blink_id = self.after(650, self._blink_pi_led)

    def _toggle_pi_connection(self):
        if self.pi_switch_var.get():
            if not self.check_pi_target():
                self.pi_switch_var.set(False)
        elif not self.disconnect_pi():
            self.pi_switch_var.set(True)

    @property
    def mode(self):
        selected = self.target.get()
        return "arduino" if selected == "Arduino" else "pi" if selected == "Raspberry Pi" else "python"

    def _on_target_changed(self, _event=None):
        previous = getattr(self, "_last_mode", self.mode)
        if self.mode != previous and (
            self.active_run_id is not None or self.serial_monitor.busy or self.pi_request_id is not None
            or getattr(getattr(self, "pi_tool_runner", None), "busy", False)
        ):
            self.target.set({"python": "このPC（Python）", "arduino": "Arduino", "pi": "Raspberry Pi"}[previous])
            messagebox.showinfo("対象機器", "実行・通信・接続確認を終了してから切り替えてください。", parent=self)
            return
        self._last_mode = self.mode
        if self.mode == "arduino":
            self.pi_panel.pack_forget()
            self.arduino_panel.pack(fill="x")
        elif self.mode == "pi":
            self.arduino_panel.pack_forget()
            self.pi_panel.pack(fill="x")
        else:
            self.arduino_panel.pack_forget()
            self.pi_panel.pack_forget()
        if self.mode == "arduino":
            self.stop_button.configure(text="CLI処理停止")
            self.run_button.pack_forget()
            self.compile_button.pack(side="left", padx=2)
            self.upload_button.pack(side="left", padx=2)
            if not self.serial_monitor.busy and self.active_run_id is None:
                self.serial_connect_button.configure(state="normal")
        elif self.mode == "python":
            self.stop_button.configure(text="停止")
            self.compile_button.pack_forget()
            self.upload_button.pack_forget()
            self.run_button.configure(text="Python を実行", command=self.run_code)
            self.run_button.pack(side="left", padx=2)
            self.serial_connect_button.configure(state="disabled")
        else:
            self.run_button.configure(text="Piで実行", command=self.run_pi_code)
            self.run_button.pack(side="left", padx=2)
            self.compile_button.pack_forget()
            self.upload_button.pack_forget()
            self.stop_button.configure(text="Piの実行を停止", state="disabled")
            self.serial_connect_button.configure(state="disabled")
        self._update_target_label()
        self._refresh_highlight()
        self.device_menu.entryconfigure("接続診断", state="disabled" if self.mode == "python" else "normal")
        self.device_menu.entryconfigure("GPIO / Pi情報...", state="normal" if self.mode == "pi" else "disabled")
        if hasattr(self, "output_tabs") and "serial" not in self.panel_windows:
            self.output_tabs.tab(self.panel_frames["serial"], state="normal" if self.mode == "arduino" else "hidden")
        elif "serial" in self.panel_windows:
            if self.mode == "arduino":
                self.panel_windows["serial"].deiconify()
            else:
                self.panel_windows["serial"].withdraw()
        if getattr(self, "assist_window", None) is not None:
            self.assist_window.refresh()

    def _update_target_label(self, _event=None):
        if self.mode == "arduino":
            board = self._selected_board()
            port = self._selected_port()
            board_name = board.name if board else "機種未選択"
            port_name = port.address if port else "ポート未選択"
            self.target_label.configure(text=f"実行先: {board_name} / {port_name}")
            self.console_label.configure(text="コンソール（Arduino CLI）")
        elif self.mode == "pi":
            target = self._selected_pi_target()
            name = target.name if target else "未選択"
            self.target_label.configure(text=f"接続先: {name}")
            self.console_label.configure(text="コンソール（Raspberry Pi）")
        else:
            self.target_label.configure(text="実行先: この PC")
            self.console_label.configure(text="コンソール（この PC で実行）")

    def _selected_port(self):
        index = self.port_choice.current()
        return self.available_ports[index] if 0 <= index < len(self.available_ports) else None

    def _selected_board(self):
        index = self.board_choice.current()
        return self.available_boards[index] if 0 <= index < len(self.available_boards) else None

    def _selected_pi_target(self):
        index = self.pi_choice.current()
        return self.pi_targets[index] if 0 <= index < len(self.pi_targets) else None

    def _update_pi_choices(self, selected_id=None):
        self.pi_choice.configure(values=[target.name for target in self.pi_targets])
        index = next((
            index for index, target in enumerate(self.pi_targets) if target.id == selected_id
        ), 0 if self.pi_targets else -1)
        if index >= 0:
            self.pi_choice.current(index)
        else:
            self.pi_choice.set("")
        self.pi_switch.configure(state="normal" if self.pi_targets else "disabled")
        if hasattr(self, "console_label"):
            self._on_pi_selected()
        self._refresh_pi_manager()

    def _on_pi_selected(self, _event=None):
        if self.pi_request_id is not None or self.active_run_id is not None or getattr(getattr(self, "pi_tool_runner", None), "busy", False):
            return
        self.pi_enabled = False
        self.pi_last_verified = None
        self.pi_switch_var.set(False)
        self._set_pi_state("off", "OFF（接続確認前）")
        self._update_target_label()

    def _refresh_pi_manager(self):
        manager = self.pi_manager
        if manager is None:
            return
        listing = manager["list"]
        self._manager_refreshing = True
        listing.delete(0, tk.END)
        for target in self.pi_targets:
            listing.insert(tk.END, f"{target.name}  —  {target.host}")
        index = self.pi_choice.current()
        if 0 <= index < len(self.pi_targets):
            listing.selection_set(index)
        self._manager_refreshing = False
        busy = self.pi_request_id is not None or self.active_run_id is not None or self.pi_tool_runner.busy
        manager["edit"].configure(state="normal" if self.pi_targets and not busy else "disabled")
        manager["delete"].configure(state="normal" if self.pi_targets and not busy else "disabled")
        manager["check"].configure(state="normal" if self.pi_targets and not busy else "disabled")
        manager["add"].configure(state="disabled" if busy else "normal")
        manager["status"].configure(text=self.pi_status.cget("text"))

    def _select_manager_target(self, _event=None):
        if self.pi_manager is None or self._manager_refreshing or self.pi_request_id is not None or self.active_run_id is not None:
            return
        selected = self.pi_manager["list"].curselection()
        if selected and selected[0] != self.pi_choice.current():
            self.pi_choice.current(selected[0])
            self._on_pi_selected()

    def manage_pi_targets(self):
        if self.pi_manager is not None:
            self.pi_manager["window"].lift()
            return
        window = tk.Toplevel(self)
        window.title("登録デバイスの管理")
        window.geometry("460x330")
        window.minsize(340, 240)
        body = ttk.Frame(window, padding=8)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="登録済み Raspberry Pi", style="TLabel").pack(anchor="w")
        listing = tk.Listbox(body, height=8, exportselection=False)
        listing.pack(fill="both", expand=True, pady=5)
        listing.bind("<<ListboxSelect>>", self._select_manager_target)
        status = ttk.Label(body, text="", wraplength=420)
        status.pack(fill="x")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(6, 0))
        add = ttk.Button(row, text="登録", command=self.add_pi_target)
        edit = ttk.Button(row, text="編集", command=self.edit_pi_target)
        delete = ttk.Button(row, text="削除", command=self.delete_pi_target)
        check = ttk.Button(row, text="接続確認", command=self.diagnose_pi_connection)
        for button in (add, edit, delete, check):
            button.pack(side="left", padx=2)
        ttk.Button(row, text="閉じる", command=lambda: self._close_pi_manager()).pack(side="right")
        self.pi_manager = {"window": window, "list": listing, "status": status,
                           "add": add, "edit": edit, "delete": delete, "check": check}
        window.protocol("WM_DELETE_WINDOW", self._close_pi_manager)
        self._theme_pi_manager()
        self._refresh_pi_manager()

    def _theme_pi_manager(self):
        if self.pi_manager is None:
            return
        colors = THEMES[self.settings["theme"]]
        self.pi_manager["window"].configure(background=colors["background"])
        self.pi_manager["list"].configure(
            background=colors["sidebar_background"], foreground=colors["foreground"],
            selectbackground=colors["accent"],
            selectforeground=colors["background"] if self.settings["theme"] == "cyberpunk"
                             else colors["foreground"],
        )

    def _close_pi_manager(self):
        if self.pi_manager is not None:
            self.pi_manager["window"].destroy()
            self.pi_manager = None

    def show_arduino_settings(self):
        if self.active_run_id is not None or self.pi_request_id is not None:
            return
        self.target.set("Arduino")
        self._on_target_changed()
        self.port_choice.focus_set()

    def redetect_devices(self):
        if self.active_run_id is not None or self.serial_monitor.busy or self.pi_request_id is not None:
            return
        if self.mode == "pi":
            self.diagnose_pi_connection()
        else:
            self.show_arduino_settings()
            self.refresh_arduino()

    def diagnose_pi_connection(self):
        if self._selected_pi_target() is None:
            self.manage_pi_targets()
            return
        if self.mode != "pi":
            self.target.set("Raspberry Pi")
            self._on_target_changed()
        self.check_pi_target()

    def diagnose_device_connection(self):
        if self.mode == "arduino":
            self.refresh_arduino()
        elif self.mode == "pi":
            self.diagnose_pi_connection()

    def _save_pi_targets(self):
        self.settings["pi_targets"] = [target.to_dict() for target in self.pi_targets]
        self._save_settings()

    def add_pi_target(self):
        if self.pi_request_id is not None or self.active_run_id is not None or self.pi_tool_runner.busy:
            return
        target = PiTargetDialog(self).result
        if target is None:
            return
        self.pi_targets.append(target)
        self._update_pi_choices(target.id)
        self._save_pi_targets()

    def edit_pi_target(self):
        old = self._selected_pi_target()
        if old is None or self.pi_probe.busy or self.active_run_id is not None or self.pi_tool_runner.busy:
            return
        target = PiTargetDialog(self, old).result
        if target is None:
            return
        index = self.pi_targets.index(old)
        self.pi_targets[index] = target
        self._update_pi_choices(target.id)
        self._save_pi_targets()

    def delete_pi_target(self):
        target = self._selected_pi_target()
        if target is None or self.pi_probe.busy or self.active_run_id is not None or self.pi_tool_runner.busy:
            return
        if not messagebox.askyesno("接続先の削除", f"{target.name} を登録一覧から削除しますか？", parent=self):
            return
        self.pi_targets.remove(target)
        self._update_pi_choices()
        self._save_pi_targets()

    def show_pi_first_connection(self):
        messagebox.showinfo(
            "初回接続の案内",
            "最初にRaspberry Pi側でSSHを有効にし、公開鍵を登録してください。"
            "Pi側でホスト鍵の指紋を確認し、手元の端末からSSHで一度接続します。"
            "表示された指紋がPi側と一致した場合だけ登録してください。"
            "Circuit Labはホスト鍵検証を無効にしません。詳しくはREADMEを参照してください。",
            parent=self,
        )

    def check_pi_target(self):
        target = self._selected_pi_target()
        if self.mode != "pi" or target is None or self.pi_probe.busy or self.active_run_id is not None or self.pi_tool_runner.busy:
            return False
        try:
            self.pi_request_id = self.pi_probe.start(target)
        except (RuntimeError, ValueError) as error:
            self.pi_enabled = False
            self.pi_switch_var.set(False)
            self._set_pi_state("error", str(error))
            return False
        self.pi_enabled = False
        self.pi_last_verified = None
        self.pi_cancel_requested = False
        self.pi_switch_var.set(True)
        self._set_pi_state("checking", "SSH接続を確認中...")
        self.pi_choice.configure(state="disabled")
        self.target.configure(state="disabled")
        self._refresh_pi_manager()
        return True

    def disconnect_pi(self):
        if getattr(getattr(self, "pi_tool_runner", None), "busy", False):
            if not messagebox.askyesno(
                "Pi操作中", "GPIO出力または情報取得を終了し、Piからの確認を待って接続をOFFにしますか？"
                "通信切断時はGPIO出力の状態を確認できません。", parent=self,
            ):
                return False
            self.pi_tool_off_pending = True
            self.pi_enabled = False
            self.pi_tool_runner.stop()
            self._set_pi_state("checking", "Pi操作の終了確認中...")
            self.pi_switch.configure(state="disabled")
            return True
        if self.active_run_mode == "pi":
            if not messagebox.askyesno(
                "Piで実行中", "Piのプログラムへ停止を要求し、終了結果を待ってから接続利用を解除しますか？"
                "通信が切れた場合は停止を確認できません。", parent=self,
            ):
                return False
            self.pi_off_pending = True
            self.pi_enabled = False
            self.remote_runner.stop()
            self._set_pi_state("checking", "停止確認中（SSH接続は維持していません）")
            self.pi_switch.configure(state="disabled")
            return True
        if self.pi_request_id is not None:
            self.pi_cancel_requested = True
            self.pi_probe.cancel()
            self.pi_enabled = False
            self._set_pi_state("checking", "接続確認を中断中...")
            return True
        self.pi_enabled = False
        self.pi_last_verified = None
        self.pi_switch_var.set(False)
        self._set_pi_state("off", "OFF（登録情報は保持）")
        return True

    def _drain_pi_events(self):
        try:
            while True:
                request_id, kind, message, info = self.pi_probe.events.get_nowait()
                if request_id != self.pi_request_id:
                    continue
                if self.pi_cancel_requested:
                    kind, message, info = "cancelled", "接続確認を中断しました。", None
                self.pi_cancel_requested = False
                self.pi_request_id = None
                self.target.configure(state="readonly")
                self.pi_choice.configure(state="readonly")
                self.pi_last_verified = info if kind == "verified" else None
                self.pi_enabled = info is not None and kind == "verified"
                self.pi_switch_var.set(self.pi_enabled)
                if info:
                    self._set_pi_state("ready", "利用可能（最終確認済み・持続接続なし）")
                    self._write_console(
                        "[Raspberry Pi] 接続確認に成功しました（接続は維持していません）。\n"
                        + "\n".join(f"{label}: {info[key]}" for label, key in (
                            ("ホスト名", "hostname"), ("OS", "os"), ("CPU", "arch"),
                            ("Python", "python"), ("ログインユーザー", "user"),
                            ("ホームディレクトリ", "home"),
                        )) + "\n"
                    )
                else:
                    self._set_pi_state("off" if kind == "cancelled" else "error", message)
                    self._write_console(f"[Raspberry Pi] {message}\n")
                self._refresh_pi_manager()
        except queue.Empty:
            pass

    def open_pi_tools(self):
        if self.mode != "pi":
            return
        if self.pi_tools_window is not None:
            self.pi_tools_window.lift()
            return
        self.pi_tools_window = PiToolsWindow(self)

    def start_pi_tool(self, operation, pin=None):
        target = self._selected_pi_target()
        if (self.mode != "pi" or target is None or not self.pi_enabled
                or self.active_run_id is not None or self.pi_probe.busy or self.pi_tool_runner.busy):
            return
        if operation == "on" and self.pi_tool_uncertain:
            if not messagebox.askyesno(
                "GPIOの状態を確認", "前回のGPIO出力OFFを確認できませんでした。"
                "Pi側と回路の状態を確認しましたか？", parent=self,
            ):
                return
            self.pi_tool_uncertain = False
        try:
            request_id = self.pi_tool_runner.start(target, operation, pin)
        except (OSError, RuntimeError, ValueError) as error:
            messagebox.showerror("Pi操作を開始できません", str(error), parent=self)
            return
        self.pi_tool_request_id = request_id
        self.pi_tool_operation = operation
        self.target.configure(state="disabled")
        self.pi_choice.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self._set_pi_state("checking", "Pi操作中（SSH通信中）")
        self._refresh_pi_manager()
        if self.pi_tools_window is not None:
            self.pi_tools_window.gpio_status.configure(text="Piへ要求中...")
            self.pi_tools_window.update_controls()

    def stop_pi_tool(self):
        if self.pi_tool_runner.busy:
            self.pi_tool_runner.stop()
            if self.pi_tools_window is not None:
                self.pi_tools_window.gpio_status.configure(text="OFFの確認を待っています...")
                self.pi_tools_window.off_button.configure(state="disabled")

    def close_pi_tools(self):
        if self.pi_tools_window is None:
            return
        if self.pi_tool_runner.busy:
            if self.pi_tool_operation == "on" and not messagebox.askyesno(
                "GPIO出力中", "PiへOFFを要求し、結果を待ってから画面を閉じますか？", parent=self.pi_tools_window,
            ):
                return
            self.pi_tool_close_pending = True
            self.stop_pi_tool()
            return
        self.pi_tools_window.destroy()
        self.pi_tools_window = None

    def _drain_pi_tool_events(self):
        for _ in range(32):
            try:
                request_id, kind, value = self.pi_tool_runner.events.get_nowait()
            except queue.Empty:
                break
            if request_id != self.pi_tool_request_id:
                continue
            window = self.pi_tools_window
            if kind == "on":
                self._set_pi_state("ready", "GPIO出力ON（専用SSH接続中）")
                if window is not None:
                    window.gpio_status.configure(text=f"GPIO{value}: 出力 ON（OFFまでSSH処理中）")
                self._write_console(f"[GPIO{value}] 出力ONをPiが確認しました。\n")
            elif kind == "off":
                if window is not None:
                    window.gpio_status.configure(text=f"GPIO{value}: 出力 OFF")
                self._write_console(f"[GPIO{value}] 出力OFFをPiが確認しました。\n")
            elif kind == "read":
                pin, pressed = value
                state = "押されている" if pressed else "押されていない"
                if window is not None:
                    window.gpio_status.configure(text=f"GPIO{pin}: {state}（取得時点）")
                self._write_console(f"[GPIO{pin}] {state}（取得時点）\n")
            elif kind == "system":
                formatted = f"取得: {time.strftime('%H:%M:%S')}\n" + format_system_info(value)
                if window is not None:
                    window.info_text.configure(text=formatted)
                self._write_console("[Pi情報 / 取得時点]\n" + formatted + "\n")
            elif kind == "done":
                status, message = value
                if status in ("failed", "unknown"):
                    self._write_console(f"[Pi操作] {message}\n")
                    if window is not None:
                        window.gpio_status.configure(text=message)
                if status == "unknown":
                    self.pi_tool_uncertain = True
                    self.pi_enabled = False
                    self.pi_switch_var.set(False)
                    self._set_pi_state("error", "GPIO出力状態は不明。Pi側を確認してください")
                elif self.pi_enabled:
                    self._set_pi_state("ready", "利用可能（最終確認済み・持続接続なし）")
                self.pi_tool_request_id = None
                self.pi_tool_operation = None
                self.target.configure(state="readonly")
                self.pi_choice.configure(state="readonly")
                self.run_button.configure(state="normal")
                self.pi_switch.configure(state="normal" if self.pi_targets else "disabled")
                self._refresh_pi_manager()
                if self.pi_tool_off_pending:
                    self.pi_tool_off_pending = False
                    if status != "unknown":
                        self.disconnect_pi()
                if self.pi_tool_close_pending:
                    self.pi_tool_close_pending = False
                    self.close_pi_tools()
                elif window is not None:
                    window.update_controls()

    def connect_serial(self):
        if self.mode != "arduino" or self.active_run_id is not None or self.arduino_busy:
            return
        port = self._selected_port()
        board = self._selected_board()
        if port is None or board is None:
            messagebox.showinfo("シリアルモニター", "ポートとボード / FQBN を選択してください。", parent=self)
            return
        try:
            baudrate = int(self.baud_choice.get())
            self.serial_session_id = self.serial_monitor.connect(
                port.address, board.fqbn, baudrate, port.protocol or "serial",
            )
        except (ValueError, RuntimeError) as error:
            messagebox.showerror("接続できません", str(error), parent=self)
            return
        self.serial_closing = False
        self._serial_error_seen = False
        self.serial_status.configure(text=f"接続中... {port.address}", style="Console.TLabel")
        self._set_serial_state("checking")
        self.serial_connect_button.configure(state="disabled")
        self.serial_disconnect_button.configure(state="normal")
        self.serial_send_button.configure(state="disabled")
        self.arduino_refresh_button.configure(state="disabled")
        self.port_choice.configure(state="disabled")
        self.board_choice.configure(state="disabled")
        self.baud_choice.configure(state="disabled")
        self._show_panel("serial")

    def disconnect_serial(self):
        if not self.serial_monitor.busy:
            return
        self.serial_closing = True
        self.serial_status.configure(text="切断中...", style="Console.TLabel")
        self._set_serial_state("checking")
        self.serial_disconnect_button.configure(state="disabled")
        self.serial_send_button.configure(state="disabled")
        self.serial_monitor.disconnect()

    def send_serial(self, _event=None):
        if not self.serial_monitor.busy or self.serial_closing:
            return
        message = self.serial_input.get()
        try:
            self.serial_monitor.send(message, self.serial_ending.get())
        except (RuntimeError, ValueError) as error:
            self.serial_status.configure(text=str(error), style="Warning.Console.TLabel")
            self._set_serial_state("error")
            return
        self.serial_input.delete(0, "end")

    def clear_serial_log(self):
        self.serial_text.configure(state="normal")
        self.serial_text.delete("1.0", "end")
        self.serial_text.configure(state="disabled")
        self.serial_log_chars = 0
        self.serial_log_lines = 0

    def _append_serial(self, message):
        limit = 100_000
        if len(message) > limit:
            message = message[-limit:]
        self.serial_text.configure(state="normal")
        self.serial_text.insert("end", message)
        self.serial_log_chars += len(message)
        self.serial_log_lines += message.count("\n")
        if self.serial_log_lines > 2_000:
            trim_lines = self.serial_log_lines - 1_500
            end = f"{trim_lines + 1}.0"
            removed = self.serial_text.get("1.0", end)
            self.serial_text.delete("1.0", end)
            self.serial_log_chars -= len(removed)
            self.serial_log_lines -= removed.count("\n")
        if self.serial_log_chars > limit:
            trim = self.serial_log_chars - 80_000
            removed = self.serial_text.get("1.0", f"1.0+{trim}c")
            self.serial_text.delete("1.0", f"1.0+{trim}c")
            self.serial_log_chars -= len(removed)
            self.serial_log_lines -= removed.count("\n")
        if self.serial_auto_scroll.get():
            self.serial_text.see("end")
        self.serial_text.configure(state="disabled")

    def _drain_serial_events(self):
        for _ in range(50):
            try:
                session_id, kind, value = self.serial_monitor.events.get_nowait()
            except queue.Empty:
                break
            if session_id != self.serial_session_id:
                continue
            if kind == "connected":
                if not self.serial_closing:
                    self.serial_status.configure(text=f"接続中: {value}", style="Connected.Console.TLabel")
                    self._set_serial_state("ready")
                    self.serial_send_button.configure(state="normal")
            elif kind == "data":
                self._append_serial(value)
            elif kind == "error":
                self._serial_error_seen = True
                self._append_serial(f"\n[通信エラー] {value}\n")
                self.serial_status.configure(text="通信エラー", style="Warning.Console.TLabel")
                self._set_serial_state("error")
            elif kind == "done":
                _status, expected = value
                self.serial_closing = False
                self.serial_connect_button.configure(
                    state="normal" if self.mode == "arduino" and self.active_run_id is None else "disabled",
                )
                self.serial_disconnect_button.configure(state="disabled")
                self.serial_send_button.configure(state="disabled")
                self.baud_choice.configure(state="readonly")
                if self.active_run_mode != "arduino":
                    self.arduino_refresh_button.configure(state="normal")
                    self.port_choice.configure(
                        state="readonly" if self.available_ports else "disabled",
                    )
                    self.board_choice.configure(
                        state="readonly" if self.available_boards else "disabled",
                    )
                if expected:
                    self.serial_status.configure(text="切断しました", style="Console.TLabel")
                    self._set_serial_state("off")
                elif self._serial_error_seen:
                    self.serial_status.configure(
                        text="通信エラー。ポートを確認してください。", style="Warning.Console.TLabel",
                    )
                    self._set_serial_state("error")
                else:
                    self.serial_status.configure(
                        text="接続が切れました。USBを確認してください。", style="Warning.Console.TLabel",
                    )
                    self._set_serial_state("error")
                if not expected and self.mode == "arduino" and not self.serial_upload_pending:
                    self.refresh_arduino()
                if self.serial_upload_pending:
                    self.serial_upload_pending = False
                    if not self._start_arduino("upload"):
                        self._set_file_editing_enabled(True)
                        self.compile_button.configure(state="normal")
                        self.upload_button.configure(state="normal")
                        self.stop_button.configure(state="disabled")
                        self.target.configure(state="readonly")
                elif self.serial_upload_cancelled:
                    self.serial_upload_cancelled = False
                    self._set_file_editing_enabled(True)
                    self.compile_button.configure(state="normal")
                    self.upload_button.configure(state="normal")
                    self.target.configure(state="readonly")
        dropped = self.serial_monitor.dropped_chunks
        if dropped != self._serial_dropped_seen:
            self._append_serial("\n[受信が速いため一部の表示を省略しました]\n")
            self._serial_dropped_seen = dropped

    def refresh_arduino(self):
        if self.arduino_busy or self.active_run_mode == "arduino" or self.serial_monitor.busy:
            return
        self.arduino_busy = True
        self.arduino_status.configure(text="Arduino CLI を確認中...", style="Sidebar.TLabel")
        self.arduino_refresh_button.configure(state="disabled")
        threading.Thread(target=self._scan_arduino, daemon=True).start()

    def _scan_arduino(self):
        try:
            snapshot = self.arduino_cli.scan()
        except ArduinoCliError as error:
            self.arduino_events.put(("error", error))
        else:
            self.arduino_events.put(("result", snapshot))

    def _drain_arduino_events(self):
        try:
            while True:
                kind, value = self.arduino_events.get_nowait()
                self.arduino_busy = False
                self.arduino_refresh_button.configure(state="normal")
                if kind == "error":
                    self.available_ports = ()
                    self.available_boards = ()
                    self.port_choice.set("")
                    self.board_choice.set("")
                    self.port_choice.configure(values=(), state="disabled")
                    self.board_choice.configure(values=(), state="disabled")
                    self._update_target_label()
                    if isinstance(value, ArduinoCliUnavailable):
                        self.arduino_status.configure(text="Arduino CLI 未導入", style="Warning.Sidebar.TLabel")
                    else:
                        self.arduino_status.configure(text=str(value), style="Warning.Sidebar.TLabel")
                        self._write_console(f"[Arduino CLI] {value}\n")
                    continue
                self.available_ports = value.ports
                board_by_fqbn = {board.fqbn: board for board in value.boards}
                for port in value.ports:
                    for board in port.matching_boards:
                        board_by_fqbn.setdefault(board.fqbn, board)
                self.available_boards = tuple(board_by_fqbn.values())
                port_labels = [
                    port.label if port.label == port.address else f"{port.label} ({port.address})"
                    for port in self.available_ports
                ]
                board_labels = [f"{board.name} ({board.fqbn})" for board in self.available_boards]
                self.port_choice.configure(
                    values=port_labels, state="readonly" if port_labels else "disabled",
                )
                self.board_choice.configure(
                    values=board_labels, state="readonly" if board_labels else "disabled",
                )
                self.port_choice.set("")
                self.board_choice.set("")
                self.arduino_status.configure(
                    text=f"CLI {value.version} / 接続 {len(value.ports)} 件"
                    + (" / 警告はコンソール参照" if value.warnings else ""),
                    style="Connected.Sidebar.TLabel" if value.ports else "Sidebar.TLabel",
                )
                for warning in value.warnings:
                    self._write_console(f"[Arduino CLI] {warning}\n")
                if port_labels:
                    self.port_choice.current(0)
                    self._on_port_selected()
                self._update_target_label()
        except queue.Empty:
            pass

    def _on_port_selected(self, _event=None):
        index = self.port_choice.current()
        if index < 0 or index >= len(self.available_ports):
            self._update_target_label()
            return
        matches = {board.fqbn for board in self.available_ports[index].matching_boards}
        self.board_choice.set("")
        for board_index, board in enumerate(self.available_boards):
            if board.fqbn in matches:
                self.board_choice.current(board_index)
                self._update_target_label()
                return
        self._update_target_label()

    def _save_settings(self):
        try:
            save_settings(self.settings)
        except OSError as error:
            messagebox.showerror("設定を保存できません", str(error), parent=self)

    def _set_theme(self, theme_name, save=True):
        apply_theme(self, self.editor, self.console, self.tree, theme_name, self.serial_text)
        colors = THEMES[theme_name]
        for menu in self.menus:
            menu.configure(background=colors["background"], foreground=colors["foreground"],
                           activebackground=colors["accent"], activeforeground=colors["background"])
        if self.editor_context_menu is not None:
            self.editor_context_menu.configure(
                background=colors["background"], foreground=colors["foreground"],
                activebackground=colors["accent"], activeforeground=colors["background"],
            )
        for window in self.panel_windows.values():
            window.configure(background=THEMES[theme_name]["background"])
        self.settings["theme"] = theme_name
        self._draw_pi_led()
        self._draw_serial_led()
        self._theme_pi_manager()
        if self.pi_tools_window is not None:
            self.pi_tools_window.set_theme(theme_name)
        if self.assist_window is not None:
            self.assist_window.set_theme(theme_name)
        self.theme_choice.set(theme_name)
        self._refresh_highlight()
        if save:
            self._save_settings()

    def change_theme(self):
        self._set_theme(self.theme_choice.get())

    def open_assist(self):
        if self.assist_window is not None:
            self.assist_window.lift()
            return
        from circuit_lab.assist_window import AssistWindow
        from circuit_lab.code_assist import CatalogError, load_standard_catalog
        from circuit_lab.user_library import UserLibrary

        try:
            categories, items = load_standard_catalog()
        except (CatalogError, OSError) as error:
            messagebox.showerror("コードアシスト", str(error), parent=self)
            return
        library = UserLibrary(categories, items)
        try:
            library.load()
        except (CatalogError, OSError) as error:
            if library.backup_available() and messagebox.askyesno(
                "マイライブラリを復旧", f"保存データを読めません: {error}\n直前の正常なバックアップから復旧しますか？",
                parent=self,
            ):
                try:
                    library.restore_backup()
                except (CatalogError, OSError) as recovery_error:
                    messagebox.showerror("復旧できません", str(recovery_error), parent=self)
                    library = None
            else:
                messagebox.showwarning(
                    "マイライブラリを読めません", f"{error}\n標準辞書だけを開きます。ユーザーデータは変更しません。",
                    parent=self,
                )
                library = None
        self.user_library = library
        self.assist_window = AssistWindow(
            self, categories, items, self._insert_assist_item, self._close_assist, library,
        )

    def _close_assist(self):
        self.assist_window = None
        self.user_library = None

    def _show_editor_context(self, event):
        try:
            selected = self.editor.text.get("sel.first", "sel.last")
        except tk.TclError:
            return None
        if not selected.strip():
            return None
        self._context_selection = selected
        if self.editor_context_menu is None:
            self.editor_context_menu = tk.Menu(self.editor.text, tearoff=False)
            self.editor_context_menu.add_command(
                label="選択コードをマイライブラリに登録...", command=self.register_selected_code,
            )
            colors = THEMES[self.settings["theme"]]
            self.editor_context_menu.configure(
                background=colors["background"], foreground=colors["foreground"],
                activebackground=colors["accent"], activeforeground=colors["background"],
            )
        try:
            self.editor_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.editor_context_menu.grab_release()
        return "break"

    def register_selected_code(self):
        if not self._context_selection:
            return
        self.open_assist()
        if self.assist_window is not None:
            self.assist_window.create_from_selection(self._context_selection)
        self._context_selection = ""

    def _insert_assist_item(self, item, code):
        if self.editor.text.cget("state") != "normal" or self.active_run_mode == "arduino" or self.serial_upload_pending:
            messagebox.showinfo("挿入できません", "現在はエディタを編集できません。", parent=self.assist_window or self)
            return False
        expected = "arduino" if self.mode == "arduino" else "python"
        if self.path is not None and file_mode(self.path) != expected:
            messagebox.showwarning("挿入できません", "開いているファイルと対象機器の言語が異なります。", parent=self.assist_window or self)
            return False
        if item.kind == "TEMPLATE":
            if not self._confirm_discard():
                return False
            self.path = None
            self._replace_text(code)
            self.editor.text.edit_modified(True)
            self._on_modified()
        else:
            self.editor.text.insert("insert", code)
            self.editor.text.edit_modified(True)
            self._on_modified()
            self._refresh_highlight()
            self.editor.schedule_line_redraw()
        self.editor.text.focus_set()
        return True

    def _set_project(self, folder, save=True):
        project = Project(folder)
        self.project = project
        self.project_label.configure(text=project.root.name or str(project.root))
        self.refresh_tree()
        self.settings["last_project"] = str(project.root)
        if save:
            self._save_settings()

    def open_project(self):
        selected = filedialog.askdirectory(parent=self, title="プロジェクトのフォルダを選択")
        if selected:
            try:
                self._set_project(selected)
            except (OSError, ValueError) as error:
                messagebox.showerror("プロジェクトを開けません", str(error), parent=self)

    def new_project(self):
        parent = filedialog.askdirectory(parent=self, title="新しいプロジェクトの保存先")
        if not parent:
            return
        name = simpledialog.askstring("新規プロジェクト", "プロジェクト名を入力してください。", parent=self)
        if name is None:
            return
        try:
            project = create_project(parent, name)
            self._set_project(project.root)
        except (OSError, ValueError) as error:
            messagebox.showerror("プロジェクトを作成できません", str(error), parent=self)

    def close_project(self):
        self.project = None
        self.project_label.configure(text="プロジェクトなし")
        self.refresh_tree()
        self.settings["last_project"] = None
        self._save_settings()

    def refresh_tree(self):
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        self._loaded_directories.clear()
        if self.project is None:
            return
        root_id = self.tree.insert("", "end", text=str(self.project.root), open=True)
        self._populate_tree_node(root_id, self.project.root)

    def _populate_tree_node(self, node_id, folder):
        if folder in self._loaded_directories:
            return
        try:
            children = self.project.children(folder)
        except OSError as error:
            messagebox.showerror("フォルダを読めません", str(error), parent=self)
            return
        self._loaded_directories.add(folder)
        for path in children:
            item_id = self.tree.insert(node_id, "end", text=path.name, values=(str(path),))
            if path.is_dir():
                self.tree.insert(item_id, "end", text="")

    def _on_tree_open(self, _event):
        item_id = self.tree.focus()
        if not item_id:
            return
        values = self.tree.item(item_id, "values")
        folder = Path(values[0]) if values else self.project.root
        if folder.is_dir() and folder not in self._loaded_directories:
            children = self.tree.get_children(item_id)
            if children:
                self.tree.delete(*children)
            self._populate_tree_node(item_id, folder)

    def _on_tree_double_click(self, event):
        item_id = self.tree.identify_row(event.y)
        if not item_id:
            return
        values = self.tree.item(item_id, "values")
        if values:
            path = Path(values[0])
            if path.is_file():
                self._open_path(path)

    def _on_modified(self, _event=None):
        if not self.editor.text.edit_modified():
            return
        self.editor.text.edit_modified(False)
        self.dirty = True
        self._update_title()
        if self._highlight_id is not None:
            self.after_cancel(self._highlight_id)
        self._highlight_id = self.after(150, self._refresh_highlight)
        self.editor.schedule_line_redraw()

    def _refresh_highlight(self):
        self._highlight_id = None
        language = file_mode(self.path) if self.path else "python" if self.mode == "pi" else self.mode
        if language in ("python", "arduino"):
            highlight_text(self.editor.text, THEMES[self.settings["theme"]], language)
        else:
            for tag in ("keyword", "string", "comment", "preprocessor"):
                self.editor.text.tag_remove(tag, "1.0", "end")

    def _update_title(self):
        name = self.path.name if self.path else "無題"
        dirty = " *" if self.dirty else ""
        self.title(f"Circuit Lab - {name}{dirty}")

    def _confirm_discard(self):
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel("未保存の変更", "変更を保存しますか？", parent=self)
        if answer is None:
            return False
        return self.save_file() if answer else True

    def _replace_text(self, content):
        self.editor.text.delete("1.0", "end")
        self.editor.text.insert("1.0", content)
        self.editor.text.edit_reset()
        self.editor.text.edit_modified(False)
        self.dirty = False
        self._update_title()
        self._refresh_highlight()
        self.editor.schedule_line_redraw()

    def new_file(self):
        if self.active_run_mode == "arduino" or getattr(self, "serial_upload_pending", False):
            return
        if not self._confirm_discard():
            return
        self.path = None
        self._replace_text("")

    def open_file(self):
        if self.active_run_mode == "arduino" or getattr(self, "serial_upload_pending", False):
            return
        if not self._confirm_discard():
            return
        filetypes = (
            (("Arduino スケッチ", "*.ino"), ("Python ファイル", "*.py"))
            if self.mode == "arduino"
            else (("Python ファイル", "*.py"), ("Arduino スケッチ", "*.ino"))
        )
        selected = filedialog.askopenfilename(
            parent=self, initialdir=str(self.project.root) if self.project else None,
            filetypes=(*filetypes, ("すべてのファイル", "*")),
        )
        if not selected:
            return
        self._open_path(Path(selected), confirmed=True)

    def _open_path(self, path, confirmed=False):
        if self.active_run_mode == "arduino" or getattr(self, "serial_upload_pending", False):
            return
        if not confirmed and not self._confirm_discard():
            return
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("開けません", str(error), parent=self)
            return
        language = file_mode(path)
        changes_mode = language == "arduino" and self.mode != "arduino" or (
            language == "python" and self.mode == "arduino"
        )
        if changes_mode and (
            getattr(getattr(self, "serial_monitor", None), "busy", False)
            or getattr(self, "active_run_id", None) is not None
            or getattr(self, "pi_request_id", None) is not None
        ):
            messagebox.showinfo("ファイルを開く", "実行・通信・接続確認を終了してから対象機器を切り替えてください。", parent=self)
            return
        self.path = path
        if language:
            self.target.set("Arduino" if language == "arduino" else "Raspberry Pi" if self.mode == "pi" else "このPC（Python）")
            self._on_target_changed()
        self._replace_text(content)

    def save_file(self):
        if self.active_run_mode == "arduino" or getattr(self, "serial_upload_pending", False):
            return False
        expected_mode = "arduino" if self.mode == "arduino" else "python"
        if self.path is None or file_mode(self.path) != expected_mode:
            return self.save_as()
        try:
            self.path.write_text(self.editor.text.get("1.0", "end-1c"), encoding="utf-8")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("保存できません", str(error), parent=self)
            return False
        self.editor.text.edit_modified(False)
        self.dirty = False
        self._update_title()
        if self.project is not None and self.path.resolve().is_relative_to(self.project.root):
            self.refresh_tree()
        return True

    def save_as(self):
        if self.active_run_mode == "arduino" or getattr(self, "serial_upload_pending", False):
            return False
        extension = ".ino" if self.mode == "arduino" else ".py"
        name = "Arduino スケッチ" if self.mode == "arduino" else "Python ファイル"
        selected = filedialog.asksaveasfilename(
            parent=self, initialdir=str(self.project.root) if self.project else None,
            defaultextension=extension, filetypes=((name, f"*{extension}"),),
        )
        if not selected:
            return False
        selected_path = Path(selected)
        if selected_path.suffix.lower() != extension:
            messagebox.showerror(
                "保存形式が違います", f"このモードでは {extension} ファイルを選んでください。",
                parent=self,
            )
            return False
        if self.mode == "arduino":
            destination = sketch_save_path(selected_path)
            if destination != selected_path:
                if not messagebox.askyesno(
                    "スケッチ用フォルダ",
                    f"Arduino の規則に合わせ、{destination.parent.name} フォルダを作成して "
                    f"{destination.name} を保存しますか？",
                    parent=self,
                ):
                    return False
                if destination.exists():
                    messagebox.showerror("保存できません", f"{destination} は既に存在します。", parent=self)
                    return False
                try:
                    destination.parent.mkdir(exist_ok=True)
                except OSError as error:
                    messagebox.showerror("保存できません", str(error), parent=self)
                    return False
            selected_path = destination
        old_path = self.path
        self.path = selected_path
        if not self.save_file():
            self.path = old_path
            self._update_title()
            return False
        self._refresh_highlight()
        return True

    def _write_console(self, message):
        if len(message) > 100_000:
            message = message[-100_000:]
        self.console.configure(state="normal")
        self.console.insert("end", message)
        self.console_log_chars += len(message)
        self.console_log_lines += message.count("\n")
        if self.console_log_lines > 2_000:
            end = f"{self.console_log_lines - 1_500 + 1}.0"
            removed = self.console.get("1.0", end)
            self.console.delete("1.0", end)
            self.console_log_chars -= len(removed)
            self.console_log_lines -= removed.count("\n")
        if self.console_log_chars > 100_000:
            remove = self.console_log_chars - 80_000
            removed = self.console.get("1.0", f"1.0+{remove}c")
            self.console.delete("1.0", f"1.0+{remove}c")
            self.console_log_chars -= len(removed)
            self.console_log_lines -= removed.count("\n")
        if self.console_auto_scroll.get():
            self.console.see("end")
        self.console.configure(state="disabled")

    def clear_console_log(self):
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self.console_log_chars = 0
        self.console_log_lines = 0

    def run_code(self):
        if self.mode != "python":
            messagebox.showinfo("Python を実行", "Python モードを選んでください。", parent=self)
            return
        if self.active_run_id is not None:
            return
        if self.path is not None and file_mode(self.path) != "python":
            messagebox.showinfo("Python を実行", "Python ファイル（.py）を選択してください。", parent=self)
            return
        if self.path is None or self.dirty:
            if not self.save_file():
                return
        if self.path.suffix.lower() != ".py":
            messagebox.showinfo("Python を実行", "Python ファイル（.py）を選択してください。", parent=self)
            return
        try:
            self.active_run_id = self.runner.start(self.path)
            self.active_run_mode = "python"
        except (OSError, RuntimeError) as error:
            messagebox.showerror("実行できません", str(error), parent=self)
            return
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self.console_log_chars = 0
        self.console_log_lines = 0
        self._write_console(f"実行: {self.path.name}\n")
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.stop_button.configure(text="停止")
        self.target.configure(state="disabled")

    def compile_code(self):
        self._start_arduino("compile")

    def run_pi_project(self):
        if self.mode != "pi":
            messagebox.showinfo("Piプロジェクト", "対象機器をRaspberry Piに切り替えてください。", parent=self)
            return
        if (getattr(getattr(self, "pi_tool_runner", None), "busy", False)
                or getattr(self, "active_run_id", None) is not None
                or getattr(getattr(self, "pi_probe", None), "busy", False)):
            messagebox.showinfo("Piプロジェクト", "実行・GPIO操作・接続確認が終わるまでお待ちください。", parent=self)
            return
        if self.project is None or self.path is None:
            messagebox.showinfo("Piプロジェクト", "プロジェクトと実行するPythonファイルを開いてください。", parent=self)
            return
        if self.dirty and not self.save_file():
            return
        if not self.path.resolve().is_relative_to(self.project.root):
            messagebox.showinfo("Piプロジェクト", "実行ファイルを現在のプロジェクト内から選んでください。", parent=self)
            return
        try:
            dialog = ProjectTransferDialog(self, self.project.root, self.path.resolve().relative_to(self.project.root))
        except (OSError, ValueError) as error:
            messagebox.showerror("Piプロジェクト", str(error), parent=self)
            return
        if dialog.result is not None:
            self.run_pi_code(project_plan=dialog.result)

    def run_pi_code(self, project_plan=None):
        if (self.mode != "pi" or self.active_run_id is not None or self.pi_probe.busy
                or getattr(getattr(self, "pi_tool_runner", None), "busy", False)):
            return
        target = self._selected_pi_target()
        if target is None:
            messagebox.showinfo("Piで実行", "左側でRaspberry Piの接続先を選んでください。", parent=self)
            return
        if not self.pi_enabled:
            messagebox.showinfo("Piで実行", "接続をONにして確認を完了してください。", parent=self)
            return
        if self.remote_uncertain:
            if not messagebox.askyesno(
                "前回の停止を確認", "前回のSSH通信が切れ、Pi側の停止を確認できませんでした。"
                "Pi側で対象プログラムの停止を確認しましたか？", parent=self,
            ):
                return
        if getattr(self, "pi_tool_uncertain", False):
            if not messagebox.askyesno(
                "GPIOの状態を確認", "前回のGPIO出力OFFを確認できませんでした。"
                "Pi側と回路の状態を確認しましたか？", parent=self,
            ):
                return
            self.pi_tool_uncertain = False
        if self.path is not None and file_mode(self.path) != "python":
            messagebox.showinfo("Piで実行", "Pythonファイル（.py）を選んでください。", parent=self)
            return
        if self.path is None or self.dirty:
            if not self.save_file():
                return
        if self.path.suffix.lower() != ".py":
            messagebox.showinfo("Piで実行", "Pythonファイル（.py）を選んでください。", parent=self)
            return
        try:
            run_id = (self.remote_runner.start_project(project_plan, target) if project_plan is not None
                      else self.remote_runner.start(self.path, target))
        except (OSError, RuntimeError, ValueError) as error:
            messagebox.showerror("Piで実行できません", str(error), parent=self)
            return
        self.active_run_id = run_id
        self.active_run_mode = "pi"
        self.remote_uncertain = False
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self.console_log_chars = 0
        self.console_log_lines = 0
        if project_plan is None:
            self._write_console(f"接続先: {target.name}\n転送するファイル: {self.path.name}\n")
        else:
            self._write_console(
                f"接続先: {target.name}\nPiプロジェクト: {project_plan.root.name}\n"
                f"実行ファイル: {project_plan.entrypoint}\n転送: {len(project_plan.files)}件"
                f" / {project_plan.total_bytes:,} B\n"
            )
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal", text="Piの実行を停止")
        self.target.configure(state="disabled")
        self.pi_choice.configure(state="disabled")
        self._refresh_pi_manager()
        self._set_file_editing_enabled(False)
        self._show_panel("console")

    def upload_code(self):
        self._start_arduino("upload")

    def _start_arduino(self, action):
        if self.mode != "arduino" or self.active_run_id is not None or self.serial_upload_pending:
            return False
        if self.arduino_busy:
            messagebox.showinfo("Arduino", "接続確認が終わるまでお待ちください。", parent=self)
            return False
        if self.path is not None and file_mode(self.path) != "arduino":
            messagebox.showinfo("Arduino", "Arduino スケッチ（.ino）を選んでください。", parent=self)
            return False
        if self.path is None or self.dirty:
            if not self.save_file():
                return False
        try:
            sketch_folder(self.path)
        except ValueError as error:
            messagebox.showerror("スケッチの名前", str(error), parent=self)
            return False
        board = self._selected_board()
        port = self._selected_port()
        if board is None:
            messagebox.showinfo("Arduino", "ボード / FQBN を選択してください。", parent=self)
            return False
        if action == "upload" and port is None:
            messagebox.showinfo("Arduino", "書き込み先のポートを選択してください。", parent=self)
            return False
        if action == "upload" and self.serial_monitor.busy:
            self.serial_upload_pending = True
            self.serial_upload_cancelled = False
            self._set_file_editing_enabled(False)
            self.compile_button.configure(state="disabled")
            self.upload_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            self.stop_button.configure(text="書込取消")
            self.target.configure(state="disabled")
            self.disconnect_serial()
            self.serial_status.configure(text="書込のため切断中...", style="Console.TLabel")
            return True
        try:
            if action == "compile":
                run_id = self.arduino_runner.start_compile(self.path, board.fqbn)
            else:
                run_id = self.arduino_runner.start_upload(self.path, board.fqbn, port.address)
        except (OSError, RuntimeError, ValueError) as error:
            messagebox.showerror("Arduino CLI を開始できません", str(error), parent=self)
            return False
        self.active_run_id = run_id
        self.active_run_mode = "arduino"
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self.console_log_chars = 0
        self.console_log_lines = 0
        action_name = "コンパイル" if action == "compile" else "書き込み"
        self._write_console(f"{action_name}: {self.path.name} / {board.name} ({board.fqbn})\n")
        if action == "upload":
            self._write_console(f"ポート: {port.address}\n変更との不一致を防ぐため、書込前に再コンパイルします。\n")
        self.compile_button.configure(state="disabled")
        self.upload_button.configure(state="disabled")
        self._set_file_editing_enabled(False)
        self.arduino_refresh_button.configure(state="disabled")
        self.serial_connect_button.configure(state="disabled")
        self.port_choice.configure(state="disabled")
        self.board_choice.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.stop_button.configure(text="CLI処理停止")
        self.target.configure(state="disabled")
        return True

    def _set_file_editing_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        self.editor.text.configure(state=state)
        for button in (self.new_button, self.open_button, self.save_button):
            button.configure(state=state)
        for label in ("新規", "開く...", "保存", "名前を付けて保存..."):
            self.file_menu.entryconfigure(label, state=state)

    def stop_code(self):
        if self.serial_upload_pending:
            self.serial_upload_pending = False
            self.serial_upload_cancelled = True
            self.serial_status.configure(text="書込を中止しました。切断中...", style="Console.TLabel")
            self.stop_button.configure(state="disabled")
            return
        if self.active_run_mode == "arduino":
            self._write_console("\n[PC側のCLI処理を停止します。Arduino上のプログラムは動作を続けます。]\n")
            self.arduino_runner.stop()
        elif self.active_run_mode == "pi":
            self._write_console("\n[Piのプロセスへ停止を要求中。確認結果を待ちます。]\n")
            self.remote_runner.stop()
        else:
            self.runner.stop()
        self.stop_button.configure(state="disabled")

    def _drain_remote_events(self):
        for _ in range(50):
            try:
                run_id, kind, value = self.remote_runner.events.get_nowait()
            except queue.Empty:
                break
            if self.active_run_mode != "pi" or run_id != self.active_run_id:
                continue
            if kind == "stage":
                self._write_console(f"[{value}]\n")
            elif kind == "started":
                self._write_console(f"[Piで実行開始 / PID {value}]\n")
            elif kind == "output":
                stream, content = value
                self._write_console(("[エラー出力] " if stream == "stderr" else "") + content)
            elif kind == "done":
                status, exit_code, message = value
                self._write_console(f"\n[{message}]\n")
                if exit_code is not None:
                    self._write_console(f"終了コード: {exit_code}\n")
                if status == "unknown":
                    self.remote_uncertain = True
                    self._write_console("[停止を確認できません。Pi側で対象プロセスを確認してください。]\n")
                    self.pi_enabled = False
                    self.pi_switch_var.set(False)
                    self._set_pi_state("error", "通信切断：Piの停止状態は不明")
                elif status == "failed" and exit_code is None:
                    self.pi_enabled = False
                    self.pi_switch_var.set(False)
                    self._set_pi_state("error", "Piへの転送または実行を確認できません")
                self.active_run_id = None
                self.active_run_mode = None
                self.run_button.configure(state="normal")
                self.stop_button.configure(state="disabled")
                self.target.configure(state="readonly")
                self.pi_choice.configure(state="readonly")
                self.pi_switch.configure(state="normal" if self.pi_targets else "disabled")
                if self.pi_off_pending:
                    self.pi_off_pending = False
                    if status != "unknown":
                        self.disconnect_pi()
                self._refresh_pi_manager()
                self._set_file_editing_enabled(True)
        if self.remote_runner.dropped_chunks != self._remote_dropped_seen:
            self._write_console("[出力が多いため一部を省略しました。]\n")
            self._remote_dropped_seen = self.remote_runner.dropped_chunks

    def _drain_runner_events(self):
        try:
            for _ in range(50):
                run_id, kind, value = self.runner.events.get_nowait()
                if self.active_run_mode != "python" or run_id != self.active_run_id:
                    continue
                if kind == "output":
                    self._write_console(value)
                elif kind == "done":
                    self._write_console(f"\n終了コード: {value}\n")
                    self.active_run_id = None
                    self.active_run_mode = None
                    self.run_button.configure(state="normal")
                    self.stop_button.configure(state="disabled")
                    self.target.configure(state="readonly")
        except queue.Empty:
            pass
        try:
            for _ in range(50):
                run_id, kind, value = self.arduino_runner.events.get_nowait()
                if self.active_run_mode != "arduino" or run_id != self.active_run_id:
                    continue
                if kind == "output":
                    self._write_console(value)
                elif kind == "stage":
                    self._write_console(f"\n[{value}]\n")
                elif kind == "done":
                    self._write_console(f"\n終了コード: {value}\n")
                    self.active_run_id = None
                    self.active_run_mode = None
                    self.compile_button.configure(state="normal")
                    self.upload_button.configure(state="normal")
                    self._set_file_editing_enabled(True)
                    if not self.serial_monitor.busy:
                        self.arduino_refresh_button.configure(state="normal")
                        self.port_choice.configure(state="readonly" if self.available_ports else "disabled")
                        self.board_choice.configure(state="readonly" if self.available_boards else "disabled")
                        self.serial_connect_button.configure(state="normal")
                    self.stop_button.configure(state="disabled")
                    self.target.configure(state="readonly")
        except queue.Empty:
            pass
        if self.runner.dropped_chunks != self._runner_dropped_seen:
            self._write_console("[Pythonの出力が多いため一部を省略しました。]\n")
            self._runner_dropped_seen = self.runner.dropped_chunks
        if self.arduino_runner.dropped_chunks != self._arduino_dropped_seen:
            self._write_console("[Arduino CLIの出力が多いため一部を省略しました。]\n")
            self._arduino_dropped_seen = self.arduino_runner.dropped_chunks
        self._drain_remote_events()
        self._drain_serial_events()
        self._drain_arduino_events()
        self._drain_pi_events()
        self._drain_pi_tool_events()
        self.after(self._event_poll_delay(), self._drain_runner_events)

    def _event_poll_delay(self):
        """Avoid 20 wakeups per second when no device or program is active."""
        active = (
            self.active_run_id is not None or self.serial_monitor.busy
            or self.arduino_busy or self.serial_upload_pending
            or self.pi_request_id is not None or self.pi_tool_runner.busy
        )
        return 50 if active else 250

    def _close(self):
        if not self._confirm_discard():
            return
        if self.pi_tool_runner.busy and self.pi_tool_operation == "on" and not messagebox.askyesno(
            "GPIO出力中", "終了時にPiへ出力OFFを要求します。通信切断時は状態を確認できません。"
            "アプリを終了しますか？", parent=self,
        ):
            return
        if self.active_run_mode == "pi" and not messagebox.askyesno(
            "Piで実行中", "終了時にPiへ停止を要求します。通信が切れている場合は停止を確認できません。"
            "アプリを終了しますか？", parent=self,
        ):
            return
        self._remember_panel_height()
        for name in tuple(self.panel_windows):
            self._remember_window_geometry(name)
        self._save_panel_layout()
        self.destroy()
        self.runner.shutdown()
        self.arduino_runner.shutdown()
        self.serial_monitor.shutdown()
        self.pi_probe.shutdown()
        self.pi_tool_runner.shutdown()
        self.remote_runner.shutdown()
