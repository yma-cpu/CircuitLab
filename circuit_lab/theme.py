from tkinter import ttk


THEMES = {
    "light": {
        "background": "#f3f4f6",
        "header_background": "#e5e7eb",
        "toolbar_background": "#e9ebef",
        "sidebar_background": "#eef0f3",
        "console_background": "#ffffff",
        "button_background": "#e1e4e8",
        "muted": "#4b5563",
        "accent": "#557f9c",
        "foreground": "#1f2937",
        "editor_background": "#ffffff",
        "gutter_background": "#f0f0f0",
        "gutter_foreground": "#666666",
        "selection": "#c7d2fe",
        "keyword": "#7c3aed",
        "string": "#15803d",
        "comment": "#6b7280",
        "preprocessor": "#7c3aed",
    },
    "dark": {
        "background": "#20252b",
        "header_background": "#15191e",
        "toolbar_background": "#343b44",
        "sidebar_background": "#292f36",
        "console_background": "#13181d",
        "button_background": "#444e58",
        "muted": "#aab4bf",
        "accent": "#557f9c",
        "foreground": "#eeeeee",
        "editor_background": "#20252b",
        "gutter_background": "#292f36",
        "gutter_foreground": "#aab4bf",
        "selection": "#557f9c",
        "keyword": "#c4b5fd",
        "string": "#86efac",
        "comment": "#9ca3af",
        "preprocessor": "#93c5fd",
    },
}


def apply_theme(root, editor, console, tree, theme_name, serial_text=None):
    colors = THEMES[theme_name]
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background=colors["background"])
    style.configure("TLabel", background=colors["background"], foreground=colors["foreground"])
    style.configure("Header.TFrame", background=colors["header_background"])
    style.configure("Header.TLabel", background=colors["header_background"], foreground=colors["foreground"])
    style.configure("Brand.TLabel", background=colors["header_background"], foreground=colors["foreground"], font=("TkDefaultFont", 11, "bold"))
    style.configure("Toolbar.TFrame", background=colors["toolbar_background"])
    style.configure("Toolbar.TLabel", background=colors["toolbar_background"], foreground=colors["muted"])
    style.configure("Sidebar.TFrame", background=colors["sidebar_background"])
    style.configure("Sidebar.TLabel", background=colors["sidebar_background"], foreground=colors["muted"])
    style.configure("Console.TFrame", background=colors["console_background"])
    style.configure("Console.TLabel", background=colors["console_background"], foreground=colors["muted"])
    style.configure("TButton", background=colors["button_background"], foreground=colors["foreground"], padding=(8, 3))
    style.map("TButton", background=[("active", colors["accent"])])
    style.configure("TPanedwindow", background=colors["background"])
    style.configure("TNotebook", background=colors["console_background"], borderwidth=0)
    style.configure(
        "TNotebook.Tab", background=colors["button_background"],
        foreground=colors["foreground"], padding=(8, 3),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", colors["console_background"])],
        foreground=[("selected", colors["foreground"])],
    )
    style.configure(
        "TCheckbutton", background=colors["console_background"],
        foreground=colors["foreground"],
    )
    style.map("TCheckbutton", background=[("active", colors["console_background"])])
    style.configure(
        "TEntry", fieldbackground=colors["button_background"],
        foreground=colors["foreground"], insertcolor=colors["foreground"],
    )
    style.configure("Treeview", background=colors["sidebar_background"], foreground=colors["foreground"], fieldbackground=colors["sidebar_background"])
    style.map("Treeview", background=[("selected", colors["selection"])], foreground=[("selected", colors["foreground"])])
    style.configure(
        "TCombobox", background=colors["button_background"],
        fieldbackground=colors["button_background"], foreground=colors["foreground"],
        selectbackground=colors["button_background"], selectforeground=colors["foreground"],
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", colors["button_background"])],
        foreground=[("readonly", colors["foreground"])],
        selectbackground=[("readonly", colors["button_background"])],
        selectforeground=[("readonly", colors["foreground"])],
    )
    root.option_add("*TCombobox*Listbox.background", colors["button_background"])
    root.option_add("*TCombobox*Listbox.foreground", colors["foreground"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", colors["foreground"])
    root.configure(background=colors["background"])
    editor.text.configure(
        background=colors["editor_background"], foreground=colors["foreground"],
        insertbackground=colors["foreground"], selectbackground=colors["selection"],
    )
    editor.lines.configure(background=colors["gutter_background"])
    editor.gutter_foreground = colors["gutter_foreground"]
    editor.schedule_line_redraw()
    console.configure(
        background=colors["console_background"], foreground=colors["foreground"],
        selectbackground=colors["selection"],
    )
    if serial_text is not None:
        serial_text.configure(
            background=colors["console_background"], foreground=colors["foreground"],
            selectbackground=colors["selection"],
        )
    tree.configure(style="Treeview")
