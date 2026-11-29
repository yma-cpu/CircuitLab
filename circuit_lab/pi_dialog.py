"""Small Tk dialog for adding or editing a Raspberry Pi destination."""

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from circuit_lab.pi_targets import validate_target


class PiTargetDialog(simpledialog.Dialog):
    def __init__(self, parent, target=None):
        self.target = target
        self.fields = {}
        self.result = None
        super().__init__(parent, title="Raspberry Pi 接続先" if target else "接続先を登録")

    def body(self, master):
        rows = (
            ("name", "表示名", self.target.name if self.target else ""),
            ("host", "ホスト名 / IP", self.target.host if self.target else ""),
            ("port", "SSHポート", str(self.target.port) if self.target else "22"),
            ("user", "ユーザー名", self.target.user if self.target else ""),
            ("key_path", "秘密鍵の参照先", self.target.key_path if self.target else ""),
            ("remote_dir", "遠隔基本フォルダ", self.target.remote_dir if self.target else ""),
        )
        for index, (key, label, value) in enumerate(rows):
            ttk.Label(master, text=label).grid(row=index, column=0, sticky="w", padx=6, pady=4)
            entry = ttk.Entry(master, width=40)
            entry.insert(0, value)
            entry.grid(row=index, column=1, sticky="ew", padx=6, pady=4)
            self.fields[key] = entry
        ttk.Button(master, text="参照...", command=self._browse_key).grid(row=4, column=2, padx=5)
        ttk.Label(
            master, text="秘密鍵の中身とパスワードは保存しません。空欄ならSSHの既定鍵を使います。",
        ).grid(row=6, column=0, columnspan=3, sticky="w", padx=6, pady=(3, 8))
        return self.fields["name"]

    def _browse_key(self):
        path = filedialog.askopenfilename(parent=self, title="SSH秘密鍵を選択")
        if path:
            self.fields["key_path"].delete(0, tk.END)
            self.fields["key_path"].insert(0, path)

    def validate(self):
        try:
            self.result = validate_target(
                *(self.fields[key].get() for key in (
                    "name", "host", "port", "user", "key_path", "remote_dir",
                )),
                target_id=self.target.id if self.target else None,
            )
        except ValueError as error:
            messagebox.showerror("接続先を登録できません", str(error), parent=self)
            return False
        return True
