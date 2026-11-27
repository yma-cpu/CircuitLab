import queue
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from circuit_lab.editor import CodeEditor
from circuit_lab.runner import PythonRunner
from circuit_lab.syntax import highlight_text


class CircuitLabApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.path = None
        self.dirty = False
        self.runner = PythonRunner()
        self.active_run_id = None
        self._highlight_id = None

        self.title("Circuit Lab - 無題")
        self.geometry("1024x600")
        self.minsize(800, 500)
        self._build_menu()
        self._build_layout()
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
        toolbar = ttk.Frame(self, padding=5)
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="新規", command=self.new_file).pack(side="left", padx=2)
        ttk.Button(toolbar, text="開く", command=self.open_file).pack(side="left", padx=2)
        ttk.Button(toolbar, text="保存", command=self.save_file).pack(side="left", padx=2)
        self.run_button = ttk.Button(toolbar, text="Python を実行", command=self.run_code)
        self.run_button.pack(side="left", padx=(12, 2))
        self.stop_button = ttk.Button(toolbar, text="停止", command=self.stop_code, state="disabled")
        self.stop_button.pack(side="left", padx=2)
        ttk.Label(toolbar, text="対象機器:").pack(side="left", padx=(20, 4))
        self.target = ttk.Combobox(
            toolbar, values=("Raspberry Pi", "Arduino"), state="readonly", width=17,
        )
        self.target.current(0)
        self.target.pack(side="left")

        pane = ttk.PanedWindow(self, orient="vertical")
        pane.pack(fill="both", expand=True)
        self.editor = CodeEditor(pane)
        pane.add(self.editor, weight=4)
        console_frame = ttk.Frame(pane)
        ttk.Label(console_frame, text="コンソール（この PC で実行）").pack(anchor="w", padx=5)
        self.console = tk.Text(console_frame, height=8, wrap="word", state="disabled")
        console_scroll = ttk.Scrollbar(console_frame, orient="vertical", command=self.console.yview)
        self.console.configure(yscrollcommand=console_scroll.set)
        self.console.pack(side="left", fill="both", expand=True)
        console_scroll.pack(side="right", fill="y")
        pane.add(console_frame, weight=1)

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
            highlight_text(self.editor.text)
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
            parent=self, filetypes=(("Python ファイル", "*.py"), ("すべてのファイル", "*")),
        )
        if not selected:
            return
        path = Path(selected)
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
        return True

    def save_as(self):
        selected = filedialog.asksaveasfilename(
            parent=self, defaultextension=".py",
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
        self.after(50, self._drain_runner_events)

    def _close(self):
        if not self._confirm_discard():
            return
        self.runner.stop()
        self.destroy()
