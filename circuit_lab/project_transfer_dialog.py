"""Review the exact files sent for one Raspberry Pi project run."""

import tkinter as tk
from tkinter import messagebox, ttk

from circuit_lab.project_transfer import available_project_files, build_project_plan
from circuit_lab.theme import THEMES


class ProjectTransferDialog(tk.Toplevel):
    def __init__(self, parent, root, entrypoint):
        super().__init__(parent)
        self.result = None
        self.root = root
        self.entrypoint = entrypoint
        self.files = available_project_files(root)
        if entrypoint not in self.files:
            raise ValueError("実行ファイルが転送候補にありません。")
        self.title("Piプロジェクトの転送確認")
        self.transient(parent)
        self.configure(background=THEMES[parent.settings["theme"]]["background"])
        self.geometry(f"{min(620, self.winfo_screenwidth() - 60)}x{min(470, self.winfo_screenheight() - 100)}")
        self.minsize(400, 300)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        ttk.Label(self, text=f"実行ファイル: {entrypoint}", padding=(8, 8)).pack(anchor="w")
        ttk.Label(self, text="初期選択はPythonのみ。必要なデータファイルを追加してください。", padding=(8, 0)).pack(anchor="w")
        frame = ttk.Frame(self, padding=8)
        frame.pack(fill="both", expand=True)
        self.list = ttk.Treeview(frame, columns=("size",), show="tree headings", selectmode="extended")
        self.list.heading("#0", text="ファイル")
        self.list.heading("size", text="サイズ")
        self.list.column("#0", width=440, stretch=True)
        self.list.column("size", width=90, anchor="e", stretch=False)
        scroll = ttk.Scrollbar(frame, command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        self.list.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for index, relative in enumerate(self.files):
            self.list.insert("", "end", iid=str(index), text=relative.as_posix(),
                             values=(f"{(root / relative).stat().st_size:,} B",))
        self._select_python()
        controls = ttk.Frame(self, padding=(8, 0, 8, 8))
        controls.pack(fill="x")
        ttk.Button(controls, text="すべて選択", command=self._select_all).pack(side="left")
        ttk.Button(controls, text="Pythonのみ", command=self._select_python).pack(side="left", padx=5)
        ttk.Button(controls, text="キャンセル", command=self.destroy).pack(side="right")
        ttk.Button(controls, text="転送して実行", command=self._accept).pack(side="right", padx=5)
        self.grab_set()
        self.wait_window(self)

    def _select_all(self):
        self.list.selection_set(*(str(index) for index in range(len(self.files))))

    def _select_python(self):
        self.list.selection_remove(*self.list.selection())
        self.list.selection_set(*(str(index) for index, path in enumerate(self.files) if path.suffix.lower() == ".py"))

    def _accept(self):
        selected = [self.files[int(index)] for index in self.list.selection()]
        try:
            plan = build_project_plan(self.root, self.entrypoint, selected)
        except (OSError, ValueError) as error:
            messagebox.showerror("転送ファイルを確認", str(error), parent=self)
            return
        self.result = plan
        self.destroy()
