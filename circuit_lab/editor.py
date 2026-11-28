import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont


class CodeEditor(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self._redraw_id = None
        self.gutter_foreground = "#666666"
        fixed_font = tkfont.nametofont("TkFixedFont")
        editor_font = tkfont.Font(
            family=fixed_font.actual("family"),
            size=max(10, fixed_font.actual("size")),
        )
        self.editor_font = editor_font

        self.lines = tk.Canvas(self, width=48, bg="#f0f0f0", highlightthickness=0)
        self.text = tk.Text(
            self, undo=True, wrap="none", font=editor_font, padx=6, pady=4,
            yscrollcommand=self._on_scroll, tabs=(editor_font.measure("    "),),
        )
        self.vertical_scroll = ttk.Scrollbar(self, orient="vertical", command=self._yview)
        horizontal_scroll = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.text.configure(xscrollcommand=horizontal_scroll.set)

        self.lines.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        self.vertical_scroll.grid(row=0, column=2, sticky="ns")
        horizontal_scroll.grid(row=1, column=1, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        self.text.bind("<KeyRelease>", self.schedule_line_redraw)
        self.text.bind("<Configure>", self.schedule_line_redraw)
        self.text.bind("<MouseWheel>", self.schedule_line_redraw)
        self.text.bind("<Button-4>", self.schedule_line_redraw)
        self.text.bind("<Button-5>", self.schedule_line_redraw)
        self.schedule_line_redraw()

    def _on_scroll(self, first, last):
        self.vertical_scroll.set(first, last)
        self.schedule_line_redraw()

    def _yview(self, *args):
        self.text.yview(*args)
        self.schedule_line_redraw()

    def schedule_line_redraw(self, _event=None):
        if self._redraw_id is None:
            self._redraw_id = self.after_idle(self._redraw_lines)

    def _redraw_lines(self):
        self._redraw_id = None
        self.lines.delete("all")
        line_number = int(self.text.index("@0,0").split(".")[0])
        while True:
            info = self.text.dlineinfo(f"{line_number}.0")
            if info is None or info[1] >= self.text.winfo_height():
                break
            self.lines.create_text(
                42, info[1] + info[3] / 2, anchor="e", text=str(line_number),
                font=self.text.cget("font"), fill=self.gutter_foreground,
            )
            line_number += 1
