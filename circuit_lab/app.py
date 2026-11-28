import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from circuit_lab.arduino_cli import ArduinoCli, ArduinoCliError, ArduinoCliUnavailable
from circuit_lab.editor import CodeEditor
from circuit_lab.execution import ExecutionManager
from circuit_lab.project import Project, create_project
from circuit_lab.settings import load_settings, save_settings
from circuit_lab.syntax import highlight_text
from circuit_lab.theme import THEMES, apply_theme


class CircuitLabApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.path = None
        self.dirty = False
        self.project = None
        self.settings = load_settings()
        self.runner = ExecutionManager()
        self.arduino_cli = ArduinoCli()
        self.arduino_events = queue.Queue()
        self.arduino_busy = False
        self.available_ports = ()
        self.available_boards = ()
        self.active_run_id = None
        self._highlight_id = None
        self._loaded_directories = set()

        self.title("Circuit Lab - 無題")
        self.geometry("1024x600")
        self.minsize(800, 500)
        self._build_menu()
        self._build_layout()
        self._set_theme(self.settings["theme"], save=False)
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
        project_menu = tk.Menu(menu, tearoff=False)
        project_menu.add_command(label="新規プロジェクト...", command=self.new_project)
        project_menu.add_command(label="フォルダを開く...", command=self.open_project)
        project_menu.add_command(label="プロジェクトを閉じる", command=self.close_project)
        project_menu.add_command(label="ツリーを更新", command=self.refresh_tree)
        menu.add_cascade(label="プロジェクト", menu=project_menu)
        theme_menu = tk.Menu(menu, tearoff=False)
        self.theme_choice = tk.StringVar(value=self.settings["theme"])
        theme_menu.add_radiobutton(label="ライト", variable=self.theme_choice, value="light", command=self.change_theme)
        theme_menu.add_radiobutton(label="ダーク", variable=self.theme_choice, value="dark", command=self.change_theme)
        menu.add_cascade(label="表示", menu=theme_menu)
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
            header, values=("Raspberry Pi", "Arduino"), state="readonly", width=17,
        )
        self.target.current(0)
        self.target.pack(side="right", padx=(4, 0))
        ttk.Label(header, text="対象機器:", style="Header.TLabel").pack(side="right")

        toolbar = ttk.Frame(self, style="Toolbar.TFrame", padding=(5, 3))
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="新規", command=self.new_file).pack(side="left", padx=2)
        ttk.Button(toolbar, text="開く", command=self.open_file).pack(side="left", padx=2)
        ttk.Button(toolbar, text="保存", command=self.save_file).pack(side="left", padx=2)
        self.run_button = ttk.Button(toolbar, text="Python を実行", command=self.run_code)
        self.run_button.pack(side="left", padx=(12, 2))
        self.stop_button = ttk.Button(toolbar, text="停止", command=self.stop_code, state="disabled")
        self.stop_button.pack(side="left", padx=2)
        ttk.Label(toolbar, text="実行先: この PC", style="Toolbar.TLabel").pack(side="right", padx=5)

        vertical_pane = ttk.PanedWindow(self, orient="vertical")
        vertical_pane.pack(fill="both", expand=True)
        horizontal_pane = ttk.PanedWindow(vertical_pane, orient="horizontal")
        self.tree_frame = ttk.Frame(horizontal_pane, style="Sidebar.TFrame")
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
        self._build_arduino_panel()
        horizontal_pane.add(self.tree_frame, weight=1)
        self.editor = CodeEditor(horizontal_pane)
        horizontal_pane.add(self.editor, weight=4)
        vertical_pane.add(horizontal_pane, weight=4)
        console_frame = ttk.Frame(vertical_pane, style="Console.TFrame")
        ttk.Label(console_frame, text="コンソール（この PC で実行）", style="Console.TLabel").pack(anchor="w", padx=5)
        self.console = tk.Text(console_frame, height=8, wrap="word", state="disabled")
        console_scroll = ttk.Scrollbar(console_frame, orient="vertical", command=self.console.yview)
        self.console.configure(yscrollcommand=console_scroll.set)
        self.console.pack(side="left", fill="both", expand=True)
        console_scroll.pack(side="right", fill="y")
        vertical_pane.add(console_frame, weight=1)

    def _build_arduino_panel(self):
        panel = ttk.Frame(self.tree_frame, style="Sidebar.TFrame", padding=(5, 4))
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

    def refresh_arduino(self):
        if self.arduino_busy:
            return
        self.arduino_busy = True
        self.arduino_status.configure(text="Arduino CLI を確認中...")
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
                    if isinstance(value, ArduinoCliUnavailable):
                        self.arduino_status.configure(text="Arduino CLI 未導入")
                    else:
                        self.arduino_status.configure(text=str(value))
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
                )
                for warning in value.warnings:
                    self._write_console(f"[Arduino CLI] {warning}\n")
                if port_labels:
                    self.port_choice.current(0)
                    self._on_port_selected()
        except queue.Empty:
            pass

    def _on_port_selected(self, _event=None):
        index = self.port_choice.current()
        if index < 0 or index >= len(self.available_ports):
            return
        matches = {board.fqbn for board in self.available_ports[index].matching_boards}
        for board_index, board in enumerate(self.available_boards):
            if board.fqbn in matches:
                self.board_choice.current(board_index)
                return

    def _save_settings(self):
        try:
            save_settings(self.settings)
        except OSError as error:
            messagebox.showerror("設定を保存できません", str(error), parent=self)

    def _set_theme(self, theme_name, save=True):
        apply_theme(self, self.editor, self.console, self.tree, theme_name)
        self.settings["theme"] = theme_name
        self.theme_choice.set(theme_name)
        self._refresh_highlight()
        if save:
            self._save_settings()

    def change_theme(self):
        self._set_theme(self.theme_choice.get())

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
        if self.path is None or self.path.suffix.lower() == ".py":
            highlight_text(self.editor.text, THEMES[self.settings["theme"]])
        else:
            for tag in ("keyword", "string", "comment"):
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
        if not self._confirm_discard():
            return
        self.path = None
        self._replace_text("")

    def open_file(self):
        if not self._confirm_discard():
            return
        selected = filedialog.askopenfilename(
            parent=self, initialdir=str(self.project.root) if self.project else None,
            filetypes=(("Python ファイル", "*.py"), ("すべてのファイル", "*")),
        )
        if not selected:
            return
        self._open_path(Path(selected), confirmed=True)

    def _open_path(self, path, confirmed=False):
        if not confirmed and not self._confirm_discard():
            return
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("開けません", str(error), parent=self)
            return
        self.path = path
        self._replace_text(content)

    def save_file(self):
        if self.path is None:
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
        selected = filedialog.asksaveasfilename(
            parent=self, initialdir=str(self.project.root) if self.project else None,
            defaultextension=".py",
            filetypes=(("Python ファイル", "*.py"), ("すべてのファイル", "*")),
        )
        if not selected:
            return False
        old_path = self.path
        self.path = Path(selected)
        if not self.save_file():
            self.path = old_path
            self._update_title()
            return False
        self._refresh_highlight()
        return True

    def _write_console(self, message):
        self.console.configure(state="normal")
        self.console.insert("end", message)
        self.console.see("end")
        self.console.configure(state="disabled")

    def run_code(self):
        if self.active_run_id is not None:
            return
        if self.path is None or self.dirty:
            if not self.save_file():
                return
        if self.path.suffix.lower() != ".py":
            messagebox.showinfo("Python を実行", "Python ファイル（.py）を選択してください。", parent=self)
            return
        try:
            self.active_run_id = self.runner.start(self.path)
        except (OSError, RuntimeError) as error:
            messagebox.showerror("実行できません", str(error), parent=self)
            return
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self._write_console(f"実行: {self.path.name}\n")
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")

    def stop_code(self):
        self.runner.stop()
        self.stop_button.configure(state="disabled")

    def _drain_runner_events(self):
        try:
            while True:
                run_id, kind, value = self.runner.events.get_nowait()
                if run_id != self.active_run_id:
                    continue
                if kind == "output":
                    self._write_console(value)
                elif kind == "done":
                    self._write_console(f"\n終了コード: {value}\n")
                    self.active_run_id = None
                    self.run_button.configure(state="normal")
                    self.stop_button.configure(state="disabled")
        except queue.Empty:
            pass
        self._drain_arduino_events()
        self.after(50, self._drain_runner_events)

    def _close(self):
        if not self._confirm_discard():
            return
        self.runner.stop()
        self.destroy()
