"""Small modal forms for user code items, categories, and import conflicts."""

import copy
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from circuit_lab.code_assist import CatalogError
from circuit_lab.theme import THEMES
from circuit_lab.user_library import SECRET_PATTERN


TARGET_OPTIONS = (
    ("このPC（Python）", ("python",)),
    ("Raspberry Pi", ("pi",)),
    ("このPCとPi", ("python", "pi")),
    ("Arduino", ("arduino",)),
)
KIND_OPTIONS = (("命令", "COMMAND"), ("コード片", "SNIPPET"), ("ひな形", "TEMPLATE"))
LEVEL_OPTIONS = (("初級", "beginner"), ("中級", "intermediate"), ("上級", "advanced"))
VERIFY_OPTIONS = (("未検証", "unverified"), ("コード確認済み", "software_checked"),
                  ("実機確認済み", "hardware_verified"))


def _label_for(options, value):
    return next((label for label, option in options if option == value), options[0][0])


def _value_for(options, label):
    return next((value for text, value in options if text == label), None)


def _split_list(value):
    return [part.strip() for part in value.split(",") if part.strip()]


class ItemDialog(tk.Toplevel):
    def __init__(self, parent, categories, mode, item=None, selected_code=None):
        super().__init__(parent)
        self.result = None
        self.item_id = item.id if item else None
        self.category_ids = tuple(categories)
        self.title("マイライブラリの項目を編集" if item else "マイライブラリに登録")
        width = min(900, max(650, self.winfo_screenwidth() - 80))
        height = min(520, max(420, self.winfo_screenheight() - 90))
        self.geometry(f"{width}x{height}")
        self.minsize(min(650, width), min(420, height))
        self.transient(parent)
        self.grab_set()

        main = ttk.Frame(self, padding=8)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=2)
        main.rowconfigure(0, weight=1)
        left = ttk.Frame(main)
        right = ttk.Frame(main)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(5, weight=1)
        right.columnconfigure(0, weight=1)

        self.name = tk.StringVar(value=item.name if item else "")
        self.kind = tk.StringVar(value=_label_for(KIND_OPTIONS, item.kind) if item else "コード片")
        default_targets = item.targets if item else ("arduino",) if mode == "arduino" else ("pi",) if mode == "pi" else ("python",)
        self.targets = tk.StringVar(value=_label_for(TARGET_OPTIONS, tuple(default_targets)))
        self.level = tk.StringVar(value=_label_for(LEVEL_OPTIONS, item.level) if item else "初級")
        self.verification = tk.StringVar(value=_label_for(VERIFY_OPTIONS, item.verification) if item else "未検証")
        self.tags = tk.StringVar(value=", ".join(item.tags) if item else "")
        self.libraries = tk.StringVar(value=", ".join(item.required_libraries) if item else "")
        self.hardware = tk.StringVar(value=", ".join(item.required_hardware) if item else "")
        self.confirmed = tk.BooleanVar(value=False)
        self.parameters = copy.deepcopy(list(item.parameters)) if item else []

        def entry_row(row, label, variable, values=None):
            ttk.Label(left, text=label).grid(row=row * 2, column=0, sticky="w", pady=(3, 0))
            widget = (ttk.Combobox(left, textvariable=variable, state="readonly", values=values)
                      if values else ttk.Entry(left, textvariable=variable))
            widget.grid(row=row * 2 + 1, column=0, sticky="ew")
            return widget

        left.columnconfigure(0, weight=1)
        entry_row(0, "名称", self.name)
        entry_row(1, "種類", self.kind, [label for label, _ in KIND_OPTIONS])
        entry_row(2, "対象機器", self.targets, [label for label, _ in TARGET_OPTIONS])
        ttk.Label(left, text="分類").grid(row=6, column=0, sticky="w", pady=(3, 0))
        self.category = ttk.Combobox(left, state="readonly", values=list(categories.values()))
        self.category.grid(row=7, column=0, sticky="ew")
        selected_category = item.category_id if item else "std:basic"
        self.category.current(self.category_ids.index(selected_category) if selected_category in self.category_ids else 0)
        entry_row(4, "難易度", self.level, [label for label, _ in LEVEL_OPTIONS])
        entry_row(5, "検証状態", self.verification, [label for label, _ in VERIFY_OPTIONS])
        entry_row(6, "タグ（カンマ区切り）", self.tags)
        entry_row(7, "必要なライブラリ（カンマ区切り）", self.libraries)
        entry_row(8, "必要な機器（カンマ区切り）", self.hardware)
        ttk.Button(left, text="ひな形のパラメータを編集...", command=self._edit_parameters).grid(
            row=18, column=0, sticky="ew", pady=(6, 0),
        )

        ttk.Label(right, text="説明").grid(row=0, column=0, sticky="w")
        self.description = tk.Text(right, height=3, wrap="word", undo=True)
        self.description.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self.description.insert("1.0", item.description if item else "")
        ttk.Label(right, text="使用条件・配線の注意").grid(row=2, column=0, sticky="w")
        self.conditions = tk.Text(right, height=3, wrap="word", undo=True)
        self.conditions.grid(row=3, column=0, sticky="ew", pady=(0, 4))
        self.conditions.insert("1.0", item.usage_conditions if item else "")
        ttk.Label(right, text="コード（登録だけでは実行しません）").grid(row=4, column=0, sticky="w")
        code_frame = ttk.Frame(right)
        code_frame.grid(row=5, column=0, sticky="nsew")
        self.code = tk.Text(code_frame, wrap="none", undo=True)
        scroll = ttk.Scrollbar(code_frame, orient="vertical", command=self.code.yview)
        self.code.configure(yscrollcommand=scroll.set)
        self.code.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.code.insert("1.0", selected_code if selected_code is not None else item.code if item else "")

        bottom = ttk.Frame(self, padding=(8, 0, 8, 8))
        bottom.pack(fill="x")
        ttk.Checkbutton(bottom, text="秘密鍵・パスワード・トークンを含まないことを確認", variable=self.confirmed).pack(side="left")
        ttk.Button(bottom, text="保存", command=self._accept).pack(side="right", padx=4)
        ttk.Button(bottom, text="キャンセル", command=self.destroy).pack(side="right")
        self._theme(parent.master.settings["theme"])
        self.focus_set()

    def _theme(self, theme_name):
        colors = THEMES[theme_name]
        self.configure(background=colors["background"])
        for widget in (self.description, self.conditions, self.code):
            widget.configure(background=colors["editor_background"], foreground=colors["foreground"],
                             insertbackground=colors["foreground"], selectbackground=colors["selection"])

    def _edit_parameters(self):
        if _value_for(KIND_OPTIONS, self.kind.get()) != "TEMPLATE":
            messagebox.showinfo("パラメータ", "種類を「ひな形」にしてから設定してください。", parent=self)
            return
        from circuit_lab.template_dialogs import ParameterManager

        language = "arduino_cpp" if _value_for(TARGET_OPTIONS, self.targets.get()) == ("arduino",) else "python"
        dialog = ParameterManager(self, self.parameters, language)
        self.wait_window(dialog)
        self.grab_set()
        if dialog.result is not None:
            self.parameters = dialog.result

    def _accept(self):
        if not self.confirmed.get():
            messagebox.showwarning("登録の確認", "コードに秘密情報がないことを確認してください。", parent=self)
            return
        code = self.code.get("1.0", "end-1c")
        if not self.name.get().strip() or not code.strip() or self.category.current() < 0:
            messagebox.showwarning("入力を確認", "名称、分類、コードを入力してください。", parent=self)
            return
        if SECRET_PATTERN.search(code) and not messagebox.askyesno(
            "秘密情報を確認", "秘密鍵・パスワード・トークンに見える文字があります。保存前に内容を再確認しましたか？", parent=self,
        ):
            return
        targets = _value_for(TARGET_OPTIONS, self.targets.get())
        fields = {
            "name": self.name.get().strip(), "description": self.description.get("1.0", "end-1c").strip(),
            "targets": list(targets), "language": "arduino_cpp" if targets == ("arduino",) else "python",
            "kind": _value_for(KIND_OPTIONS, self.kind.get()),
            "category_id": self.category_ids[self.category.current()],
            "tags": _split_list(self.tags.get()), "code": code,
            "required_libraries": _split_list(self.libraries.get()),
            "required_hardware": _split_list(self.hardware.get()),
            "usage_conditions": self.conditions.get("1.0", "end-1c").strip(),
            "verification": _value_for(VERIFY_OPTIONS, self.verification.get()),
            "level": _value_for(LEVEL_OPTIONS, self.level.get()),
            "parameters": copy.deepcopy(self.parameters),
        }
        try:
            self.master.user_library.validate_draft(fields, self.item_id)
        except CatalogError as error:
            messagebox.showerror("項目を保存できません", str(error), parent=self)
            return
        self.result = fields
        self.destroy()


class CategoryManager(tk.Toplevel):
    def __init__(self, parent, library, changed):
        super().__init__(parent)
        self.library = library
        self.changed = changed
        self.title("マイカテゴリーの管理")
        self.geometry("430x330")
        self.transient(parent)
        self.grab_set()
        body = ttk.Frame(self, padding=8)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="標準カテゴリーは編集できません。項目を移動してから削除できます。").pack(anchor="w")
        self.listbox = tk.Listbox(body, exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=6)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        for label, command in (("追加", self._add), ("名前変更", self._rename), ("削除", self._delete), ("閉じる", self.destroy)):
            ttk.Button(buttons, text=label, command=command).pack(side="left", padx=3)
        self._refresh()
        colors = THEMES[parent.master.settings["theme"]]
        self.configure(background=colors["background"])
        self.listbox.configure(background=colors["sidebar_background"], foreground=colors["foreground"],
                               selectbackground=colors["selection"], selectforeground=colors["foreground"])

    def _refresh(self):
        self.ids = [row["id"] for row in self.library.data["categories"]]
        self.listbox.delete(0, "end")
        for row in self.library.data["categories"]:
            self.listbox.insert("end", row["name"])

    def _selected_id(self):
        selected = self.listbox.curselection()
        return self.ids[selected[0]] if selected else None

    def _run(self, action):
        try:
            action()
        except (CatalogError, OSError) as error:
            messagebox.showerror("カテゴリーを変更できません", str(error), parent=self)
            return
        self._refresh()
        self.changed()

    def _add(self):
        name = simpledialog.askstring("カテゴリーを追加", "新しいカテゴリー名", parent=self)
        if name and name.strip():
            self._run(lambda: self.library.create_category(name.strip()))

    def _rename(self):
        category_id = self._selected_id()
        if not category_id:
            return
        old_name = self.library.categories[category_id]
        name = simpledialog.askstring("名前変更", "新しいカテゴリー名", initialvalue=old_name, parent=self)
        if name and name.strip():
            self._run(lambda: self.library.rename_category(category_id, name.strip()))

    def _delete(self):
        category_id = self._selected_id()
        if not category_id:
            return
        affected = sum(row["category_id"] == category_id for row in self.library.data["items"])
        replacement = None
        if affected:
            options = [(key, name) for key, name in self.library.categories.items() if key != category_id]
            destination = DestinationDialog(self, options, affected)
            self.wait_window(destination)
            self.grab_set()
            replacement = destination.result
            if replacement is None:
                return
        elif not messagebox.askyesno("カテゴリーを削除", "このカテゴリーを削除しますか？", parent=self):
            return
        self._run(lambda: self.library.delete_category(category_id, replacement))


class DestinationDialog(tk.Toplevel):
    def __init__(self, parent, options, count):
        super().__init__(parent)
        self.result = None
        self.ids = [key for key, _name in options]
        self.title("項目の移動先")
        self.transient(parent)
        self.grab_set()
        body = ttk.Frame(self, padding=10)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"{count}件の項目を移す分類を選んでください。").pack(anchor="w")
        self.choice = ttk.Combobox(body, state="readonly", values=[name for _key, name in options])
        self.choice.pack(fill="x", pady=8)
        self.choice.current(0)
        ttk.Button(body, text="移動して削除", command=self._accept).pack(side="right")
        ttk.Button(body, text="キャンセル", command=self.destroy).pack(side="right", padx=5)

    def _accept(self):
        if self.choice.current() >= 0:
            self.result = self.ids[self.choice.current()]
            self.destroy()


class ImportConflictDialog(tk.Toplevel):
    def __init__(self, parent, incoming, conflicts):
        super().__init__(parent)
        self.result = None
        self.conflicts = tuple(conflicts)
        self.actions = {item_id: "skip" for item_id in conflicts}
        self.names = {row["id"]: row["name"] for row in incoming["categories"] + incoming["items"]}
        self.title("重複するIDの処理")
        self.geometry("600x380")
        self.transient(parent)
        self.grab_set()
        body = ttk.Frame(self, padding=8)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="重複項目を確認してください。初期設定はスキップです。").pack(anchor="w")
        self.listbox = tk.Listbox(body, exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=6)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        for label, command in (("選択をスキップ", lambda: self._set_selected("skip")),
                               ("選択を複製", lambda: self._set_selected("duplicate")),
                               ("選択を上書き", lambda: self._set_selected("overwrite")),
                               ("全件を複製", self._duplicate_all)):
            ttk.Button(buttons, text=label, command=command).pack(side="left", padx=2)
        footer = ttk.Frame(body)
        footer.pack(fill="x", pady=(8, 0))
        ttk.Button(footer, text="取込を続ける", command=self._accept).pack(side="right")
        ttk.Button(footer, text="キャンセル", command=self.destroy).pack(side="right", padx=5)
        self._refresh()
        colors = THEMES[parent.master.settings["theme"]]
        self.configure(background=colors["background"])
        self.listbox.configure(background=colors["sidebar_background"], foreground=colors["foreground"],
                               selectbackground=colors["selection"], selectforeground=colors["foreground"])

    def _refresh(self):
        selected = self.listbox.curselection()
        self.listbox.delete(0, "end")
        labels = {"skip": "スキップ", "duplicate": "複製", "overwrite": "上書き"}
        for item_id in self.conflicts:
            self.listbox.insert("end", f"[{labels[self.actions[item_id]]}] {self.names[item_id]}  ({item_id})")
        if selected:
            self.listbox.selection_set(selected[0])

    def _set_selected(self, action):
        selected = self.listbox.curselection()
        if not selected:
            return
        item_id = self.conflicts[selected[0]]
        if action == "overwrite" and not messagebox.askyesno(
            "個別に上書き", f"{self.names[item_id]}（{item_id}）を上書きしますか？", parent=self,
        ):
            return
        self.actions[item_id] = action
        self._refresh()

    def _duplicate_all(self):
        for item_id in self.conflicts:
            self.actions[item_id] = "duplicate"
        self._refresh()

    def _accept(self):
        self.result = dict(self.actions)
        self.destroy()
