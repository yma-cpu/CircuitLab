"""On-demand standard and user code assist palette."""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from circuit_lab.code_assist import CatalogError, insertion_text, render_template, search_items
from circuit_lab.theme import THEMES


TARGET_LABELS = {"python": "このPC（Python）", "pi": "Raspberry Pi", "arduino": "Arduino"}
KIND_LABELS = {"COMMAND": "命令", "SNIPPET": "コード片", "TEMPLATE": "ひな形"}
LEVEL_LABELS = {"beginner": "初級", "intermediate": "中級", "advanced": "上級"}
GUIDE_STEPS = {
    "python": ("初級: 買い物の合計と税込み → 点数で判定する", "中級: テキストを新規ファイルに保存 → CSV測定値の平均を計算", "上級: 支出CSVを集計する → JSONでタスクを記録"),
    "arduino": ("初級: 内蔵LEDを点滅 → ボタンの状態を読む", "中級: 待たずにLEDを点滅 → つまみでLEDの明るさを調整", "上級: ボタンを押した回数を表示 → LEDと通信を別周期で動かす"),
    "pi": ("初級: PiのLEDを3秒だけ点灯 → Piのボタンを10回確認", "中級: PiのボタンでLEDを操作 → 人感センサーでLEDを点灯", "上級: ボタンを押した時間を測る → 人感イベントをCSVに記録"),
}
VERIFICATION_LABELS = {
    "unverified": "未検証", "software_checked": "コード確認済み・実機未検証",
    "hardware_verified": "実機検証済み",
}


class AssistWindow(tk.Toplevel):
    def __init__(self, parent, categories, items, on_insert, on_close, user_library=None):
        super().__init__(parent)
        self.user_library = user_library
        self.categories = user_library.categories if user_library is not None else categories
        self.items = items
        self.all_items = user_library.items if user_library is not None else items
        self.on_insert = on_insert
        self.on_close = on_close
        self.visible_items = ()
        self.title("ASSIST — コード辞書")
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        self.geometry(f"{min(850, max(500, screen_width - 80))}x{min(520, max(360, screen_height - 100))}")
        self.minsize(min(500, screen_width), min(330, screen_height))
        self.protocol("WM_DELETE_WINDOW", self.close)

        filters = ttk.Frame(self, padding=6)
        filters.pack(fill="x")
        ttk.Label(filters, text="検索").pack(side="left")
        self.query = tk.StringVar()
        entry = ttk.Entry(filters, textvariable=self.query, width=24)
        entry.pack(side="left", fill="x", expand=True, padx=(4, 8))
        self.query.trace_add("write", lambda *_: self.refresh())
        self.target_filter = ttk.Combobox(filters, state="readonly", width=17,
                                           values=("すべての対象", *TARGET_LABELS.values()))
        self.target_filter.set(TARGET_LABELS[parent.mode])
        self.target_filter.pack(side="left", padx=3)
        self.target_filter.bind("<<ComboboxSelected>>", self.refresh)
        self.kind_filter = ttk.Combobox(filters, state="readonly", width=9,
                                         values=("すべての種類", *KIND_LABELS.values()))
        self.kind_filter.current(0)
        self.kind_filter.pack(side="left", padx=3)
        self.kind_filter.bind("<<ComboboxSelected>>", self.refresh)

        self.pane = ttk.PanedWindow(self, orient="horizontal")
        self.pane.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        left = ttk.Frame(self.pane)
        right = ttk.Frame(self.pane)
        self.pane.add(left, weight=1)
        self.pane.add(right, weight=2)
        self.source_filter = ttk.Combobox(
            left, state="readonly" if user_library is not None else "disabled",
            values=("標準", "マイライブラリ", "お気に入り"),
        )
        self.source_filter.current(0)
        self.source_filter.pack(fill="x", pady=(0, 4))
        self.source_filter.bind("<<ComboboxSelected>>", self.refresh)
        self.category_ids = tuple(self.categories)
        self.category_filter = ttk.Combobox(left, state="readonly", values=("すべての分類", *self.categories.values()))
        self.category_filter.current(0)
        self.category_filter.pack(fill="x", pady=(0, 4))
        self.category_filter.bind("<<ComboboxSelected>>", self.refresh)
        self.level_filter = ttk.Combobox(left, state="readonly", values=("すべての難易度", *LEVEL_LABELS.values()))
        self.level_filter.current(0)
        self.level_filter.pack(fill="x", pady=(0, 4))
        self.level_filter.bind("<<ComboboxSelected>>", self.refresh)
        listing = ttk.Frame(left)
        listing.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(listing, exportselection=False)
        list_scroll = ttk.Scrollbar(listing, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=list_scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        list_scroll.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self._select)
        self.listbox.bind("<Double-1>", lambda _event: self.insert_selected())
        self.details = ttk.Label(right, text="", justify="left", wraplength=430)
        self.details.pack(fill="x", padx=8, pady=(4, 6))
        right.bind("<Configure>", lambda event: self.details.configure(wraplength=max(180, event.width - 16)))
        preview_frame = ttk.Frame(right)
        preview_frame.pack(fill="both", expand=True)
        self.preview = tk.Text(preview_frame, wrap="none", height=8, state="disabled")
        preview_scroll = ttk.Scrollbar(preview_frame, orient="vertical", command=self.preview.yview)
        self.preview.configure(yscrollcommand=preview_scroll.set)
        self.preview.pack(side="left", fill="both", expand=True)
        preview_scroll.pack(side="right", fill="y")
        controls = ttk.Frame(self, padding=(6, 0, 6, 6))
        controls.pack(fill="x")
        self.status = ttk.Label(controls, text="標準辞書は読み取り専用です。")
        self.status.pack(side="left")
        self.insert_button = ttk.Button(controls, text="挿入", command=self.insert_selected)
        self.insert_button.pack(side="right", padx=(4, 0))
        ttk.Button(controls, text="閉じる", command=self.close).pack(side="right")
        ttk.Button(controls, text="学び方", command=self.show_learning_guide).pack(side="right", padx=4)
        self.clone_button = ttk.Button(controls, text="複製", command=self.clone_selected)
        self.clone_button.pack(side="right", padx=4)
        self.favorite_button = ttk.Button(controls, text="☆ お気に入り", command=self.toggle_favorite)
        self.favorite_button.pack(side="right")

        self.menu = tk.Menu(self)
        self.library_menu = tk.Menu(self.menu, tearoff=False)
        self.library_menu.add_command(label="新規登録...", command=self.create_item)
        self.library_menu.add_command(label="選択項目を編集...", command=self.edit_selected)
        self.library_menu.add_command(label="選択項目を削除...", command=self.delete_selected)
        self.library_menu.add_separator()
        self.library_menu.add_command(label="マイカテゴリーを管理...", command=self.manage_categories)
        self.library_menu.add_command(label="JSONをインポート...", command=self.import_library)
        self.library_menu.add_command(label="JSONをエクスポート...", command=self.export_library)
        self.menu.add_cascade(label="マイライブラリ", menu=self.library_menu)
        self.configure(menu=self.menu)
        self.refresh()
        self.set_theme(parent.settings["theme"])
        entry.focus_set()

    def _selected(self):
        selection = self.listbox.curselection()
        return self.visible_items[selection[0]] if selection else None

    def refresh(self, _event=None, select_id=None):
        previous = self._selected()
        target = next((key for key, label in TARGET_LABELS.items() if label == self.target_filter.get()), None)
        kind = next((key for key, label in KIND_LABELS.items() if label == self.kind_filter.get()), None)
        category = self.category_ids[self.category_filter.current() - 1] if self.category_filter.current() > 0 else None
        level = next((key for key, label in LEVEL_LABELS.items() if label == self.level_filter.get()), None)
        source = self.source_filter.get()
        if source == "マイライブラリ":
            source_items = tuple(item for item in self.all_items if item.id.startswith("user:"))
        elif source == "お気に入り":
            favorites = self.user_library.favorites if self.user_library is not None else frozenset()
            source_items = tuple(item for item in self.all_items if item.id in favorites)
        else:
            source_items = self.items
        self.visible_items = search_items(source_items, self.categories, self.query.get(), target, kind, category, level)
        self.listbox.delete(0, "end")
        for item in self.visible_items:
            self.listbox.insert("end", f"{item.name}  [{LEVEL_LABELS[item.level]}・{KIND_LABELS[item.kind]}]")
        if self.visible_items:
            desired = select_id or (previous.id if previous else None)
            index = next((i for i, item in enumerate(self.visible_items) if item.id == desired), 0)
            self.listbox.selection_set(index)
        self._select()
        self.status.configure(text=f"{len(self.visible_items)}件表示 / {source} {len(source_items)}件 / 全{len(self.all_items)}件")

    def refresh_library_data(self, select_id=None):
        if self.user_library is None:
            return
        old_category = self.category_ids[self.category_filter.current() - 1] if self.category_filter.current() > 0 else None
        self.categories = self.user_library.categories
        self.all_items = self.user_library.items
        self.category_ids = tuple(self.categories)
        self.category_filter.configure(values=("すべての分類", *self.categories.values()))
        self.category_filter.current(self.category_ids.index(old_category) + 1 if old_category in self.category_ids else 0)
        self.refresh(select_id=select_id)

    def _select(self, _event=None):
        item = self._selected()
        if item is None:
            self.details.configure(text="項目がありません。")
            self.insert_button.configure(state="disabled")
            self._update_actions(None)
            self._set_preview("")
            return
        self.details.configure(text=(
            f"{item.name}  /  {LEVEL_LABELS[item.level]}  /  {KIND_LABELS[item.kind]}  /  {self.categories[item.category_id]}\n"
            f"対象: {', '.join(TARGET_LABELS[target] for target in item.targets)}\n"
            f"検証: {VERIFICATION_LABELS[item.verification]}\n"
            f"{item.description}\n"
            f"必要なライブラリ: {', '.join(item.required_libraries) or 'なし'}\n"
            f"必要な機器: {', '.join(item.required_hardware) or 'なし'}\n"
            f"使用条件: {item.usage_conditions or 'なし'}"
        ))
        self.insert_button.configure(text="新規ファイルに作成" if item.kind == "TEMPLATE" else "カーソル位置に挿入",
                                     state="normal" if self.master.mode in item.targets else "disabled")
        self._update_actions(item)
        if item.kind == "TEMPLATE" and item.parameters:
            self._set_preview(render_template(item, {parameter["name"]: parameter["default"] for parameter in item.parameters}))
        elif self.master.mode in item.targets:
            editor = self.master.editor.text
            cursor = editor.index("insert")
            prefix = editor.get(f"{cursor} linestart", cursor)
            self._set_preview(insertion_text(item, self.master.mode, prefix))
        else:
            self._set_preview(item.code)

    def _update_actions(self, item):
        available = self.user_library is not None
        user_item = bool(item and item.id.startswith("user:"))
        self.clone_button.configure(state="normal" if available and item else "disabled")
        self.favorite_button.configure(
            text="★ お気に入り" if available and item and item.id in self.user_library.favorites else "☆ お気に入り",
            state="normal" if available and item else "disabled",
        )
        for label in ("新規登録...", "マイカテゴリーを管理...", "JSONをインポート...", "JSONをエクスポート..."):
            self.library_menu.entryconfigure(label, state="normal" if available else "disabled")
        for label in ("選択項目を編集...", "選択項目を削除..."):
            self.library_menu.entryconfigure(label, state="normal" if available and user_item else "disabled")

    def _set_preview(self, content):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", content)
        self.preview.configure(state="disabled")

    def show_learning_guide(self):
        steps = GUIDE_STEPS[self.master.mode]
        messagebox.showinfo(
            "コードアシストの学び方",
            "難易度を初級→中級→上級の順に選びます。\n"
            "例を新規ファイルに作り、値を変えてから保存・実行してください。\n\n"
            + "\n".join(steps)
            + "\n\n機器の例は必要な配線・電圧・ライブラリを先に確認してください。",
            parent=self,
        )

    def insert_selected(self):
        item = self._selected()
        if item is None:
            return
        try:
            editor = self.master.editor.text
            cursor = editor.index("insert")
            prefix = editor.get(f"{cursor} linestart", cursor)
            if item.kind == "TEMPLATE" and item.parameters:
                if self.master.mode not in item.targets:
                    raise CatalogError("現在の対象機器ではこのひな形を作成できません。")
                from circuit_lab.template_dialogs import TemplateValuesDialog

                dialog = TemplateValuesDialog(self, item)
                self.wait_window(dialog)
                if dialog.result is None:
                    return
                code = dialog.result
            else:
                code = insertion_text(item, self.master.mode, prefix)
        except CatalogError as error:
            messagebox.showwarning("挿入できません", str(error), parent=self)
            return
        if self.on_insert(item, code):
            self.status.configure(text=f"{item.name} を挿入しました。")

    def _library_error(self, error):
        messagebox.showerror("マイライブラリ", str(error), parent=self)

    def _show_user_item(self, item_id):
        self.source_filter.set("マイライブラリ")
        self.target_filter.set("すべての対象")
        self.kind_filter.current(0)
        self.category_filter.current(0)
        self.level_filter.current(0)
        self.query.set("")
        self.refresh_library_data(select_id=item_id)

    def create_item(self, selected_code=None, mode=None):
        if self.user_library is None:
            return
        from circuit_lab.user_library_dialogs import ItemDialog

        dialog = ItemDialog(self, self.categories, mode or self.master.mode, selected_code=selected_code)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        try:
            item_id = self.user_library.create_item(dialog.result)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self._show_user_item(item_id)

    def create_from_selection(self, code):
        self.create_item(selected_code=code, mode=self.master.mode)

    def edit_selected(self):
        item = self._selected()
        if self.user_library is None or item is None or not item.id.startswith("user:"):
            return
        from circuit_lab.user_library_dialogs import ItemDialog

        dialog = ItemDialog(self, self.categories, self.master.mode, item=item)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        try:
            self.user_library.edit_item(item.id, dialog.result)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self.refresh_library_data(select_id=item.id)

    def clone_selected(self):
        item = self._selected()
        if self.user_library is None or item is None:
            return
        try:
            item_id = self.user_library.clone_item(item)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self._show_user_item(item_id)

    def delete_selected(self):
        item = self._selected()
        if self.user_library is None or item is None or not item.id.startswith("user:"):
            return
        if not messagebox.askyesno("項目を削除", f"「{item.name}」をマイライブラリから削除しますか？", parent=self):
            return
        try:
            self.user_library.delete_item(item.id)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self.refresh_library_data()

    def toggle_favorite(self):
        item = self._selected()
        if self.user_library is None or item is None:
            return
        try:
            self.user_library.toggle_favorite(item.id)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self.refresh_library_data(select_id=item.id)

    def manage_categories(self):
        if self.user_library is None:
            return
        from circuit_lab.user_library_dialogs import CategoryManager

        dialog = CategoryManager(self, self.user_library, self.refresh_library_data)
        self.wait_window(dialog)

    def import_library(self):
        if self.user_library is None:
            return
        from circuit_lab.user_library_dialogs import ImportConflictDialog

        selected = filedialog.askopenfilename(parent=self, title="ユーザー辞書JSONを選択", filetypes=(("JSON", "*.json"),))
        if not selected:
            return
        try:
            incoming, conflicts = self.user_library.preview_import(selected)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        if not messagebox.askyesno(
            "インポートを確認", f"{len(incoming['items'])}件の項目と{len(incoming['categories'])}件の分類を取り込みます。\n"
            "秘密鍵・パスワード・トークンが含まれていないか確認しましたか？\nコードは実行しません。",
            parent=self,
        ):
            return
        resolutions = {}
        if conflicts:
            dialog = ImportConflictDialog(self, incoming, conflicts)
            self.wait_window(dialog)
            if dialog.result is None:
                return
            resolutions = dialog.result
        try:
            self.user_library.import_payload(incoming, resolutions)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self.source_filter.set("マイライブラリ")
        self.refresh_library_data()
        self.status.configure(text="インポートが完了しました。")

    def export_library(self):
        if self.user_library is None:
            return
        selected = filedialog.asksaveasfilename(
            parent=self, title="ユーザー辞書を保存", initialfile="circuitlab-user-library.json",
            defaultextension=".json", filetypes=(("JSON", "*.json"),),
        )
        if not selected:
            return
        from pathlib import Path
        destination = Path(selected)
        if destination.exists() and not messagebox.askyesno("ファイルを上書き", f"{destination.name} を上書きしますか？", parent=self):
            return
        try:
            self.user_library.export_to(destination)
        except (CatalogError, OSError) as error:
            self._library_error(error)
            return
        self.status.configure(text="マイライブラリをエクスポートしました。")

    def set_theme(self, theme_name):
        colors = THEMES[theme_name]
        self.configure(background=colors["background"])
        for menu in (self.menu, self.library_menu):
            menu.configure(background=colors["background"], foreground=colors["foreground"],
                           activebackground=colors["accent"], activeforeground=colors["background"])
        self.listbox.configure(background=colors["sidebar_background"], foreground=colors["foreground"],
                               selectbackground=colors["selection"], selectforeground=colors["foreground"],
                               highlightthickness=0)
        self.preview.configure(background=colors["editor_background"], foreground=colors["foreground"],
                               selectbackground=colors["selection"], insertbackground=colors["foreground"],
                               highlightthickness=0)

    def close(self):
        self.on_close()
        self.destroy()
