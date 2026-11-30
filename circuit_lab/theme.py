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
        "border": "#d1d5db",
        "warning": "#b91c1c",
        "led_off": "#6b7280", "led_checking": "#a16207",
        "led_ready": "#15803d", "led_error": "#b91c1c",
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
        "border": "#444e58",
        "warning": "#ff8ca7",
        "led_off": "#64748b", "led_checking": "#fbbf24",
        "led_ready": "#4ade80", "led_error": "#fb7185",
    },
    "cyberpunk": {
        "background": "#090E14",
        "header_background": "#090E14",
        "toolbar_background": "#101922",
        "sidebar_background": "#101922",
        "console_background": "#101922",
        "button_background": "#14252E",
        "muted": "#7895A5",
        "accent": "#00E5D0",
        "foreground": "#B4C9D3",
        "editor_background": "#0B121A",
        "gutter_background": "#101922",
        "gutter_foreground": "#7895A5",
        "selection": "#24505B",
        "keyword": "#E58EDC",
        "string": "#98CFA8",
        "comment": "#7895A5",
        "preprocessor": "#00E5D0",
        "border": "#24505B",
        "warning": "#FF537E",
        "led_off": "#607583", "led_checking": "#f9c74f",
        "led_ready": "#00e5d0", "led_error": "#ff537e",
    },
}


def apply_theme(root, editor, console, tree, theme_name, serial_text=None):
    colors = THEMES[theme_name]
    industrial = theme_name == "cyberpunk"
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background=colors["background"])
    style.configure("TLabel", background=colors["background"], foreground=colors["foreground"])
    style.configure("Header.TFrame", background=colors["header_background"])
    style.configure("Header.TLabel", background=colors["header_background"], foreground=colors["foreground"])
    style.configure("Brand.TLabel", background=colors["header_background"], foreground=colors["foreground"], font=("TkDefaultFont", 11, "bold"))
    style.configure("Toolbar.TFrame", background=colors["toolbar_background"])
    style.configure("Toolbar.TLabel", background=colors["toolbar_background"], foreground=colors["muted"])
    style.configure(
        "Sidebar.TFrame", background=colors["sidebar_background"],
        borderwidth=1 if industrial else 0, relief="solid" if industrial else "flat",
        bordercolor=colors["border"],
    )
    style.configure("Sidebar.TLabel", background=colors["sidebar_background"], foreground=colors["muted"])
    style.configure("Connected.Sidebar.TLabel", background=colors["sidebar_background"], foreground=colors["accent"])
    style.configure("Warning.Sidebar.TLabel", background=colors["sidebar_background"], foreground=colors["warning"])
    for state, key in (("Off", "led_off"), ("Checking", "led_checking"),
                       ("Ready", "led_ready"), ("Error", "led_error")):
        style.configure(f"{state}.SidebarLed.TLabel", background=colors["sidebar_background"],
                        foreground=colors[key], font=("TkDefaultFont", 13, "bold"))
        style.configure(f"{state}.ConsoleLed.TLabel", background=colors["console_background"],
                        foreground=colors[key], font=("TkDefaultFont", 13, "bold"))
    style.configure(
        "Console.TFrame", background=colors["console_background"],
        borderwidth=1 if industrial else 0, relief="solid" if industrial else "flat",
        bordercolor=colors["border"],
    )
    style.configure("Console.TLabel", background=colors["console_background"], foreground=colors["muted"])
    style.configure("Connected.Console.TLabel", background=colors["console_background"], foreground=colors["accent"])
    style.configure("Warning.Console.TLabel", background=colors["console_background"], foreground=colors["warning"])
    style.configure(
        "TButton", background=colors["button_background"], foreground=colors["foreground"],
        bordercolor=colors["border"], relief="flat" if industrial else "raised", padding=(8, 3),
    )
    style.map(
        "TButton", background=[("active", colors["accent"])],
        foreground=[("disabled", colors["muted"]),
                    ("active", colors["background"] if industrial else colors["foreground"])],
    )
    style.configure("TPanedwindow", background=colors["border"] if industrial else colors["background"])
    style.configure(
        "TNotebook", background=colors["console_background"],
        borderwidth=1 if industrial else 0, bordercolor=colors["border"],
    )
    style.configure(
        "TNotebook.Tab", background=colors["button_background"],
        foreground=colors["foreground"], bordercolor=colors["border"], padding=(8, 3),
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
    style.configure("Sidebar.TCheckbutton", background=colors["sidebar_background"], foreground=colors["foreground"])
    style.map("Sidebar.TCheckbutton", background=[("active", colors["sidebar_background"])],
              foreground=[("disabled", colors["muted"])])
    style.configure(
        "TEntry", fieldbackground=colors["button_background"],
        foreground=colors["foreground"], insertcolor=colors["foreground"],
    )
    style.configure(
        "Treeview", background=colors["sidebar_background"],
        foreground=colors["foreground"], fieldbackground=colors["sidebar_background"],
        bordercolor=colors["border"],
    )
    style.map("Treeview", background=[("selected", colors["selection"])], foreground=[("selected", colors["foreground"])])
    style.configure(
        "TCombobox", background=colors["button_background"],
        fieldbackground=colors["button_background"], foreground=colors["foreground"],
        selectbackground=colors["button_background"], selectforeground=colors["foreground"],
        bordercolor=colors["border"],
    )
    style.map(
        "TCombobox",
        fieldbackground=[("disabled", colors["sidebar_background"]),
                         ("readonly", colors["button_background"])],
        foreground=[("disabled", colors["muted"]), ("readonly", colors["foreground"])],
        selectbackground=[("readonly", colors["button_background"])],
        selectforeground=[("readonly", colors["foreground"])],
    )
    style.configure("Vertical.TScrollbar", background=colors["button_background"],
                    troughcolor=colors["sidebar_background"], arrowcolor=colors["foreground"])
    root.option_add("*TCombobox*Listbox.background", colors["button_background"])
    root.option_add("*TCombobox*Listbox.foreground", colors["foreground"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["accent"])
    root.option_add(
        "*TCombobox*Listbox.selectForeground",
        colors["background"] if industrial else colors["foreground"],
    )
    root.configure(background=colors["background"])
    editor.text.configure(
        background=colors["editor_background"], foreground=colors["foreground"],
        insertbackground=colors["foreground"], selectbackground=colors["selection"],
        highlightthickness=1 if industrial else 0, highlightbackground=colors["border"],
        highlightcolor=colors["accent"], borderwidth=0,
    )
    editor.lines.configure(background=colors["gutter_background"])
    editor.gutter_foreground = colors["gutter_foreground"]
    editor.schedule_line_redraw()
    console.configure(
        background=colors["console_background"], foreground=colors["foreground"],
        selectbackground=colors["selection"], highlightthickness=1 if industrial else 0,
        highlightbackground=colors["border"], highlightcolor=colors["accent"], borderwidth=0,
    )
    if serial_text is not None:
        serial_text.configure(
            background=colors["console_background"], foreground=colors["foreground"],
            selectbackground=colors["selection"], highlightthickness=1 if industrial else 0,
            highlightbackground=colors["border"], highlightcolor=colors["accent"], borderwidth=0,
        )
    tree.configure(style="Treeview")
