"""Editors and generation preview for parameterized code templates."""

import copy
import tkinter as tk
from tkinter import messagebox, ttk

from circuit_lab.code_assist import CatalogError, PARAMETER_TYPES, render_template, validate_parameters
from circuit_lab.theme import THEMES


TYPE_LABELS = {
    "integer": "整数", "float": "小数", "boolean": "真偽値", "identifier": "識別子",
    "string": "文字列", "choice": "選択肢",
}


class ParameterDefinitionDialog(tk.Toplevel):
    def __init__(self, parent, parameter=None, language="python"):
        super().__init__(parent)
        self.result = None
        self.language = language
        self.title("パラメータを編集" if parameter else "パラメータを追加")
        self.geometry("510x490")
        self.transient(parent)
        self.grab_set()
        body = ttk.Frame(self, padding=10)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        parameter = parameter or {}
        self.variables = {}
        rows = (
            ("name", "置換名（例: LED_PIN）", parameter.get("name", "")),
            ("label", "表示名", parameter.get("label", "")),
            ("description", "説明", parameter.get("description", "")),
            ("type", "型", TYPE_LABELS.get(parameter.get("type"), "整数")),
            ("default", "初期値", parameter.get("default", "")),
            ("min", "最小値（数値のみ）", "" if parameter.get("min") is None else str(parameter["min"])),
            ("max", "最大値（数値のみ）", "" if parameter.get("max") is None else str(parameter["max"])),
            ("choices", "選択肢（カンマ区切り）", ", ".join(parameter.get("choices", []))),
            ("unit", "表示単位", parameter.get("unit", "")),
        )
        for index, (key, label, initial) in enumerate(rows):
            ttk.Label(body, text=label).grid(row=index, column=0, sticky="w", pady=5)
            variable = tk.StringVar(value=initial)
            self.variables[key] = variable
            if key == "type":
                widget = ttk.Combobox(body, state="readonly", values=tuple(TYPE_LABELS.values()), textvariable=variable)
            else:
                widget = ttk.Entry(body, textvariable=variable)
            widget.grid(row=index, column=1, sticky="ew", padx=(8, 0), pady=5)
        ttk.Label(body, text="文字列・選択肢は安全な文字列リテラルに変換します。\nコード片や式は入力できません。",
                  justify="left").grid(row=9, column=0, columnspan=2, sticky="w", pady=5)
        buttons = ttk.Frame(body)
        buttons.grid(row=10, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="保存", command=self._accept).pack(side="right")

    def _accept(self):
        values = {key: variable.get().strip() for key, variable in self.variables.items()}
        kind = next((key for key, label in TYPE_LABELS.items() if label == values["type"]), None)
        try:
            minimum = int(values["min"]) if kind == "integer" and values["min"] else float(values["min"]) if values["min"] else None
            maximum = int(values["max"]) if kind == "integer" and values["max"] else float(values["max"]) if values["max"] else None
        except ValueError:
            messagebox.showerror("範囲が不正です", "最小値と最大値には数値を入力してください。", parent=self)
            return
        parameter = {
            "name": values["name"], "label": values["label"], "description": values["description"],
            "type": kind, "default": values["default"], "min": minimum, "max": maximum,
            "choices": [value.strip() for value in values["choices"].split(",") if value.strip()],
            "unit": values["unit"],
        }
        try:
            validate_parameters([parameter], "{{" + parameter["name"] + "}}", "TEMPLATE", self.language)
        except CatalogError as error:
            messagebox.showerror("パラメータを保存できません", str(error), parent=self)
            return
        self.result = parameter
        self.destroy()


class ParameterManager(tk.Toplevel):
    def __init__(self, parent, parameters, language):
        super().__init__(parent)
        self.result = None
        self.parameters = copy.deepcopy(list(parameters))
        self.language = language
        self.title("ひな形のパラメータ")
        self.geometry("500x340")
        self.transient(parent)
        self.grab_set()
        body = ttk.Frame(self, padding=8)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="コードの{{NAME}}と同じ置換名を登録します。最大20件。", wraplength=470).pack(anchor="w")
        self.listbox = tk.Listbox(body, exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=6)
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        for label, command in (("追加", self._add), ("編集", self._edit), ("削除", self._delete)):
            ttk.Button(buttons, text=label, command=command).pack(side="left", padx=3)
        ttk.Button(buttons, text="完了", command=self._accept).pack(side="right", padx=3)
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(side="right", padx=3)
        self._refresh()
        colors = THEMES[parent.master.master.settings["theme"]]
        self.configure(background=colors["background"])
        self.listbox.configure(background=colors["sidebar_background"], foreground=colors["foreground"],
                               selectbackground=colors["selection"], selectforeground=colors["foreground"])

    def _refresh(self):
        self.listbox.delete(0, "end")
        for parameter in self.parameters:
            self.listbox.insert("end", f"{parameter['name']}  {parameter['label']}  [{TYPE_LABELS[parameter['type']]}]")

    def _selected_index(self):
        selected = self.listbox.curselection()
        return selected[0] if selected else None

    def _edit_parameter(self, index=None):
        if index is None and len(self.parameters) >= 20:
            messagebox.showwarning("件数の上限", "パラメータは20件までです。", parent=self)
            return
        dialog = ParameterDefinitionDialog(self, self.parameters[index] if index is not None else None, self.language)
        self.wait_window(dialog)
        self.grab_set()
        if dialog.result is None:
            return
        if any(row["name"] == dialog.result["name"] for position, row in enumerate(self.parameters) if position != index):
            messagebox.showerror("置換名の重複", "同じ置換名が既にあります。", parent=self)
            return
        if index is None:
            self.parameters.append(dialog.result)
        else:
            self.parameters[index] = dialog.result
        self._refresh()

    def _add(self):
        self._edit_parameter()

    def _edit(self):
        index = self._selected_index()
        if index is not None:
            self._edit_parameter(index)

    def _delete(self):
        index = self._selected_index()
        if index is not None:
            del self.parameters[index]
            self._refresh()

    def _accept(self):
        self.result = self.parameters
        self.destroy()


class TemplateValuesDialog(tk.Toplevel):
    def __init__(self, parent, item):
        super().__init__(parent)
        self.result = None
        self.item = item
        self.title("ひな形の値を確認")
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(820, max(600, screen_width - 80))}x{min(500, max(380, screen_height - 100))}")
        self.transient(parent)
        self.grab_set()
        body = ttk.Frame(self, padding=8)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"{item.name}  |  {item.description}", wraplength=780).pack(fill="x")
        ttk.Label(body, text=f"必要な機器: {', '.join(item.required_hardware) or 'なし'} / 使用条件: {item.usage_conditions or 'なし'}",
                  wraplength=780).pack(fill="x", pady=4)
        pane = ttk.PanedWindow(body, orient="horizontal")
        pane.pack(fill="both", expand=True)
        left, right = ttk.Frame(pane), ttk.Frame(pane)
        pane.add(left, weight=1)
        pane.add(right, weight=2)
        canvas = tk.Canvas(left, highlightthickness=0)
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        fields = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=fields, anchor="nw")
        fields.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.variables = {}
        for parameter in item.parameters:
            ttk.Label(fields, text=f"{parameter['label']} ({parameter['name']})" +
                      (f" [{parameter['unit']}]" if parameter["unit"] else ""), wraplength=190).pack(anchor="w", pady=(5, 0))
            variable = tk.StringVar(value=parameter["default"])
            self.variables[parameter["name"]] = variable
            if parameter["type"] == "boolean":
                widget = ttk.Combobox(fields, state="readonly", values=("true", "false"), textvariable=variable)
            elif parameter["type"] == "choice":
                widget = ttk.Combobox(fields, state="readonly", values=parameter["choices"], textvariable=variable)
            else:
                widget = ttk.Entry(fields, textvariable=variable)
            widget.pack(fill="x", padx=(0, 8))
            if parameter["description"]:
                ttk.Label(fields, text=parameter["description"], wraplength=190).pack(anchor="w")
            variable.trace_add("write", lambda *_: self._refresh())
        ttk.Label(right, text="生成前プレビュー（自動実行しません）").pack(anchor="w")
        self.preview = tk.Text(right, wrap="none", state="disabled")
        self.preview.pack(fill="both", expand=True)
        self.status = ttk.Label(body, text="")
        self.status.pack(fill="x", pady=(4, 0))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(side="right", padx=4)
        self.create_button = ttk.Button(buttons, text="新規ファイルに作成", command=self._accept)
        self.create_button.pack(side="right")
        colors = THEMES[parent.master.settings["theme"]]
        self.configure(background=colors["background"])
        canvas.configure(background=colors["sidebar_background"])
        self.preview.configure(background=colors["editor_background"], foreground=colors["foreground"],
                               insertbackground=colors["foreground"], selectbackground=colors["selection"])
        self._refresh()

    def _refresh(self):
        try:
            self.generated = render_template(self.item, {key: variable.get() for key, variable in self.variables.items()})
        except CatalogError as error:
            self.generated = None
            self.status.configure(text=str(error))
            self.create_button.configure(state="disabled")
            self.preview.configure(state="normal")
            self.preview.delete("1.0", "end")
            self.preview.configure(state="disabled")
            return
        self.status.configure(text="値を確認して新規ファイルに作成してください。")
        self.create_button.configure(state="normal")
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", self.generated)
        self.preview.configure(state="disabled")

    def _accept(self):
        if self.generated is not None:
            self.result = self.generated
            self.destroy()
